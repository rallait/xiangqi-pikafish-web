# -*- coding: utf-8 -*-
"""
本地中国象棋 AI 桥接服务（Pikafish UCI 引擎 -> 浏览器棋盘）
仅监听 127.0.0.1，不访问外网。
"""
import atexit
import collections
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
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

import random
RNG = random.Random()

# 职业开局库：由 build_book.py 从 ElephantEye BOOK.DAT 生成，按"局面键"索引
# （同一局面的不同着法顺序共用一条记录，BOOK.DAT 的 Zobrist lock1，8 位十六进制）
import xiangqi_rules as rules  # noqa: E402

BOOK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "book_tree.json")
BOOK_FORMAT = 2     # 2 = 按"局面键"索引（v1 是旧的"着法序列"索引，不能混用）
BOOK_TREE = {}
BOOK_MAX_PLY = 24   # 库只覆盖前 12 回合
BOOK_ERROR = None   # 非 None：开局库不可用，服务降级为纯引擎模式


def load_book(path):
    """读取 book_tree.json -> (positions, max_ply, error)。

    只接受 `format == 2`。旧版（v1，按着法序列索引）如果被静默当成"空库"，
    用户只会看到"开局库 0 局面"、AI 再也不走套路，却查不出原因——所以这里
    返回明确的错误文案：启动日志会打印，/health 也会带 `book_error` 字段，
    同时服务照常以纯引擎模式工作（不阻塞对弈）。
    """
    name = os.path.basename(path)
    regen = "请重新运行 python gui-web/build_book.py 生成新版 book_tree.json"
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except OSError:
        return {}, 24, "找不到 %s（开局库停用，AI 只用引擎）" % name
    except (ValueError, UnicodeDecodeError):
        return {}, 24, "%s 不是合法 JSON：%s" % (name, regen)
    if not isinstance(doc, dict):
        return {}, 24, "%s 顶层必须是对象：%s" % (name, regen)
    fmt = doc.get("format")
    if fmt != BOOK_FORMAT:
        if fmt is None and "positions" not in doc:
            return {}, 24, ("%s 是旧版格式 v1（按着法序列索引，没有 \"format\": 2），"
                            "已停用开局库：%s" % (name, regen))
        return {}, 24, ("%s 格式版本不支持（format=%r，需要 %d），已停用开局库：%s"
                        % (name, fmt, BOOK_FORMAT, regen))
    positions = doc.get("positions")
    if not isinstance(positions, dict) or not positions:
        return {}, 24, "%s 的 positions 为空，已停用开局库：%s" % (name, regen)
    try:
        max_ply = int(doc.get("max_ply") or 24)
    except (TypeError, ValueError):
        max_ply = 24
    return positions, max_ply, None


BOOK_TREE, BOOK_MAX_PLY, BOOK_ERROR = load_book(BOOK_FILE)
if BOOK_ERROR:
    print("[book] %s" % BOOK_ERROR, flush=True)

# ---- 开局库选着参数（改动见下方 book_pick 注释）----
BOOK_MIN_SHARE = 0.02      # 候选组权重至少要占本节点最热组的 2%，挡掉孤例冷门着法
BOOK_TOP_GROUPS = 6        # 最多参与随机的前 6 组（根节点恰好是中炮/仙人/飞相/起马/过宫/士角）
BOOK_WEIGHT_ALPHA = 0.5    # 权重开平方软化：主流仍最热，但常见变化不会被挤成 0%

