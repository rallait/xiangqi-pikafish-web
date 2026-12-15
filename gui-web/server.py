# -*- coding: utf-8 -*-
"""
本地中国象棋 AI 桥接服务（Pikafish UCI 引擎 -> 浏览器棋盘）
仅监听 127.0.0.1。默认完全离线；只有用户在本机开启「大模型解说」后，
才由本服务向用户配置的 OpenAI 兼容地址转发请求。
"""
import atexit
import hashlib
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ENGINE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine")
if sys.platform.startswith("win"):
    _ENGINE_BIN = "Pikafish-Windows-x86-64-universal.exe"
elif sys.platform == "darwin":
    _ENGINE_BIN = "Pikafish-MacOS-universal"
else:
    _ENGINE_BIN = "Pikafish-Linux-x86-64-universal"
ENGINE_EXE = os.path.join(ENGINE_DIR, _ENGINE_BIN)
NNUE_FILE = os.path.join(ENGINE_DIR, "pikafish.nnue")

HOST = "127.0.0.1"
PORT = 8731


def _mem_available_mb():
    """尽量读取系统可用内存；取不到就返回 None。"""
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


def adaptive_engine_config():
    """按 CPU 核数与可用内存自适应线程数 / 哈希大小（都有硬上限，避免吃满机器）。"""
    cpus = os.cpu_count() or 4
    threads = max(1, min(8, cpus - 1 if cpus > 2 else cpus))
    mem = _mem_available_mb()
    if mem:
        hash_mb = max(64, min(512, mem // 8))
    else:
        hash_mb = 256
    return threads, hash_mb


THREADS, HASH_MB = adaptive_engine_config()

# 难度 -> 每步思考时间(毫秒)
LEVELS = {1: 80, 2: 200, 3: 600, 4: 2000, 5: 6000}
# 难度 -> 引擎限强（入门不能只靠缩短思考时间，否则残局仍可能秒杀）
SKILL_LEVEL = {1: 0, 2: 3, 3: 8, 4: 14, 5: 20}
UCI_ELO = {1: 800, 2: 1100, 3: 1500, 4: 1900, 5: 2400}
LEVEL_MIN, LEVEL_MAX = 1, 5
MOVETIME_MIN, MOVETIME_MAX = 100, 30000
REQUEST_MAX_BYTES = 1 << 20          # 请求体上限 1MB
UCI_RE = re.compile(r"^[a-i][0-9][a-i][0-9]$")

# ================= 可选大模型解说（OpenAI 兼容代理） =================
LLM_TIMEOUT = 8.0
LLM_CACHE_MAX = 128
LLM_CONFIG_PATH = os.environ.get("XQ_LLM_CONFIG") or os.path.join(
    os.path.expanduser("~"), ".xiangqi-pikafish-web-llm.json")
LLM_CONFIG_LOCK = threading.Lock()
LLM_CACHE_LOCK = threading.Lock()
LLM_UPSTREAM_LOCK = threading.Lock()
LLM_CACHE = {}
LLM_DEFAULT = {"enabled": False, "base_url": "", "model": "", "api_key": ""}


def _clean_text(value, limit):
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").strip()[:limit]


def mask_api_key(key):
    """只返回可辨认的掩码，绝不把明文 key 交给前端。"""
    key = _clean_text(key, 500)
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


def _load_llm_config_unlocked():
    cfg = dict(LLM_DEFAULT)
    try:
        with open(LLM_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            if isinstance(data.get("enabled"), bool):
                cfg["enabled"] = data["enabled"]
            cfg["base_url"] = _clean_text(data.get("base_url"), 500)
            cfg["model"] = _clean_text(data.get("model"), 120)
            cfg["api_key"] = _clean_text(data.get("api_key"), 500)
    except (OSError, ValueError, TypeError):
        pass
    return cfg


def load_llm_config():
    with LLM_CONFIG_LOCK:
        return _load_llm_config_unlocked()


def save_llm_config(cfg):
    """写入本机配置文件；POSIX 下权限收紧到 600。"""
    with LLM_CONFIG_LOCK:
        parent = os.path.dirname(os.path.abspath(LLM_CONFIG_PATH))
        try:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        except OSError:
            pass
        tmp = LLM_CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, LLM_CONFIG_PATH)
        try:
            os.chmod(LLM_CONFIG_PATH, 0o600)
        except OSError:
            pass


def public_llm_config(cfg):
    return {
        "ok": True,
        "enabled": bool(cfg.get("enabled")),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "has_key": bool(cfg.get("api_key")),
        "api_key_masked": mask_api_key(cfg.get("api_key", "")),
    }


def valid_llm_base_url(url):
    url = _clean_text(url, 500)
    if not url:
        return False
    try:
        p = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


def llm_chat_url(base_url):
    base = _clean_text(base_url, 500).rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _redact(text, secret):
    text = _clean_text(text, 1800)
    if secret:
        text = text.replace(secret, "****")
    return text


def _post_chat(cfg, messages, timeout=None, max_tokens=260, temperature=0.3):
    key = cfg.get("api_key", "")
    if not key:
        raise RuntimeError("尚未配置 API Key")
    if not valid_llm_base_url(cfg.get("base_url", "")):
        raise RuntimeError("Base URL 无效，需要 http:// 或 https:// 地址")
    model = cfg.get("model", "").strip()
    if not model:
        raise RuntimeError("尚未配置模型名")
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    req = urllib.request.Request(
        llm_chat_url(cfg["base_url"]),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": "Bearer " + key,
            "User-Agent": "xiangqi-pikafish-web/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout or LLM_TIMEOUT) as r:
            raw = r.read(200000)
    except urllib.error.HTTPError as e:
        try:
            detail = e.read(2000).decode("utf-8", "replace")
        except Exception:
            detail = ""
        raise RuntimeError(_redact("上游 HTTP %s: %s" % (e.code, detail), key))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise RuntimeError(_redact("连接失败或超时: %s" % reason, key))
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise RuntimeError("上游返回的不是 JSON")
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        raise RuntimeError("上游未返回 choices")
    content = choices[0].get("message", {}).get("content")
    if isinstance(content, list):
        content = "".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in content)
    content = _clean_text(content, 1200)
    if not content:
        raise RuntimeError("上游未返回解说文本")
    return content


def test_llm_connection(cfg):
    content = _post_chat(
        cfg,
        [{"role": "user", "content": "Reply with OK only."}],
        timeout=LLM_TIMEOUT,
        max_tokens=4,
        temperature=0,
    )
    return content[:80]


def _sanitize_candidates(value):
    out = []
    if not isinstance(value, list):
        return out
    for item in value[:5]:
        if not isinstance(item, dict):
            continue
        out.append({
            "uci": _clean_text(item.get("uci"), 12),
            "score": _clean_text(item.get("score"), 40),
            "pv": _clean_text(item.get("pv"), 240),
        })
    return out


def build_llm_facts(body):
    lang = "en" if body.get("lang") == "en" else "zh"
    facts = {
        "lang": lang,
        "fen_before": _clean_text(body.get("fen_before"), 160),
        "fen_after": _clean_text(body.get("fen_after"), 160),
        "move_uci": _clean_text(body.get("move_uci"), 12),
        "move_cn": _clean_text(body.get("move_cn"), 40),
        "side": "black" if body.get("side") == "black" else "red",
        "score": _clean_text(body.get("score"), 40),
        "pv": _clean_text(body.get("pv"), 300),
        "candidates": _sanitize_candidates(body.get("candidates")),
        "local_text": _clean_text(body.get("local_text"), 1400),
    }
    if not facts["fen_after"] or not facts["move_uci"]:
        raise ValueError("缺少 fen_after 或 move_uci")
    return facts


def _llm_messages(facts):
    if facts["lang"] == "en":
        system = (
            "You are a Chinese chess (xiangqi) commentator. Use ONLY the supplied facts: "
            "the FEN before/after the move, the move, engine score, principal variation, "
            "candidates and the existing local commentary. Do not invent or alter any move, "
            "score, capture, check, threat or number. Rewrite the local commentary into 2-3 "
            "specific, natural English sentences. No tags, no preamble, no Markdown."
        )
    else:
        system = (
            "你是中国象棋解说员。只允许使用用户提供的事实：走子前后 FEN、着法、引擎评分、"
            "主变、候选和本地解说。不得新增或虚构任何着法、评分、吃子、将军、威胁或数字，"
            "必须保留原有事实与数字。把本地解说润色成 2-3 句具体、自然的中文，"
            "不要标签堆砌，不要前言后语，不要 Markdown。"
        )
    user = json.dumps(facts, ensure_ascii=False, indent=2)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def llm_cache_key(facts, model):
    raw = json.dumps({
        "fen_before": facts["fen_before"],
        "fen_after": facts["fen_after"],
        "move": facts["move_uci"],
        "score": facts["score"],
        "lang": facts["lang"],
        "model": model,
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def llm_comment(facts, cfg):
    model = cfg.get("model", "")
    key = llm_cache_key(facts, model)
    with LLM_CACHE_LOCK:
        cached = LLM_CACHE.get(key)
    if cached:
        return cached, True
    # 串行化上游请求，避免多步同时打到外部服务。
    with LLM_UPSTREAM_LOCK:
        with LLM_CACHE_LOCK:
            cached = LLM_CACHE.get(key)
        if cached:
            return cached, True
        text = _post_chat(cfg, _llm_messages(facts))
        with LLM_CACHE_LOCK:
            if len(LLM_CACHE) >= LLM_CACHE_MAX:
                LLM_CACHE.pop(next(iter(LLM_CACHE)))
            LLM_CACHE[key] = text
    return text, False


import random
RNG = random.Random()

# 职业开局库（ElephantEye BOOK.DAT 翻译而来，5 万局面节点）
BOOK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "book_tree.json")
try:
    with open(BOOK_FILE, "r", encoding="utf-8") as _f:
        BOOK_TREE = json.load(_f)
except OSError:
    BOOK_TREE = {}
BOOK_MAX_PLY = 24   # 库只覆盖前 12 回合


def adapt_mt(level, moves):
    """越下越强：中残局随回合数自动加时（开局 1x → 中局 1.3x → 残局/缠斗 1.6x）。"""
    base = LEVELS.get(clamp_int(level, 3, LEVEL_MIN, LEVEL_MAX), 600)
    n = len(moves)
    f = 1.0 if n < 20 else (1.3 if n < 60 else 1.6)
    return int(base * f)


def clamp_int(value, default, lo, hi):
    """把外部传入的数值收敛到安全区间；解析失败用默认值。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def uci_list(value, limit=64):
    """只保留合法的 UCI 着法（a0a1 形式）并限长，按原顺序保留，不去重。

    着法序列是有序的：同一手（如 e1d1）可能在不同回合合法地再次出现
    （棋子走了又回来、或别的棋子走出同样的起讫格）。若按着法字符串去重，
    会丢弃后续的重复着，导致引擎重放出的局面比实际少一手——搜索结果对应
    到上一手的局面，返回的着法在当前棋盘上非法，前端判定后熔断停棋。"""
    out = []
    if not isinstance(value, (list, tuple)):
        return out
    for m in value:
        if not isinstance(m, str):
            continue
        m = m.strip()
        if UCI_RE.match(m):
            out.append(m)
        if len(out) >= limit:
            break
    return out


def book_probe(moves):
    """当前着法序列在职业开局库里的候选 {uci: wvl}，没有返回 None。"""
    if not BOOK_TREE or len(moves) >= BOOK_MAX_PLY:
        return None
    return BOOK_TREE.get(" ".join(moves))


def book_pick(node, rng):
    """从库候选里按权重挑一手：取权重前 3 名，按权重加权随机（保留变化又偏向主流）。"""
    top = sorted(node.items(), key=lambda kv: -kv[1])[:3]
    total = sum(w for _, w in top)
    r = rng.random() * total
    for uci, w in top:
        r -= w
        if r <= 0:
            return uci
    return top[0][0]


def score_to_int(sc):
    """把 'cp 35' / 'mate -2' 转成整数分值（行棋方视角）。"""
    parts = (sc or "").split()
    if len(parts) < 2:
        return 0
    try:
        n = int(parts[1])
    except ValueError:
        return 0
    if parts[0] == "cp":
        return n
    return 30000 if n > 0 else -30000


# ============ 摆谱局面校验（镜像皮卡鱼 position 检查） ============
# 皮卡鱼遇到非法局面（仕出九宫/相过河/兵站错线/将帅照面/数量超限）会打印
# CRITICAL ERROR 并直接退出进程——一旦退出，后续所有引擎调用全部失败。
# 前端提交前会拦一次，这里是服务端兜底（防手工调 API 或前端漏判）。
_ADV_R = {(3, 0), (5, 0), (4, 1), (3, 2), (5, 2)}
_ADV_B = {(3, 9), (5, 9), (4, 8), (3, 7), (5, 7)}
_ELE_R = {(2, 0), (6, 0), (0, 2), (4, 2), (8, 2), (2, 4), (6, 4)}
_ELE_B = {(2, 9), (6, 9), (0, 7), (4, 7), (8, 7), (2, 5), (6, 5)}
_LIMITS = {"R": 2, "N": 2, "C": 2, "A": 2, "B": 2, "P": 5}
_CN = {"R": "车", "N": "马", "C": "炮", "A": "仕", "B": "相", "P": "兵",
       "r": "车", "n": "马", "c": "炮", "a": "士", "b": "象", "p": "卒",
       "K": "帅", "k": "将"}


def validate_setup_fen(fen):
    """返回 None=合法；否则返回中文错误描述。"""
    parts = (fen or "").split()
    rows = parts[0].split("/") if parts else []
    if len(rows) != 10:
        return "FEN 必须有 10 行"
    board = {}
    for ri, row in enumerate(rows):
        r, c = 9 - ri, 0
        for ch in row:
            if ch.isdigit():
                c += int(ch)
            elif ch in "kabnrcpKABNRCP":
                if c > 8:
                    return "第 %d 行超过 9 列" % (ri + 1)
                board[(c, r)] = ch
                c += 1
            else:
                return "含非法字符 %r" % ch
        if c != 9:
            return "第 %d 行不是 9 列" % (ri + 1)
    cnt = {}
    for p in board.values():
        cnt[p] = cnt.get(p, 0) + 1
    if cnt.get("K", 0) != 1 or cnt.get("k", 0) != 1:
        return "红黑双方必须恰好各有一个将/帅"
    for t, lim in _LIMITS.items():
        if cnt.get(t, 0) > lim:
            return "红方%s最多 %d 个" % (_CN[t], lim)
        lt = t.lower()
        if cnt.get(lt, 0) > lim:
            return "黑方%s最多 %d 个" % (_CN[lt], lim)
    for (c, r), p in board.items():
        red = p.isupper()
        t = p.upper()
        if t == "K":
            if not (3 <= c <= 5) or (red and r > 2) or (not red and r < 7):
                return ("红帅" if red else "黑将") + "只能放在九宫内"
        elif t == "A":
            if (c, r) not in (_ADV_R if red else _ADV_B):
                return ("红仕" if red else "黑士") + "只能放在九宫的 5 个斜线点"
        elif t == "B":
            if (c, r) not in (_ELE_R if red else _ELE_B):
                return ("红相" if red else "黑象") + "不能过河，只能放在己侧 7 个象位"
        elif t == "P":
            if red and r < 3:
                return "红兵不能放在己方第 1～3 横线"
            if not red and r > 6:
                return "黑卒不能放在己方第 1～3 横线"
    # 先走方已经能吃对方的将/帅（含将帅照面）：皮卡鱼判 "King can be captured" 后退出
    red_to_move = len(parts) < 2 or parts[1] != "b"
    enemy_king = "k" if red_to_move else "K"
    kp = next((sq for sq, p in board.items() if p == enemy_king), None)
    if kp is not None and _attacked(board, kp, red_to_move):
        return "先走方已经能吃对方的将/帅（含将帅照面）"
    return None


def _attacked(board, target, by_red):
    """target 格是否被 by_red 方攻击（车/炮/马/兵/将 直攻 + 将帅照面）。"""
    tc, tr = target
    for (c, r), p in board.items():
        if p.isupper() != by_red:
            continue
        t = p.upper()
        if t == "K":
            if abs(c - tc) + abs(r - tr) == 1:
                return True
            if c == tc:  # 白脸将：同列中间无子
                lo, hi = sorted((r, tr))
                if not any((c, y) in board for y in range(lo + 1, hi)):
                    return True
        elif t == "R":
            if c == tc or r == tr:
                if _clear_path(board, c, r, tc, tr):
                    return True
        elif t == "C":
            if c == tc or r == tr:
                if _cannon_path(board, c, r, tc, tr):
                    return True
        elif t == "N":
            dc, dr = abs(c - tc), abs(r - tr)
            if (dc, dr) in ((1, 2), (2, 1)):
                leg = (c, r + (1 if tr > r else -1)) if dc == 1 else (c + (1 if tc > c else -1), r)
                if leg not in board:
                    return True
        elif t == "P":
            fwd = tr - r == (1 if by_red else -1) and c == tc
            crossed = r >= 5 if by_red else r <= 4
            side = crossed and r == tr and abs(c - tc) == 1
            if fwd or side:
                return True
    return False


def _clear_path(board, c, r, tc, tr):
    dc = (tc > c) - (tc < c)
    dr = (tr > r) - (tr < r)
    x, y = c + dc, r + dr
    while (x, y) != (tc, tr):
        if (x, y) in board:
            return False
        x += dc
        y += dr
    return True


def _cannon_path(board, c, r, tc, tr):
    dc = (tc > c) - (tc < c)
    dr = (tr > r) - (tr < r)
    x, y = c + dc, r + dr
    screens = 0
    while (x, y) != (tc, tr):
        if (x, y) in board:
            screens += 1
            if screens > 1:
                return False
        x += dc
        y += dr
    return screens == 1


def cand_list(lines, k=3):
    """从 MultiPV 结果提取前 k 个候选：首着 uci + 评分 + 完整 PV（行棋方视角）。"""
    out = []
    for l in lines or []:
        pv = (l.get("pv") or "").split()
        if pv:
            out.append({"uci": pv[0], "score": l.get("score", ""),
                       "pv": " ".join(pv), "depth": l.get("depth", 0)})
        if len(out) >= k:
            break
    return out


class Engine:
    def __init__(self):
        self.proc = None
        self.q = queue.Queue()
        self.lock = threading.RLock()          # 串行化整套搜索（一次只能有一个 go）
        self.wlock = threading.Lock()          # 只保护 stdin 写入，stop 不必排队等搜索结束
        self.stop_evt = threading.Event()      # 用户点了「停止思考」
        # 实时搜索进度：_go 解析 info 行时更新，前端轮询 /progress 显示深度/节点
        self.live = {"active": False, "depth": 0, "nodes": 0, "nps": 0,
                     "score": "", "pv": "", "elapsed": 0, "movetime": 0}
        self.name = ""
        self.nnue = ""
        self.nnue_ok = False
        self.skill = None                      # 当前已下发的 Skill Level，避免每步重复 setoption
        self._closing = False
        self.start()
        # 进程看门狗：引擎意外退出时自动重启，避免服务从此所有调用全部失败
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _watchdog(self):
        while not self._closing:
            time.sleep(1.0)
            p = self.proc
            if p is None or self._closing:
                continue
            if p.poll() is not None:
                try:
                    with self.lock:
                        if not self._closing and self.proc is p and self.proc.poll() is not None:
                            print("[engine] 进程已退出，正在重启…", flush=True)
                            self._restart()
                except Exception as ex:   # 重启失败不拖垮看门狗
                    print("[engine] 重启失败: %s" % ex, flush=True)
                    time.sleep(2.0)

    def start(self):
        if self._closing:
            raise RuntimeError("engine shutting down")
        if not os.path.isfile(ENGINE_EXE):
            raise RuntimeError("找不到引擎：%s" % ENGINE_EXE)
        if not os.path.isfile(NNUE_FILE):
            print("[engine] 警告：未找到 NNUE 权重 %s" % NNUE_FILE, flush=True)
        if os.name != "nt":
            # 仓库里的引擎二进制是 100644（Windows 上 git 默认不带执行位），
            # macOS / Linux clone 后 Popen 会 PermissionError，启动前补上 +x。
            try:
                os.chmod(ENGINE_EXE, 0o755)
            except OSError:
                pass
        self.proc = subprocess.Popen(
            [ENGINE_EXE],
            cwd=ENGINE_DIR,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=0x08000000 if os.name == "nt" else 0,  # CREATE_NO_WINDOW（仅 Windows）
        )
        self.skill = None
        threading.Thread(target=self._reader, daemon=True).start()
        time.sleep(0.3)   # 给引擎一点启动时间
        self.send("uci")
        for line in self.read_until(lambda l: l == "uciok", 15):
            if line.startswith("id name"):
                self.name = line[8:].strip()
        self.send("setoption name Threads value %d" % THREADS)
        self.send("setoption name Hash value %d" % HASH_MB)
        self.send("setoption name EvalFile value %s" % NNUE_FILE)
        self.send("isready")
        self.nnue = ""
        for line in self.read_until(lambda l: l == "readyok", 20):
            if "NNUE evaluation using" in line:
                self.nnue = line.strip()
        # NNUE 加载状态校验：没有拿到 NNUE 行说明权重没加载成功，评分会明显异常
        self.nnue_ok = bool(self.nnue)
        if not self.nnue_ok:
            print("[engine] 警告：未检测到 NNUE 加载成功（评估可能不准确）", flush=True)
        self.send("ucinewgame")
        self.send("isready")
        self.read_until(lambda l: l == "readyok", 20)

    def _reader(self):
        for line in self.proc.stdout:
            self.q.put(line.rstrip("\r\n"))

    def send(self, cmd):
        with self.wlock:
            try:
                self.proc.stdin.write(cmd + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError):
                raise RuntimeError("engine pipe broken")

    def request_stop(self):
        """中止当前搜索。只写 stdin，不拿搜索锁——否则要等整轮搜索结束才发得出去。"""
        self.stop_evt.set()
        with self.wlock:
            try:
                self.proc.stdin.write("stop\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, AttributeError):
                pass

    def _note_live(self, line, t0):
        """从一行 info 输出里提取深度/节点/评分/主变，供 /progress 轮询显示。"""
        import time
        parts = line.split()
        old = self.live
        d = old.get("depth", 0)
        nodes = old.get("nodes", 0)
        nps = old.get("nps", 0)
        sc = old.get("score", "")
        pv = old.get("pv", "")
        mpv = 1
        for i, tok in enumerate(parts):
            if tok == "depth" and i + 1 < len(parts):
                try: d = max(d, int(parts[i + 1]))
                except ValueError: pass
            elif tok == "nodes" and i + 1 < len(parts):
                try: nodes = max(nodes, int(parts[i + 1]))
                except ValueError: pass
            elif tok == "nps" and i + 1 < len(parts):
                try: nps = int(parts[i + 1])
                except ValueError: pass
            elif tok == "multipv" and i + 1 < len(parts):
                try: mpv = int(parts[i + 1])
                except ValueError: pass
            elif tok == "score" and i + 2 < len(parts):
                sc = parts[i + 1] + " " + parts[i + 2]
            elif tok == "pv":
                pv = " ".join(parts[i + 1:])
                break
        if mpv != 1:      # 只展示主变（MultiPV 的其他线路不覆盖）
            return
        self.live = {"active": True, "depth": d, "nodes": nodes, "nps": nps,
                     "score": sc, "pv": pv,
                     "elapsed": round(time.time() - t0, 1),
                     "movetime": old.get("movetime", 0)}

    def read_until(self, pred, timeout):
        lines = []
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                line = self.q.get(timeout=min(0.25, max(0.01, deadline - time.time())))
            except queue.Empty:
                # 引擎进程已死就别等满 timeout，后续 send 会抛错并触发重启
                if self.proc.poll() is not None:
                    break
                continue
            lines.append(line)
            if pred(line):
                break
        return lines

    def drain(self):
        """清空队列里残留的引擎输出，避免污染下一次 _go。"""
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def _apply_skill(self, level):
        """按难度下发引擎限强参数（入门/初级不靠短思考硬压）。"""
        lv = clamp_int(level, 3, LEVEL_MIN, LEVEL_MAX)
        skill = SKILL_LEVEL.get(lv, 8)
        if self.skill == skill:
            return
        self.send("setoption name Skill Level value %d" % skill)
        if lv <= 2:
            self.send("setoption name UCI_LimitStrength value true")
            self.send("setoption name UCI_Elo value %d" % UCI_ELO.get(lv, 800))
        else:
            self.send("setoption name UCI_LimitStrength value false")
        self.skill = skill
        self.send("isready")
        self.read_until(lambda l: l == "readyok", 10)

    def _go(self, moves, movetime, multipv, searchmoves=None, fen=None, level=None):
        self.drain()
        self.stop_evt.clear()
        self._apply_skill(level)
        if multipv > 1:
            self.send("setoption name MultiPV value %d" % multipv)
            self.send("isready")
            self.read_until(lambda l: l == "readyok", 10)
        # 有 fen 就用 fen 作基准局面（手动摆谱导入的局面无法用 startpos 重放）
        pos = ("position fen " + fen) if fen else "position startpos"
        if moves:
            pos += " moves " + " ".join(moves)
        self.send(pos)
        self.send("isready")
        self.read_until(lambda l: l == "readyok", 10)
        # 用户可能在 isready 阶段就点了停止：直接返回空结果，不发 go
        if self.stop_evt.is_set():
            out = {"best": "", "score": "", "depth": 0, "pv": "", "aborted": True,
                   "engine": self.name, "nnue": self.nnue, "nnue_ok": self.nnue_ok}
            if multipv > 1:
                out["lines"] = []
            self.live = {**self.live, "active": False}
            return out
        go = "go movetime %d" % movetime
        if searchmoves:
            go += " searchmoves " + " ".join(searchmoves)
        self.send(go)
        # 边读边更新实时进度，供前端 /progress 轮询显示深度/节点数
        t0 = time.time()
        self.live = {"active": True, "depth": 0, "nodes": 0, "nps": 0,
                     "score": "", "pv": "", "elapsed": 0, "movetime": movetime}
        lines = []
        got_best = False
        deadline = t0 + movetime / 1000.0 + 20
        last_output = t0
        # 超时看门狗：引擎长时间一行输出都没有（卡死/崩溃），主动中止并重启
        stall_limit = max(30.0, movetime / 1000.0 + 15)
        while time.time() < deadline:
            try:
                # 轮询间隔压到 0.25s：引擎若中途崩溃（非法局面会让皮卡鱼直接退出），
                # 快速发现并报错重启，而不是干等到 deadline 才返回空结果
                line = self.q.get(timeout=min(0.25, max(0.01, deadline - time.time())))
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise RuntimeError("engine process died during search")
                if time.time() - last_output > stall_limit:
                    self.request_stop()
                    raise RuntimeError("engine search stalled")
                continue
            last_output = time.time()
            lines.append(line)
            if line.startswith("info"):
                self._note_live(line, t0)
            if line.startswith("bestmove"):
                got_best = True
                break
        else:
            if self.proc.poll() is not None:
                raise RuntimeError("engine process died during search")
        if not got_best and not self.stop_evt.is_set():
            raise RuntimeError("engine search timeout")
        self.live = {**self.live, "active": False,
                     "elapsed": round(time.time() - t0, 1)}
        # 彻底等待 bestmove 被消费，并清空残留输出
        time.sleep(0.05)
        self.drain()
        if multipv > 1:
            self.send("setoption name MultiPV value 1")
            self.send("isready")
            self.read_until(lambda l: l == "readyok", 10)
            time.sleep(0.05)
            self.drain()

        best, score, depth, pv, elo_lines = "", "", 0, "", {}
        for line in lines:
            if line.startswith("bestmove"):
                best = line.split()[1] if len(line.split()) > 1 else "(none)"
                continue
            if not line.startswith("info"):
                continue
            parts = line.split()
            d = 0
            mpv = 1
            sc = ""
            p = ""
            for i, tok in enumerate(parts):
                if tok == "depth" and i + 1 < len(parts):
                    try: d = int(parts[i + 1])
                    except ValueError: d = 0
                elif tok == "multipv" and i + 1 < len(parts):
                    try: mpv = int(parts[i + 1])
                    except ValueError: mpv = 1
                elif tok == "score" and i + 2 < len(parts):
                    sc = parts[i + 1] + " " + parts[i + 2]
                elif tok == "pv":
                    p = " ".join(parts[i + 1:])
                    break
            if p:
                depth = max(depth, d)
                if d >= elo_lines.get(mpv, {}).get("depth", 0):
                    elo_lines[mpv] = {"depth": d, "score": sc, "pv": p}
                    if mpv == 1:
                        score = sc
                        pv = p
        out = {"best": best, "score": score, "depth": depth, "pv": pv,
               "engine": self.name, "nnue": self.nnue, "nnue_ok": self.nnue_ok}
        if multipv > 1:
            out["lines"] = [elo_lines[k] for k in sorted(elo_lines)]
        return out

    def play(self, moves, movetime, searchmoves=None, multipv=1, fen=None, level=None):
        # MultiPV 切换由 _go 内部用 setoption+isready 完成并复位，无需重启引擎
        # （重启每次白白浪费 ~1.1s 启动时间；实测连续 MultiPV 调用管道干净）
        with self.lock:
            return self._go(moves, movetime, multipv, searchmoves, fen=fen, level=level)

    def analyze(self, moves, movetime, fen=None, level=None):
        with self.lock:
            return self._go(moves, movetime, 3, fen=fen, level=level)

    # 套路内最优着法若已明显亏损（AI 视角低于该值），视为套路不适用，交还引擎自由发挥
    THEME_GIVEUP_CP = -60

    def themed(self, moves, allowed, movetime, exclude=None, force=False, fen=None, level=None):
        """一次 MultiPV 搜索，从引擎排序结果里挑第一个属于套路集合的着法。
        只 go 一次，避免连续 go 导致的引擎管道污染；score 是 AI 自己视角。
        若套路内最优也已明显亏损，返回空让前端 fallback 到自由发挥。
        exclude: 额外禁止的着法（如长将违规着），即使它在 allow 里也跳过。
        _go 结束时已把 MultiPV 复位为 1，无需重启引擎（实测连续 MultiPV 调用干净）。"""
        with self.lock:
            n = min(max(len(allowed) + 2, 6), 12)
            try:
                r = self._go(moves, movetime, n, fen=fen, level=level)
            except RuntimeError:
                self._restart()
                return {"best": "", "score": "", "depth": 0, "tried": 0, "theme": True}
            lines = r.get("lines") or []
            allow_set = set(allowed)
            excl = set(exclude or [])
            picked = None
            for entry in lines:  # lines 按 multipv 排序 = 引擎认为从好到差
                pv = (entry.get("pv") or "").split()
                first = pv[0] if pv else ""
                if first in allow_set and first not in excl:
                    picked = {"best": first, "score": entry.get("score", ""),
                              "depth": entry.get("depth", 0),
                              "tried": len(lines), "theme": True}
                    break
            if picked and (force or score_to_int(picked["score"]) >= self.THEME_GIVEUP_CP):
                return {**picked, "candidates": cand_list(lines)}
            if force and not picked:
                # force 模式：套路着法可能排名太低进不了 MultiPV 候选（如退炮），
                # 用 searchmoves 定向搜索直接拿到该着法的真实评分
                targets = [u for u in allowed if u not in excl]
                if targets:
                    try:
                        r2 = self._go(moves, movetime, 1, searchmoves=targets, fen=fen, level=level)
                    except RuntimeError:
                        self._restart()
                        return {"best": "", "score": "", "depth": 0,
                                "tried": len(lines), "theme": True,
                                "candidates": cand_list(lines)}
                    if r2.get("best") and r2["best"] != "(none)":
                        return {"best": r2["best"], "score": r2.get("score", ""),
                                "depth": r2.get("depth", 0),
                                "tried": len(lines), "theme": True,
                                "candidates": cand_list(lines)}
            return {"best": "", "score": "", "depth": 0,
                    "tried": len(lines), "theme": True,
                    "candidates": cand_list(lines)}

    def excluding(self, moves, exclude, movetime, fen=None, level=None):
        """不做套路限制，仅从全部着法里挑第一个不在 exclude 中的（用于规避长将）。
        MultiPV 覆盖数随排除表动态加大，保证排除表较大时也有非禁着可选。"""
        with self.lock:
            n = min(max(len(exclude) + 4, 12), 24)
            try:
                r = self._go(moves, movetime, n, fen=fen, level=level)
            except RuntimeError:
                self._restart()
                return {"best": "", "score": "", "depth": 0, "tried": 0}
            lines = r.get("lines") or []
            excl = set(exclude or [])
            picked = None
            for entry in lines:
                pv = (entry.get("pv") or "").split()
                first = pv[0] if pv else ""
                if first and first not in excl:
                    picked = {"best": first, "score": entry.get("score", ""),
                              "depth": entry.get("depth", 0), "tried": len(lines)}
                    break
            return ({**picked, "candidates": cand_list(lines)} if picked
                    else {"best": "", "score": "", "depth": 0, "tried": len(lines),
                          "candidates": cand_list(lines)})

    def _restart(self):
        try:
            self.send("quit")
        except Exception:
            pass
        try:
            self.proc.kill()
        except Exception:
            pass
        time.sleep(0.2)
        self.proc = None
        self.q = queue.Queue()
        self.start()

    def stop(self):
        self._closing = True
        try:
            self.send("quit")
        except Exception:
            pass
        time.sleep(0.1)
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
        except Exception:
            pass


def shutdown_engine():
    """进程退出钩子：关掉引擎子进程，避免留下孤儿进程。"""
    global ENGINE
    if ENGINE is not None:
        try:
            ENGINE.stop()
        except Exception:
            pass
        ENGINE = None


atexit.register(shutdown_engine)


ENGINE = None


def get_engine():
    global ENGINE
    if ENGINE is None or ENGINE.proc is None or ENGINE.proc.poll() is not None:
        if ENGINE is not None:
            try:
                ENGINE.stop()      # 先让旧引擎的看门狗退出，避免它把进程又拉起来
            except Exception:
                pass
        ENGINE = Engine()
    return ENGINE


def engine_call(fn):
    """引擎调用包装：管道断裂时杀掉重启并重试一次（Pikafish 收到非法输入会退出）。"""
    global ENGINE
    try:
        return fn(get_engine())
    except RuntimeError:
        try:
            if ENGINE:
                ENGINE.stop()      # 关闭旧实例（含看门狗），避免遗留进程
        except Exception:
            pass
        ENGINE = None
        return fn(get_engine())


# PWA / 英文版等静态文件：URL -> (文件名, Content-Type)
STATIC_FILES = {
    "/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/index-en.html": ("index-en.html", "text/html; charset=utf-8"),
    "/favicon.ico": ("icon-192.png", "image/png"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # 请求日志：跳过 /progress 轮询（每 250ms 一次），其余正常打印
        try:
            if self.path.split("?")[0] == "/progress":
                return
            print("[%s] %s %s" % (time.strftime("%H:%M:%S"), self.client_address[0],
                                 fmt % args), flush=True)
        except Exception:
            pass

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?")[0] == "/llm_config":
            self._json(public_llm_config(load_llm_config()))
        elif self.path.split("?")[0] in ("/", "/index.html"):
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
            with open(path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")   # 页面不缓存，改动刷新即生效
            self.end_headers()
            self.wfile.write(data)
        elif self.path.split("?")[0] == "/progress":
            # 只读取内存里的实时进度，不碰引擎，不会和正在进行的搜索抢锁
            e = ENGINE
            self._json({"ok": True, **(e.live if e else {})})
        elif self.path == "/health":
            e = get_engine()
            self._json({"ok": True, "engine": e.name, "nnue": e.nnue,
                        "nnue_ok": e.nnue_ok, "threads": THREADS, "hash": HASH_MB,
                        "book": len(BOOK_TREE)})
        elif self.path.split("?")[0] in STATIC_FILES:
            fname, ctype = STATIC_FILES[self.path.split("?")[0]]
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                self._json({"ok": False, "error": "not found"}, 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        # Content-Length 上限：防止超大请求把内存打满
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            self._json({"ok": False, "error": "invalid Content-Length"}, 400)
            return
        if n < 0 or n > REQUEST_MAX_BYTES:
            self._json({"ok": False, "error": "request too large"}, 413)
            return
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except (ValueError, UnicodeDecodeError):
            self._json({"ok": False, "error": "invalid json"}, 400)
            return
        if not isinstance(body, dict):
            self._json({"ok": False, "error": "json object required"}, 400)
            return
        try:
            path = self.path.split("?")[0]
            if path == "/llm_config":
                cfg = load_llm_config()
                if isinstance(body.get("enabled"), bool):
                    cfg["enabled"] = body["enabled"]
                for field in ("base_url", "model"):
                    if isinstance(body.get(field), str):
                        cfg[field] = _clean_text(body[field], 500 if field == "base_url" else 120)
                api_key = body.get("api_key")
                if isinstance(api_key, str):
                    api_key = api_key.strip()
                    # 空值或回传的掩码都表示“保持原 key”
                    if api_key and "*" not in api_key:
                        cfg["api_key"] = _clean_text(api_key, 500)
                if cfg["base_url"] and not valid_llm_base_url(cfg["base_url"]):
                    self._json({"ok": False, "error": "Base URL 需要 http:// 或 https:// 地址"}, 400)
                    return
                if cfg["enabled"] and not (cfg["base_url"] and cfg["model"] and cfg["api_key"]):
                    self._json({"ok": False, "error": "开启前请填写 Base URL、模型和 API Key"}, 400)
                    return
                save_llm_config(cfg)
                self._json(public_llm_config(cfg))
                return
            if path == "/llm_test":
                cfg = load_llm_config()
                if isinstance(body.get("base_url"), str) and body["base_url"].strip():
                    cfg["base_url"] = _clean_text(body["base_url"], 500)
                if isinstance(body.get("model"), str) and body["model"].strip():
                    cfg["model"] = _clean_text(body["model"], 120)
                key = body.get("api_key")
                if isinstance(key, str) and key.strip() and "*" not in key:
                    cfg["api_key"] = _clean_text(key, 500)
                if not valid_llm_base_url(cfg["base_url"]):
                    self._json({"ok": False, "error": "Base URL 需要 http:// 或 https:// 地址"}, 400)
                    return
                if not cfg["model"] or not cfg["api_key"]:
                    self._json({"ok": False, "error": "请先填写模型和 API Key"}, 400)
                    return
                try:
                    reply = test_llm_connection(cfg)
                except RuntimeError as e:
                    self._json({"ok": False, "error": _redact(str(e), cfg["api_key"])}, 502)
                    return
                self._json({"ok": True, "message": "连接成功", "reply": reply, "model": cfg["model"]})
                return
            if path == "/llm_comment":
                cfg = load_llm_config()
                if not cfg.get("enabled"):
                    self._json({"ok": False, "disabled": True, "error": "大模型解说未开启"}, 200)
                    return
                try:
                    facts = build_llm_facts(body)
                    text, cached = llm_comment(facts, cfg)
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
                    return
                except RuntimeError as e:
                    self._json({"ok": False, "error": _redact(str(e), cfg.get("api_key", ""))}, 502)
                    return
                self._json({"ok": True, "text": text, "cached": cached, "model": cfg.get("model", "")})
                return
            # 摆谱导入的局面：前端传基准 FEN，引擎用 position fen 重放，而不是 startpos
            fen = body.get("fen")
            if not isinstance(fen, str) or "/" not in fen or len(fen) > 200:
                fen = None
            if fen and path != "/stop":
                # 皮卡鱼收到非法局面会打印 CRITICAL ERROR 并直接退出进程，
                # 之后所有引擎调用全部失败——必须在发给引擎前拦死
                bad = validate_setup_fen(fen)
                if bad:
                    self._json({"ok": False, "error": "摆谱局面不合法：" + bad}, 400)
                    return
            if path == "/stop":
                # 不等搜索锁：直接往引擎写 stop，让当前 go 提前吐出 bestmove
                e = ENGINE
                if e is not None:
                    e.request_stop()
                self._json({"ok": True})
            elif path == "/ai":
                moves = uci_list(body.get("moves"), 512)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                # 截图导入的局面带 nobook：跳过职业开局库，直接引擎分析当前形势
                node = None if body.get("nobook") else book_probe(moves)
                if node:
                    top = sorted(node.items(), key=lambda kv: -kv[1])[:3]
                    self._json({"ok": True, "best": book_pick(node, RNG),
                                "score": "", "depth": 0, "pv": "", "book": True,
                                "candidates": [{"uci": u, "wvl": w} for u, w in top]})
                    return
                mt = adapt_mt(level, moves)
                sm = uci_list(body.get("searchmoves"), 64)
                res = engine_call(lambda e: e.play(moves, mt, sm or None, 3,
                                                   fen=fen, level=level))
                lines = res.pop("lines", None) or []
                res["candidates"] = cand_list(lines)
                self._json({"ok": True, **res})
            elif path == "/ai_theme":
                moves = uci_list(body.get("moves"), 512)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                allow = uci_list(body.get("allow"), 10)
                force = bool(body.get("force"))
                exclude = uci_list(body.get("exclude"), 12)
                if not allow:
                    self._json({"ok": False, "error": "empty allow list"}, 400)
                    return
                # 职业开局库优先：套路着法与库候选取交集，按库权重选；无交集再走引擎 MultiPV
                node = None if body.get("nobook") else book_probe(moves)
                if node:
                    inter = [(u, w) for u, w in node.items()
                             if u in allow and u not in exclude]
                    if inter:
                        best = book_pick(dict(inter), RNG)
                        top3 = sorted(inter, key=lambda kv: -kv[1])[:3]
                        self._json({"ok": True, "best": best, "score": "", "depth": 0,
                                    "tried": len(inter), "theme": True, "book": True,
                                    "candidates": [{"uci": u, "wvl": w} for u, w in top3]})
                        return
                mt = adapt_mt(level, moves)
                self._json({"ok": True, **engine_call(
                    lambda e: e.themed(moves, allow, mt, exclude, force,
                                       fen=fen, level=level))})
            elif path == "/ai_exclude":
                moves = uci_list(body.get("moves"), 512)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                exclude = uci_list(body.get("exclude"), 64)
                mt = adapt_mt(level, moves)
                self._json({"ok": True, **engine_call(
                    lambda e: e.excluding(moves, exclude, mt, fen=fen, level=level))})
            elif path == "/analyze":
                moves = uci_list(body.get("moves"), 512)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                mt = clamp_int(body.get("movetime"), 2500, MOVETIME_MIN, MOVETIME_MAX)
                self._json({"ok": True, **engine_call(
                    lambda e: e.analyze(moves, mt, fen=fen, level=level))})
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except Exception as ex:
            self._json({"ok": False, "error": str(ex)}, 500)


class SingleInstanceHTTPServer(ThreadingHTTPServer):
    """独占绑定的 HTTP 服务：同一端口只允许一个实例。

    Python 的 HTTPServer 默认 allow_reuse_address=True，Windows 下会让第二个
    进程也能绑上同一端口（两个服务同时 listening），请求被随机分给其中一个：
    /stop 可能打到没有搜索的实例上，表现为"点了停止却停不下来、越来越卡"。
    """
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt":
            # Windows 上用 SO_EXCLUSIVEADDRUSE 才能真正阻止他人复用该端口
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    try:
        srv = SingleInstanceHTTPServer((HOST, PORT), Handler)
    except OSError:
        print("象棋服务已经在运行：http://%s:%d/  （本窗口即将关闭）" % (HOST, PORT), flush=True)
        try:
            webbrowser.open("http://%s:%d/" % (HOST, PORT))
        except Exception:
            pass
        time.sleep(2)
        return
    get_engine()
    threading.Timer(1.0, lambda: webbrowser.open("http://%s:%d/" % (HOST, PORT))).start()
    print("中国象棋 AI 已启动: http://%s:%d/  (关闭此窗口即退出)" % (HOST, PORT))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
