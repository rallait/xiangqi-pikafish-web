# -*- coding: utf-8 -*-
"""服务端回归测试。

纯函数测试不需要引擎；接口测试会在本机服务（127.0.0.1:8731）没启动时自动跳过。
运行：python -m unittest discover -s tests -v
"""
import collections
import os
import random
import sys
import unittest
import urllib.error
import urllib.request

GUI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gui-web")
sys.path.insert(0, GUI_DIR)
import server  # noqa: E402

API = "http://127.0.0.1:8731"


def api_post(path, payload):
    req = urllib.request.Request(
        API + path,
        data=server.json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return server.json.loads(r.read().decode("utf-8"))


def api_post_raw(path, payload):
    """返回 (HTTP 状态码, JSON)。4xx/5xx 不抛异常，方便断言错误响应。"""
    req = urllib.request.Request(
        API + path,
        data=server.json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, server.json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, server.json.loads(e.read().decode("utf-8"))


def api_alive():
    try:
        with urllib.request.urlopen(API + "/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


class PureFunctions(unittest.TestCase):
    def test_adapt_mt_openings(self):
        self.assertEqual(server.adapt_mt(1, []), 80)
        self.assertEqual(server.adapt_mt(2, []), 200)
        self.assertEqual(server.adapt_mt(3, []), 600)
        self.assertEqual(server.adapt_mt(4, []), 2000)
        self.assertEqual(server.adapt_mt(5, []), 6000)

    def test_adapt_mt_midgame_multiplier(self):
        self.assertEqual(server.adapt_mt(4, ["m"] * 30), int(2000 * 1.3))
        self.assertEqual(server.adapt_mt(4, ["m"] * 80), int(2000 * 1.6))

    def test_score_to_int(self):
        self.assertEqual(server.score_to_int("cp 35"), 35)
        self.assertEqual(server.score_to_int("cp -20"), -20)
        self.assertEqual(server.score_to_int("mate 3"), 30000)
        self.assertEqual(server.score_to_int("mate -2"), -30000)
        self.assertEqual(server.score_to_int(""), 0)
        self.assertEqual(server.score_to_int("garbage"), 0)

    def test_book_probe_start_position(self):
        node = server.book_probe([])
        self.assertIsNotNone(node)
        self.assertTrue(node)
        for uci, w in node.items():
            self.assertEqual(len(uci), 4)
            self.assertGreater(w, 0)

    def test_book_probe_out_of_book(self):
        self.assertIsNone(server.book_probe(["m"] * 30))

    def test_book_pick_returns_top3_member(self):
        node = {"h2e2": 100, "c3c4": 50, "b2e2": 20, "a0a1": 1}
        rng = random.Random(7)
        for _ in range(20):
            self.assertIn(server.book_pick(node, rng), {"h2e2", "c3c4", "b2e2"})

    def test_cand_list(self):
        lines = [
            {"score": "cp 30", "depth": 18, "pv": "h2e2 h9g7 h0g2"},
            {"score": "cp 20", "depth": 17, "pv": "c3c4 b7c7"},
            {"score": "cp 10", "depth": 16, "pv": "b2e2 b9c7"},
            {"score": "cp 0", "depth": 15, "pv": "a0a1"},
        ]
        out = server.cand_list(lines, k=3)
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]["uci"], "h2e2")
        self.assertEqual(out[0]["pv"], "h2e2 h9g7 h0g2")
        self.assertEqual(out[1]["uci"], "c3c4")

    def test_cand_list_empty(self):
        self.assertEqual(server.cand_list([]), [])
        self.assertEqual(server.cand_list([{"score": "cp 1", "pv": ""}]), [])


class RequestValidation(unittest.TestCase):
    """引擎入口的着法/FEN 校验：非法输入必须在这里被拦下。

    Pikafish 收到非法着法会打印 "CRITICAL ERROR ... Illegal move" 并退出进程，
    看门狗重启期间所有请求失败——所以校验放在服务端，返回 400 而不是 500。
    """

    # 双将同列、中间只有一个红炮：把炮挪开就是"将帅照面"，属于送将
    FACE_FEN = "4k4/9/9/9/9/4C4/9/9/9/4K4 w - - 0 1"

    def _err(self, body, fen=None):
        with self.assertRaises(server.BadRequest) as cm:
            server.check_moves(body, fen)
        return cm.exception

    def test_legal_sequence_passes(self):
        moves, board, red = server.check_moves({"moves": [" h2e2 ", "h9g7", "h0g2"]})
        self.assertEqual(moves, ["h2e2", "h9g7", "h0g2"])            # 自动去空白
        self.assertEqual((board, red), server.rules.replay(moves))

    def test_empty_moves_allowed(self):
        moves, board, red = server.check_moves({})
        self.assertEqual(moves, [])
        self.assertTrue(red)
        self.assertEqual(board, server.rules.parse_fen(server.rules.START_FEN)[0])

    def test_illegal_destination(self):
        ex = self._err({"moves": ["a0a9"]})                          # 复现苏芮报告的用例
        self.assertEqual(ex.code, "illegal_move")
        self.assertEqual(ex.extra.get("ply"), 1)
        self.assertIn("a0a9", ex.message)

    def test_opponent_piece(self):
        ex = self._err({"moves": ["h9g7"]})                          # 红方回合走黑马
        self.assertEqual(ex.code, "illegal_move")
        self.assertIn("对方", ex.message)

    def test_bad_syntax(self):
        self.assertEqual(self._err({"moves": ["zz99"]}).code, "invalid_move")
        self.assertEqual(self._err({"moves": [123]}).code, "invalid_move")
        self.assertEqual(self._err({"moves": "h2e2"}).code, "invalid_moves")
        self.assertEqual(self._err({"moves": ["m"] * 600}).code, "too_many_moves")

    def test_self_check_rejected(self):
        ex = self._err({"moves": ["e4d4"]}, self.FACE_FEN)           # 挪开中炮 -> 照面
        self.assertEqual(ex.code, "illegal_move")
        self.assertIn("将军", ex.message)
        # 同一列挪动仍挡着，合法
        moves, _b, _r = server.check_moves({"moves": ["e4e5"]}, self.FACE_FEN)
        self.assertEqual(moves, ["e4e5"])

    def test_capture_king_rejected(self):
        # 已经处于"能直接吃对方将"的局面本身不成立，但兜底仍要挡住吃将
        board, red = server.rules.parse_fen("4k4/4R4/9/9/9/9/9/9/9/4K4 w - - 0 1")
        nb, why = server.check_move(board, red, "e8e9")
        self.assertIsNone(nb)
        self.assertIn("不能吃将", why)

    def test_check_fen(self):
        self.assertIsNone(server.check_fen({}))
        self.assertIsNone(server.check_fen({"fen": ""}))
        self.assertEqual(server.check_fen({"fen": self.FACE_FEN}), self.FACE_FEN)
        for bad in ("9/9/9", "garbage", 123):
            with self.assertRaises(server.BadRequest) as cm:
                server.check_fen({"fen": bad})
            self.assertEqual(cm.exception.code, "invalid_fen")

    # ---- FEN 六段结构（苏芮 v2 复测的 P2-1 残留）----
    BOARD = "3k5/9/9/9/2R6/9/9/9/9/5K3"
    VALID_FEN = BOARD + " w - - 0 1"

    BAD_FENS = {
        "走子方写成 x": BOARD + " x - - 0 1",
        "缺少走子方（只有棋盘）": BOARD,
        "走子方大写 W": BOARD + " W - - 0 1",
        "半回合 -1": BOARD + " w - - -1 1",
        "回合数 0": BOARD + " w - - 0 0",
        "回合数不是数字": BOARD + " w - - 0 one",
        "半回合不是数字": BOARD + " w - - x 1",
        "多一段（7 段）": BOARD + " w - - 0 1 2",
        "缺最后一段（5 段）": BOARD + " w - - 0",
        "易位段不是 -": BOARD + " w KQ - 0 1",
        "过路兵段不是 -": BOARD + " w - e3 0 1",
        "棋盘不足 10 行": "9/9/9 w - - 0 1",
    }

    def test_fen_structure_accepts_valid(self):
        self.assertEqual(server.check_fen({"fen": self.VALID_FEN}), self.VALID_FEN)
        self.assertEqual(server.check_fen({"fen": self.BOARD + " b - - 12 34"}),
                         self.BOARD + " b - - 12 34")
        # 内部生成器（boardToFEN / rules.board_to_fen）固定输出六段，必须原样通过
        board, red = server.rules.parse_fen(server.rules.START_FEN)
        internal = server.rules.board_to_fen(board, red)
        self.assertEqual(server.check_fen({"fen": internal}), internal)
        # 多余空白按单空格规范化，不会被误杀
        spaced = "  " + self.VALID_FEN.replace(" ", "   ") + "  "
        self.assertEqual(server.check_fen({"fen": spaced}), self.VALID_FEN)

    def test_fen_structure_rejects(self):
        for name, fen in self.BAD_FENS.items():
            with self.assertRaises(server.BadRequest, msg=name) as cm:
                server.check_fen({"fen": fen})
            self.assertEqual(cm.exception.code, "invalid_fen", name)

    def test_require_engine_best(self):
        self.assertEqual(server.require_engine_best({"best": "h2e2"}), {"best": "h2e2"})
        self.assertEqual(server.require_engine_best({"best": "(none)"})["best"], "(none)")
        for empty in ({"best": ""}, {"best": "   "}, {}):
            with self.assertRaises(RuntimeError):
                server.require_engine_best(empty)

    def test_filter_legal(self):
        board, red = server.rules.parse_fen(server.rules.START_FEN)
        keep = server.filter_legal(["h2e2", "a0a9", "zz99"], board, red)
        self.assertEqual(keep, ["h2e2"])

    def test_book_top_alts_covers_mirror(self):
        top = server.book_top({"h2e2": 100, "b2e2": 20, "c3c4": 50})
        self.assertEqual(top[0]["uci"], "h2e2")
        self.assertEqual(sorted(top[0]["alts"]), ["b2e2", "h2e2"])
        self.assertEqual(top[1]["alts"], ["c3c4"])


class _FixedRng:
    """按给定序列返回随机数的假 RNG，让"选哪一组"可复现。"""

    def __init__(self, values):
        self.values = list(values)

    def random(self):
        return self.values.pop(0)


class BookPositionIndex(unittest.TestCase):
    """开局库按局面键索引：转置复用、镜像兜底、返回前过滤非法着法。"""

    def test_root_has_common_first_moves(self):
        node = server.book_probe([])
        for uci, name in (("h2e2", "中炮"), ("c3c4", "仙人指路"), ("c0e2", "飞相"),
                          ("b0c2", "起马"), ("h2d2", "过宫炮"), ("b2d2", "士角炮")):
            self.assertIn(uci, node, name)

    def test_transposition_shares_one_node(self):
        a = server.book_probe(["h2e2", "h9g7", "h0g2"])
        b = server.book_probe(["h0g2", "h9g7", "h2e2"])   # 同一局面，着法顺序不同
        self.assertTrue(a)
        self.assertEqual(a, b)

    def test_deep_transposition_shares_one_node(self):
        a = server.book_probe(["h2e2", "h9g7", "h0g2", "i9h9", "i0h0"])
        b = server.book_probe(["h0g2", "h9g7", "h2e2", "i9h9", "i0h0"])
        self.assertTrue(a)
        self.assertEqual(a, b)

    def test_mirror_fallback(self):
        # 炮八平五 与 炮二平五 是左右镜像局面：候选应互为镜像，权重一致
        a = server.book_probe(["b2e2"])
        b = server.book_probe(["h2e2"])
        self.assertTrue(a and b)
        self.assertEqual({server.rules.mirror_uci(u): w for u, w in a.items()}, b)

    def test_out_of_book_returns_none(self):
        self.assertIsNone(server.book_probe(["h2c2"]))    # 炮二平七：库外
        self.assertIsNone(server.book_probe(["zz99"]))

    def test_all_returned_moves_are_legal(self):
        probes = [[], ["h2e2"], ["c3c4"], ["c0e2"], ["b0c2"], ["h2d2"], ["b2d2"],
                  ["h2e2", "h9g7"], ["h2e2", "h9g7", "h0g2", "i9h9"]]
        for moves in probes:
            node = server.book_probe(moves)
            self.assertIsNotNone(node, moves)
            board, red = server.rules.replay(moves)
            side = server.rules.RED if red else server.rules.BLACK
            legal = set(server.rules.legal_uci(board, side))
            self.assertTrue(set(node) <= legal, moves)
            for w in node.values():
                self.assertGreater(w, 0)

    def test_main_lines_stay_in_book(self):
        """主流开局主线逐手都在库里（顺炮 / 仙人指路 / 五九炮过河车）。"""
        lines = [
            ["h2e2", "h7e7", "h0g2", "h9g7", "i0h0", "i9i8"],
            ["c3c4", "b7c7", "h2e2", "c9e7", "h0g2"],
            ["h2e2", "h9g7", "h0g2", "i9h9", "i0h0", "b9c7", "c3c4", "g6g5"],
        ]
        for line in lines:
            for i, uci in enumerate(line):
                node = server.book_probe(line[:i])
                self.assertIsNotNone(node, "%s 第 %d 手断链" % (" ".join(line[:i]), i + 1))
                self.assertIn(uci, node, "%s 第 %d 手不在库" % (" ".join(line[:i]), i + 1))


class BookSelection(unittest.TestCase):
    """首着多样性：镜像合并后按组加权，常见首着都能出现，冷门孤例被挡掉。"""

    SYSTEMS = {"b2e2": "中炮", "c3c4": "仙人指路", "c0e2": "飞相",
               "b0c2": "起马", "b2f2": "过宫炮", "b2d2": "士角炮",
               "b0a2": "边马", "b2g2": "冷门"}

    def _system(self, uci):
        return self.SYSTEMS[min(uci, server.rules.mirror_uci(uci))]

    def test_first_move_diversity(self):
        node = server.book_probe([])
        rng = random.Random(2026)
        counts = collections.Counter(self._system(server.book_pick(node, rng))
                                     for _ in range(6000))
        for name in ("中炮", "仙人指路", "飞相", "起马", "过宫炮", "士角炮"):
            share = counts[name] / 6000.0
            self.assertGreaterEqual(share, 0.03, "%s 只占 %.1f%%" % (name, share * 100))
            self.assertLessEqual(share, 0.60, "%s 占 %.1f%%" % (name, share * 100))
        self.assertEqual(counts["中炮"], max(counts.values()), "中炮应仍是最热首着")
        self.assertEqual(counts["冷门"] + counts["边马"], 0, "权重不足 2% 的孤例首着不应出现")

    def test_pick_only_returns_legal_and_filtered(self):
        node = {"h2e2": 100, "b2e2": 20, "c3c4": 50, "a0a1": 1}
        rng = random.Random(7)
        picks = {server.book_pick(node, rng) for _ in range(500)}
        self.assertTrue(picks <= {"h2e2", "b2e2", "c3c4"}, picks)

    def test_book_top_merges_mirrors(self):
        top = server.book_top({"h2e2": 100, "b2e2": 20, "c3c4": 50})
        self.assertEqual([c["uci"] for c in top], ["h2e2", "c3c4"])
        self.assertEqual(top[0]["wvl"], 120)
        self.assertEqual(top[1]["wvl"], 50)

    def test_book_top_covers_every_selectable_group(self):
        node = server.book_probe([])
        rng = random.Random(11)
        shown = {c["uci"] for c in server.book_top(node)}
        for _ in range(200):
            pick = server.book_pick(node, rng)
            self.assertIn(min(pick, server.rules.mirror_uci(pick)),
                          {min(u, server.rules.mirror_uci(u)) for u in shown})


class BookGuard(unittest.TestCase):
    """书着质量兜底：触发条件、裁决规则、替换与保留。"""

    def test_risky(self):
        self.assertTrue(server.book_risky({"h2e2": 1000, "c3c4": 40}, "c3c4"))
        self.assertFalse(server.book_risky({"h2e2": 1000, "c3c4": 300}, "c3c4"))
        # 数据很薄：只有选次热着法才复核，选最热着法不花引擎时间
        self.assertTrue(server.book_risky({"a0a1": 5, "a0a2": 4}, "a0a2"))
        self.assertFalse(server.book_risky({"a0a1": 5, "a0a2": 4}, "a0a1"))
        self.assertFalse(server.book_risky({"a0a1": 5}, "a0a1"))          # 单候选没得选

    def test_risky_counts_mirror_group(self):
        # 起马的两个镜像手各 60，合计 120，已达到最热着的 12%：不该判冷门
        self.assertFalse(server.book_risky({"h2e2": 1000, "h0g2": 60, "b0c2": 60}, "h0g2"))

    def test_guard_decision_keeps_close_move(self):
        lines = [{"uci": "h2e2", "score": "cp 40"}, {"uci": "c3c4", "score": "cp 10"}]
        self.assertEqual(server.guard_decision("c3c4", lines), (True, "h2e2"))
        self.assertEqual(server.guard_decision("h2e2", lines), (True, "h2e2"))

    def test_guard_decision_replaces_far_move(self):
        lines = [{"uci": "h2e2", "score": "cp 90"}, {"uci": "c3c4", "score": "cp 10"}]
        self.assertEqual(server.guard_decision("c3c4", lines), (False, "h2e2"))

    def test_guard_decision_missing_from_top(self):
        lines = [{"uci": "h2e2", "score": "cp 10"}, {"uci": "c3c4", "score": "cp 5"}]
        self.assertEqual(server.guard_decision("b2d2", lines), (False, "h2e2"))

    def test_guard_decision_exact_score(self):
        # 掉出前 N 但有定向评分：分差在阈值内保留，超阈值替换
        lines = [{"uci": "h2e2", "score": "cp 30"}, {"uci": "c3c4", "score": "cp 10"}]
        self.assertEqual(server.guard_decision("b2d2", lines, "cp 5"), (True, "h2e2"))
        self.assertEqual(server.guard_decision("b2d2", lines, "cp -40"), (False, "h2e2"))

    def test_guard_decision_mate(self):
        lines = [{"uci": "h2e2", "score": "mate 3"}, {"uci": "c3c4", "score": "cp 10"}]
        self.assertEqual(server.guard_decision("c3c4", lines)[0], False)

    def test_guard_decision_empty_keeps_book(self):
        self.assertEqual(server.guard_decision("c3c4", []), (True, "c3c4"))

    def _with_guard(self, lines, exact, fn):
        orig_s, orig_v = server.book_guard_search, server.book_guard_score
        server.book_guard_search = lambda moves, level: lines
        server.book_guard_score = lambda moves, pick, level: exact
        try:
            return fn()
        finally:
            server.book_guard_search, server.book_guard_score = orig_s, orig_v

    def test_book_choose_verified(self):
        node = {"h2e2": 1000, "c3c4": 40}      # c3c4 只占 4%，会触发复核
        lines = [{"uci": "h2e2", "score": "cp 40"}, {"uci": "c3c4", "score": "cp 20"}]
        best, state, out = self._with_guard(
            lines, None, lambda: server.book_choose(["h2e2"], node, 3,
                                                    rng=_FixedRng([0.9, 0.5])))
        self.assertEqual((best, state), ("c3c4", "verified"))
        self.assertEqual(out, lines)

    def test_book_choose_fallback(self):
        node = {"h2e2": 1000, "c3c4": 40}
        lines = [{"uci": "h2e2", "score": "cp 60"}, {"uci": "c3c4", "score": "cp 0"}]
        best, state, _ = self._with_guard(
            lines, None, lambda: server.book_choose(["h2e2"], node, 3,
                                                    rng=_FixedRng([0.9, 0.5])))
        self.assertEqual((best, state), ("h2e2", "fallback"))

    def test_book_choose_uses_targeted_score(self):
        # 书着掉出前 3，但定向评分只差 30cp：保留书着（不误伤正常书着）
        node = {"h2e2": 1000, "c3c4": 40}
        lines = [{"uci": "h2e2", "score": "cp 30"}, {"uci": "g3g4", "score": "cp 10"}]
        best, state, _ = self._with_guard(
            lines, "cp 0", lambda: server.book_choose(["h2e2"], node, 3,
                                                     rng=_FixedRng([0.9, 0.5])))
        self.assertEqual((best, state), ("c3c4", "verified"))

    def test_book_choose_skips_guard_for_hot_move(self):
        node = {"h2e2": 1000, "c3c4": 900}    # 9 成热度，不该花引擎时间
        best, state, lines = self._with_guard(
            None, None, lambda: server.book_choose(["h2e2"], node, 3,
                                                   rng=_FixedRng([0.9, 0.5])))
        self.assertEqual(state, "ok")
        self.assertEqual(lines, None)
        self.assertIn(best, node)

    def test_book_choose_keeps_book_when_engine_fails(self):
        node = {"h2e2": 1000, "c3c4": 40}
        best, state, lines = self._with_guard(
            None, None, lambda: server.book_choose(["h2e2"], node, 3,
                                                   rng=_FixedRng([0.9, 0.5])))
        self.assertEqual(state, "ok")          # 复核拿不到结果 -> 保留书着
        self.assertEqual(best, "c3c4")


@unittest.skipUnless(api_alive(), "本机服务未启动，跳过接口测试")
class LiveRequestValidation(unittest.TestCase):
    """真接口回归：非法输入必须 400，且引擎进程不能被搞挂（PID 不变、无重启）。"""

    FACE_FEN = RequestValidation.FACE_FEN

    def _health(self):
        with urllib.request.urlopen(API + "/health", timeout=5) as r:
            return server.json.loads(r.read().decode("utf-8"))

    def test_bad_moves_return_400_and_engine_survives(self):
        pid = self._health().get("engine_pid")
        self.assertIsInstance(pid, int)
        cases = [
            ("/ai", {"moves": ["a0a9"]}, "illegal_move"),                 # 苏芮复现用例
            ("/ai", {"moves": ["h9g7"]}, "illegal_move"),                 # 走对方的子
            ("/ai", {"moves": ["zz99"]}, "invalid_move"),                 # 格式错
            ("/ai", {"moves": [12]}, "invalid_move"),                     # 类型错
            ("/ai", {"moves": "h2e2"}, "invalid_moves"),                  # 不是数组
            ("/ai", {"moves": [], "fen": "9/9/9"}, "invalid_fen"),        # FEN 非法
            ("/ai", {"moves": ["e4d4"], "fen": self.FACE_FEN}, "illegal_move"),  # 送将
            ("/analyze", {"moves": ["a0a9"]}, "illegal_move"),
            ("/ai_theme", {"moves": ["a0a9"], "allow": ["h2e2"]}, "illegal_move"),
            ("/ai_theme", {"moves": [], "allow": ["a0a9"]}, "invalid_allow"),
            ("/ai_exclude", {"moves": ["a0a9"]}, "illegal_move"),
        ]
        for path, payload, code in cases:
            status, data = api_post_raw(path, payload)
            self.assertEqual(status, 400, (path, payload, data))
            self.assertFalse(data["ok"], (path, payload, data))
            self.assertEqual(data["code"], code, (path, payload, data))
            self.assertTrue(data["error"], (path, payload, data))
            self.assertIsInstance(data["error"], str)
        # 引擎进程没换（PID 不变 => 没被看门狗重启过），且服务仍能正常出招
        self.assertEqual(self._health().get("engine_pid"), pid)
        ok = api_post("/ai", {"moves": [], "level": 1, "nobook": True})
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(len(ok["best"]), 4, ok)
        self.assertEqual(self._health().get("engine_pid"), pid)

    def test_bad_fen_structure_rejected_everywhere(self):
        """非法 FEN 结构：四个接口都必须 400 invalid_fen，且引擎不能被搞挂。"""
        pid = self._health().get("engine_pid")
        board = RequestValidation.BOARD
        bad_fens = [
            board + " x - - 0 1",      # 走子方 x
            board,                     # 缺段（只有棋盘）
            board + " W - - 0 1",      # 大写 W
            board + " w - - -1 1",     # 半回合 -1
            board + " w - - 0 0",      # 回合数 0
            board + " w - - 0",        # 缺一段
            board + " w KQ - 0 1",     # 易位段非法
            board + " w - e3 0 1",     # 过路兵段非法
        ]
        endpoints = [
            ("/ai", {}),
            ("/ai_theme", {"allow": ["c5c6"]}),
            ("/ai_exclude", {"exclude": ["c5c6"]}),
            ("/analyze", {"movetime": 300}),
        ]
        for path, extra in endpoints:
            for fen in bad_fens:
                payload = {"moves": [], "level": 1, "fen": fen, "nobook": True}
                payload.update(extra)
                status, data = api_post_raw(path, payload)
                self.assertEqual(status, 400, (path, fen, data))
                self.assertEqual(data["code"], "invalid_fen", (path, fen, data))
                self.assertFalse(data["ok"], (path, fen, data))
                self.assertTrue(data["error"], (path, fen, data))
        self.assertEqual(self._health().get("engine_pid"), pid)
        ok = api_post("/ai", {"moves": [], "level": 1, "nobook": True})
        self.assertTrue(ok["ok"], ok)

    def test_valid_fen_still_works_everywhere(self):
        """合法六段 FEN 的对照：四个接口都要正常返回着法。"""
        fen = RequestValidation.VALID_FEN
        for path, extra in (("/ai", {}), ("/analyze", {"movetime": 300}),
                            ("/ai_theme", {"allow": ["c5c6"], "force": True}),
                            ("/ai_exclude", {"exclude": ["c5c6"]})):
            payload = {"moves": [], "level": 1, "fen": fen, "nobook": True}
            payload.update(extra)
            status, data = api_post_raw(path, payload)
            self.assertEqual(status, 200, (path, data))
            self.assertTrue(data["ok"], (path, data))
            self.assertEqual(len(data["best"]), 4, (path, data))
            self.assertNotEqual(data["best"], "(none)", (path, data))

    def test_theme_never_returns_empty_200(self):
        """套路无可用着法时不能是 200 + best:""（那正是引擎崩溃时的症状）。"""
        payload = {"moves": [], "level": 1, "fen": RequestValidation.VALID_FEN,
                   "nobook": True, "allow": ["f0e0"]}
        status, data = api_post_raw("/ai_theme", payload)
        self.assertFalse(status == 200 and data.get("ok") and not data.get("best"), data)
        if status != 200:
            self.assertEqual(data["code"], "theme_unavailable", data)

    def test_book_error_reported_when_unavailable(self):
        data = self._health()
        # 正常部署下没有库错误；有错时必须是可读文案而不是空库
        if server.BOOK_ERROR:
            self.assertIn("build_book.py", data["book_error"])
        else:
            self.assertIsNone(data["book_error"])
            self.assertEqual(data["book_format"], 2)
            self.assertEqual(data["book"], 10841)


@unittest.skipUnless(api_alive(), "本机服务未启动，跳过接口测试")
class LiveAPI(unittest.TestCase):
    def test_health(self):
        with urllib.request.urlopen(API + "/health", timeout=5) as r:
            data = server.json.loads(r.read().decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertIn("Pikafish", data["engine"])
        self.assertEqual(data["book"], len(server.BOOK_TREE))

    def test_progress_shape(self):
        with urllib.request.urlopen(API + "/progress", timeout=5) as r:
            data = server.json.loads(r.read().decode("utf-8"))
        self.assertTrue(data["ok"])
        for key in ("active", "depth", "nodes", "nps", "score", "pv", "elapsed"):
            self.assertIn(key, data)

    def test_stop_when_idle(self):
        data = api_post("/stop", {})
        self.assertTrue(data["ok"])

    def test_ai_with_fen(self):
        # 摆谱局面：红车 + 双方将帅，引擎必须按这个 FEN 搜索而不是 startpos
        fen = "3k5/9/9/9/2R6/9/9/9/9/5K3 w - - 0 1"
        data = api_post("/ai", {"moves": [], "level": 2, "nobook": True, "fen": fen})
        self.assertTrue(data["ok"], data)
        self.assertEqual(len(data["best"]), 4, data)
        self.assertNotEqual(data["best"], "(none)")

    def test_ai_after_fen_has_legal_uci(self):
        # 无红炮的摆谱局面：引擎不能凭空走炮
        fen = "3k5/9/9/9/9/9/9/9/9/4K3R w - - 0 1"
        data = api_post("/ai", {"moves": [], "level": 2, "nobook": True, "fen": fen})
        self.assertTrue(data["ok"], data)
        self.assertEqual(len(data["best"]), 4)
        # 红方只有帅（e 列）和车（i 列）：着法起点只可能是这两列
        self.assertIn(data["best"][0], "ei", data["best"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