# ---- 开局库质量兜底（书着可能偏冷或数据很薄时，用引擎复核）----
BOOK_GUARD_RATIO = 0.05    # 书着权重 < 本节点最热组的 5% 时触发复核
BOOK_GUARD_THIN_W = 8      # 本节点最热着法权重 <= 8（数据极薄）时也触发复核
BOOK_GUARD_CP = 50         # 复核允许的最大分差（行棋方视角，相对引擎首选）
BOOK_GUARD_MULTIPV = 3     # 复核时引擎给出的候选数
BOOK_GUARD_MT = 250        # 复核搜索时限（毫秒）：只判质量，不追求深度
BOOK_GUARD_MT2 = 150       # 掉出前 N 后定向补搜一手的分时（毫秒）
BOOK_GUARD_CACHE_MAX = 256  # 复核结果 LRU 条数（同局面重复出现/悔棋重走时免二次搜索）
_GUARD_CACHE = collections.OrderedDict()
_GUARD_LOCK = threading.Lock()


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
    """当前着法序列在职业开局库里的候选 {uci: wvl}，没有返回 None。

    查找按"局面键"而不是"着法序列"：同一局面的不同着法顺序（转置）命中同一条
    记录；直接查不到时用左右镜像局面兜底（象棋左右对称，镜像着法等价）。
    返回前逐着过滤合法性——库里若有历史脏数据或镜像串位，绝不会把非法着法
    交给前端（前端收到非法着法会熔断停棋）。
    """
    if not BOOK_TREE or len(moves) >= BOOK_MAX_PLY:
        return None
    pos = rules.replay(moves)
    if pos is None:
        return None
    board, red = pos
    node = BOOK_TREE.get(rules.pos_key(board, red))
    if node is None:
        node = BOOK_TREE.get(rules.pos_key(rules.mirror_board(board), red))
        if node is None:
            return None
        node = {rules.mirror_uci(u): w for u, w in node.items()}
    legal = set(rules.legal_uci(board, rules.RED if red else rules.BLACK))
    out = {u: w for u, w in node.items() if u in legal}
    return out or None


def book_groups(node):
    """把互为左右镜像的着法并成一组（同一路开局的两种"反向"走法）。

    库里同一局面常同时收录 h2e2（炮二平五）与 b2e2（炮八平五）：它们是同一套
    布局的镜像，棋理上完全等价。旧版"取权重前 3"会被这两手占掉两席，导致
    首着事实上只有中炮+仙人指路两种。按组合并后再选，才是真的按"套路"分布。
    """
    groups = {}
    for uci, w in node.items():
        groups.setdefault(min(uci, rules.mirror_uci(uci)), []).append((uci, w))
    return groups


def book_rows(node):
    """按组权重降序，套用"最小占比 + 最多 N 组"截断（至少保留最热的一组）。"""
    rows = sorted(book_groups(node).values(), key=lambda ms: -sum(w for _, w in ms))
    if not rows:
        return []
    top = sum(w for _, w in rows[0])
    keep = []
    for moves in rows[:BOOK_TOP_GROUPS]:
        if sum(w for _, w in moves) < top * BOOK_MIN_SHARE and keep:
            break
        keep.append(moves)
    return keep or rows[:1]


def book_top(node, k=BOOK_TOP_GROUPS):
    """给前端展示的候选（合并镜像后按组权重），[{"uci", "wvl", "alts"}]。

    展示范围与 book_pick 的候选组完全一致，保证"AI 实际走的那手"一定在列表里
    （前端候选列表支持点击改走，解说也会按排名给理由）。
    `alts` 是这一组里的全部具体着法（互为左右镜像）：UI 用它给"实际走的那手"
    打选中标记——代表手是炮八平五、AI 实际走的是炮二平五时也能对上号。
    """
    out = []
    for moves in book_rows(node)[:k]:
        ranked = sorted(moves, key=lambda uw: -uw[1])
        out.append({"uci": ranked[0][0], "wvl": sum(w for _, w in moves),
                    "alts": [u for u, _ in ranked]})
    return out


def book_pick(node, rng):
    """按组挑一手：先按"组权重 ^ 0.5"加权随机选套路，再在组内按原始权重挑具体着法。

    为什么要开平方（alpha=0.5）：职业库权重是长尾分布（根节点中炮 2946、士角炮
    74，差 40 倍），直接按权重抽会让士角炮之类常见首着永远出不来；开平方后
    中炮仍最热（约 38%），仙人指路 23%、飞相 17%、起马 9%、过宫炮 6%、士角炮
    6%，都在合理范围。权重不足最热组 2% 的孤例着法直接排除，避免为了多样性
    走明显劣着。
    """
    rows = book_rows(node)
    if not rows:
        return None
    weights = [sum(w for _, w in ms) ** BOOK_WEIGHT_ALPHA for ms in rows]
    r = rng.random() * sum(weights)
    pick = rows[-1]
    for moves, wt in zip(rows, weights):
        r -= wt
        if r <= 0:
            pick = moves
            break
    total = sum(w for _, w in pick)
    x = rng.random() * total
    for uci, w in pick:
        x -= w
        if x <= 0:
            return uci
    return pick[0][0]


def book_risky(node, pick):
    """这手书着是否需要用引擎复核：明显偏冷，或该节点数据很薄又选了次热着法。

    冷热按"镜像合并后的组权重"比较：炮二平五/炮八平五是一路棋，某个局面里
    最热着法只有单侧权重 1000、另一路棋的两个镜像各 60，合计 120 已过 5%，
    不能因为拆成两半就被判成冷门。
    节点只有一个候选（库里 9,954/10,841 个局面都是这样）时没得选，不花引擎时间。
    """
    groups = book_groups(node)
    rows = sorted(groups.values(), key=lambda ms: -sum(w for _, w in ms))
    if not rows:
        return False
    top = sum(w for _, w in rows[0])
    mine = sum(w for _, w in groups.get(min(pick, rules.mirror_uci(pick)), []))
    if mine < top * BOOK_GUARD_RATIO:
        return True
    return top <= BOOK_GUARD_THIN_W and mine < top


def guard_decision(pick, lines, exact=None):
    """书着质量裁决（纯函数，便于测试）。

    lines: 引擎 MultiPV 结果（行棋方视角，已按评分降序）。
    exact: 书着的定向评分（不在前 N 时补搜得到），拿不到为 None。
    规则：书着在前 N 内直接比分差；不在前 N 时用 exact 补算分差；
          分差超过 BOOK_GUARD_CP 才换成引擎首选，避免误伤正常书着。
    返回 (保留书着?, 引擎首选 uci)。
    """
    if not lines:
        return True, pick
    head = lines[0]
    best = head.get("uci") or ""
    if best == pick:
        return True, pick
    head_score = head.get("score")
    for entry in lines:
        if entry.get("uci") == pick:
            diff = score_to_int(head_score) - score_to_int(entry.get("score"))
            return diff <= BOOK_GUARD_CP, (best or pick)
    if exact is not None:
        return score_to_int(head_score) - score_to_int(exact) <= BOOK_GUARD_CP, (best or pick)
    return False, (best or pick)


def _cache_get(key):
    with _GUARD_LOCK:
        hit = _GUARD_CACHE.get(key)
        if hit is not None:
            _GUARD_CACHE.move_to_end(key)
        return hit


def _cache_put(key, value):
    with _GUARD_LOCK:
        _GUARD_CACHE[key] = value
        while len(_GUARD_CACHE) > BOOK_GUARD_CACHE_MAX:
            _GUARD_CACHE.popitem(last=False)


def book_guard_search(moves, level):
    """带缓存的引擎复核搜索：返回 MultiPV 候选（失败返回 None，调用方保留书着）。"""
    key = "mpv|" + "|".join(moves) + "#" + str(level)
    hit = _cache_get(key)
    if hit is not None:
        return hit
    try:
        res = engine_call(lambda e: e.analyze(moves, BOOK_GUARD_MT, level=level))
    except Exception as ex:      # 引擎不可用/重启失败：兜底失效但不影响走子
        print("[book] 质量复核跳过：%s" % ex, flush=True)
        return None
    lines = cand_list(res.get("lines") or [], BOOK_GUARD_MULTIPV)
    _cache_put(key, lines)
    return lines


def book_guard_score(moves, pick, level):
    """定向复核一手书着的评分（searchmoves 只算这一手），失败返回 None。

    只用于"书着掉出 MultiPV 前 N"的情况：多花一次短搜索换来准确分差，
    避免把过宫炮、士角炮这类正常首着当成劣着替换掉。
    """
    key = "score|" + "|".join(moves) + "|" + pick + "#" + str(level)
    hit = _cache_get(key)
    if hit is not None:
        return hit
    try:
        res = engine_call(lambda e: e.play(moves, BOOK_GUARD_MT2, [pick], 1, level=level))
    except Exception as ex:
        print("[book] 定向复核跳过：%s" % ex, flush=True)
        return None
    if (res.get("best") or "") not in ("", "(none)", pick):
        return None          # 引擎没按 searchmoves 搜索，评分不可信
    score = res.get("score") or None
    if score:
        _cache_put(key, score)
    return score


def book_choose(moves, node, level, rng=None):
    """选一手书着并做质量兜底。

    返回 (uci, state, lines)：
      state = "ok"       未触发复核（直接出书）
              "verified" 触发复核但书着通过
              "fallback" 书着分差过大，uci 已换成引擎首选
    """
    pick = book_pick(node, rng or RNG)
    if not pick or not book_risky(node, pick):
        return pick, "ok", None
    lines = book_guard_search(moves, level)
    if not lines:
        return pick, "ok", None
    keep, best = guard_decision(pick, lines)
    if not keep:
        # 掉出前 N：补一次定向评分，分差在阈值内就保留（不误伤正常书着）
        exact = book_guard_score(moves, pick, level)
        if exact is not None:
            keep, best = guard_decision(pick, lines, exact)
            best = best or pick
    if keep:
        return pick, "verified", lines
    return best, "fallback", lines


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


class BadRequest(Exception):
    """请求本身有问题（400）：不再发给引擎，直接把原因回给前端。"""

    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra

    def payload(self):
        return {"ok": False, "code": self.code, "error": self.message, **self.extra}


FEN_SEGMENTS = 6          # 棋盘 走子方 易位 过路兵 半回合 回合数


def check_fen(body):
    """校验请求里的摆谱 FEN：None/"" 表示用开局局面；不合法抛 BadRequest(400)。

    必须严格是 6 段标准结构——皮卡鱼对 `position fen` 的容错很差：走子方写成
    `x`/缺段/大写 `W`、半回合 `-1` 之类都不会报错，而是直接退出进程，之后所有
    请求 500。内部 FEN 生成器（前端 boardToFEN、rules.board_to_fen）固定输出
    `"<board> w|b - - 0 1"`，所以这里可以放心按标准严格校验。
    """
    raw = body.get("fen")
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise BadRequest("invalid_fen", "fen 必须是字符串（FEN 局面）")
    fen = " ".join(raw.split())
    if not fen:
        return None
    parts = fen.split(" ")
    if len(parts) != FEN_SEGMENTS:
        raise BadRequest("invalid_fen",
                         "fen 必须是 %d 段（棋盘 走子方 易位 过路兵 半回合 回合数），实际 %d 段"
                         % (FEN_SEGMENTS, len(parts)))
    _, side, castling, ep, halfmove, fullmove = parts
    if side not in ("w", "b"):
        raise BadRequest("invalid_fen",
                         "fen 第 2 段（走子方）只能是 w 或 b，实际 %r" % side)
    if castling != "-":
        raise BadRequest("invalid_fen",
                         "fen 第 3 段（易位）只能是 -，实际 %r" % castling)
    if ep != "-":
        raise BadRequest("invalid_fen",
                         "fen 第 4 段（过路兵）只能是 -，实际 %r" % ep)
    if not re.fullmatch(r"[0-9]+", halfmove):
        raise BadRequest("invalid_fen",
                         "fen 第 5 段（半回合）必须是非负整数，实际 %r" % halfmove)
    if not re.fullmatch(r"[1-9][0-9]*", fullmove):
        raise BadRequest("invalid_fen",
                         "fen 第 6 段（回合数）必须是正整数，实际 %r" % fullmove)
    # 棋盘段：10 行 × 9 列、子力数量、九宫/象位、先手不能已吃将（含照面）
    bad = validate_setup_fen(fen)
    if bad:
        raise BadRequest("invalid_fen", "摆谱局面不合法：" + bad)
    return fen


def require_engine_best(res):
    """引擎结果必须真的带着法：空串意味着搜索被中止/引擎异常，不能当 200 成功返回。

    "(none)" 是合法结果（当前局面无棋可走），照常返回。
    """
    if not (res.get("best") or "").strip():
        raise RuntimeError("引擎未返回着法（搜索可能已中止），请重试")
    return res


def check_move(board, red, uci):
    """一手着法能否走 -> (新棋盘, None)；不能走 -> (None, 中文原因)。"""
    sq = rules.move_to_sq(uci)
    if sq is None:
        return None, "不是合法的 UCI 坐标"
    frm, to = sq
    side = rules.RED if red else rules.BLACK
    piece = board[frm]
    if piece is None:
        return None, "起点 %s 没有棋子" % uci[:2]
    if rules.side_of(piece) != side:
        return None, "现在该%s走棋，%s 上是对方的棋子" % ("红方" if red else "黑方", uci[:2])
    target = board[to]
    if target is not None and target.upper() == "K":
        return None, "不能吃将/帅（上一手已让对方处于被将状态，局面不成立）"
    if to not in rules.pseudo_moves(board, frm, side):
        return None, "这枚棋子不能这样走"
    nb = rules.apply_move(board, frm, to)
    if rules.king_attacked(nb, side):
        return None, "走后自己的将/帅被将军（含将帅照面）"
    return nb, None


def check_moves(body, fen=None):
    """校验并规范化请求里的 moves，返回 (moves, 走完后的 board, red_to_move)。

    校验覆盖：数组类型、UCI 格式、起点是否有子、是否当前行棋方的子、走法是否
    符合规则、走后是否被将军/吃将。任何一条不过都抛 BadRequest(400)。

    为什么必须在服务端拦：Pikafish 收到非法着法（如 a0a9）会打印
    "CRITICAL ERROR ... Illegal move" 并直接退出进程，看门狗重启期间所有请求
    都失败，前端只能报"引擎错误"。前端虽然也校验，但手工调 API、缓存页面、
    请求竞态都可能送进非法着法，所以引擎入口必须再挡一道。
    """
    raw = body.get("moves")
    if raw is None:
        raw = []
    if not isinstance(raw, (list, tuple)):
        raise BadRequest("invalid_moves", "moves 必须是字符串数组")
    if len(raw) > 512:
        raise BadRequest("too_many_moves", "着法过多（上限 512 手）")
    board, red = rules.parse_fen(fen or rules.START_FEN)
    out = []
    for i, m in enumerate(raw):
        ply = i + 1
        if not isinstance(m, str):
            raise BadRequest("invalid_move", "第 %d 手不是字符串" % ply, ply=ply)
        uci = m.strip()
        if not UCI_RE.match(uci):
            raise BadRequest("invalid_move",
                             "第 %d 手 %r 不是合法 UCI（形如 h2e2）" % (ply, m),
                             ply=ply, move=m)
        nb, why = check_move(board, red, uci)
        if why:
            raise BadRequest("illegal_move",
                             "第 %d 手 %s 非法：%s" % (ply, uci, why),
                             ply=ply, move=uci)
        board, red = nb, not red
        out.append(uci)
    return out, board, red


def legal_uci_set(board, red):
    return set(rules.legal_uci(board, rules.RED if red else rules.BLACK))


def filter_legal(moves, board, red):
    """把附带的着法列表（searchmoves/allow/exclude）里当前局面走不了的滤掉。

    这些字符串同样会原样发给引擎的 `go ... searchmoves`，留着非法着法有把引擎
    搞挂的风险；滤掉只会让候选变少，不会让 AI 走出不合规的棋。
    """
    legal = legal_uci_set(board, red)
    return [m for m in moves if m in legal]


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
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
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
                        "book": len(BOOK_TREE), "book_format": BOOK_FORMAT,
                        "book_error": BOOK_ERROR,
                        "engine_pid": getattr(e.proc, "pid", None)})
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
            if path == "/stop":
                # 不等搜索锁：直接往引擎写 stop，让当前 go 提前吐出 bestmove
                e = ENGINE
                if e is not None:
                    e.request_stop()
                self._json({"ok": True})
            elif path == "/ai":
                fen = check_fen(body)
                moves, board, red = check_moves(body, fen)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                # 截图导入的局面带 nobook：跳过职业开局库，直接引擎分析当前形势
                # （带 fen 的摆谱局面无法用 startpos 重放，同样不走库）
                node = None if (body.get("nobook") or fen) else book_probe(moves)
                if node:
                    best, state, lines = book_choose(moves, node, level)
                    if state == "fallback" and lines:
                        top = lines[0]
                        self._json({"ok": True, "best": best,
                                    "score": top.get("score", ""),
                                    "depth": top.get("depth", 0),
                                    "pv": top.get("pv", ""), "book": False,
                                    "book_guard": state, "candidates": lines})
                        return
                    self._json({"ok": True, "best": best, "score": "", "depth": 0,
                                "pv": "", "book": True, "book_guard": state,
                                "candidates": book_top(node)})
                    return
                mt = adapt_mt(level, moves)
                sm = filter_legal(uci_list(body.get("searchmoves"), 64), board, red)
                res = engine_call(lambda e: e.play(moves, mt, sm or None, 3,
                                                   fen=fen, level=level))
                lines = res.pop("lines", None) or []
                res["candidates"] = cand_list(lines)
                self._json({"ok": True, **require_engine_best(res)})
            elif path == "/ai_theme":
                fen = check_fen(body)
                moves, board, red = check_moves(body, fen)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                force = bool(body.get("force"))
                # 套路白名单来自前端常量，可能含当前局面走不了的着法：
                # 一律滤掉再发给引擎（searchmoves 带非法着法同样可能让引擎退出）
                allow = filter_legal(uci_list(body.get("allow"), 10), board, red)
                exclude = filter_legal(uci_list(body.get("exclude"), 12), board, red)
                if not allow:
                    self._json({"ok": False, "code": "invalid_allow",
                                "error": "allow 中没有当前局面的合法着法"}, 400)
                    return
                # 职业开局库优先：套路着法与库候选取交集，按库权重选；无交集再走引擎 MultiPV
                # （套路是用户显式选择，这里不做质量替换，只保证不会走出套路外的着法）
                node = None if (body.get("nobook") or fen) else book_probe(moves)
                if node:
                    inter = {u: w for u, w in node.items()
                             if u in allow and u not in exclude}
                    if inter:
                        self._json({"ok": True, "best": book_pick(inter, RNG),
                                    "score": "", "depth": 0, "tried": len(inter),
                                    "theme": True, "book": True,
                                    "candidates": book_top(inter)})
                        return
                mt = adapt_mt(level, moves)
                res = engine_call(lambda e: e.themed(moves, allow, mt, exclude, force,
                                                     fen=fen, level=level))
                # 空着法有两种来源：套路着法全部明显亏损（设计如此，前端会回落到
                # /ai 自由发挥），或引擎异常/搜索被中止。两者都不能伪装成
                # 200 {"ok":true,"best":""}——那种响应会让调用方以为"AI 走了一手空着"。
                if not (res.get("best") or "").strip():
                    self._json({"ok": False, "code": "theme_unavailable",
                                "error": "套路内没有可用着法（均明显亏损或搜索未返回）"},
                               409)
                    return
                self._json({"ok": True, **res})
            elif path == "/ai_exclude":
                fen = check_fen(body)
                moves, board, red = check_moves(body, fen)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                exclude = filter_legal(uci_list(body.get("exclude"), 64), board, red)
                mt = adapt_mt(level, moves)
                self._json({"ok": True, **require_engine_best(engine_call(
                    lambda e: e.excluding(moves, exclude, mt, fen=fen, level=level)))})
            elif path == "/analyze":
                fen = check_fen(body)
                moves, _board, _red = check_moves(body, fen)
                level = clamp_int(body.get("level"), 3, LEVEL_MIN, LEVEL_MAX)
                mt = clamp_int(body.get("movetime"), 2500, MOVETIME_MIN, MOVETIME_MAX)
                self._json({"ok": True, **engine_call(
                    lambda e: e.analyze(moves, mt, fen=fen, level=level))})
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except BadRequest as ex:
            self._json(ex.payload(), 400)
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
