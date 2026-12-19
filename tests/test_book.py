# -*- coding: utf-8 -*-
"""开局库数据完整性测试：结构、与 BOOK.DAT 的一致性、可达着法合法性。

`book_tree.json` 是生成物，这些用例保证它没有被手改、也没有在重新生成时跑偏。
运行：python -m unittest discover -s tests
"""
import json
import os
import re
import sys
import unittest

GUI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gui-web")
sys.path.insert(0, GUI_DIR)
import build_book      # noqa: E402
import server          # noqa: E402
import xiangqi_rules as rules   # noqa: E402

KEY_RE = re.compile(r"^[0-9a-f]{8}$")
UCI_RE = re.compile(r"^[a-i][0-9][a-i][0-9]$")


class BookData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(server.BOOK_FILE, "r", encoding="utf-8") as f:
            cls.doc = json.load(f)
        cls.positions = cls.doc["positions"]

    def test_schema(self):
        self.assertEqual(self.doc.get("format"), 2)
        self.assertEqual(self.doc.get("max_ply"), 24)
        self.assertGreater(len(self.positions), 10000)
        for key, node in self.positions.items():
            self.assertRegex(key, KEY_RE)
            self.assertTrue(node, key)
            for uci, w in node.items():
                self.assertRegex(uci, UCI_RE)
                self.assertIsInstance(w, int)
                self.assertGreater(w, 0)

    def test_generated_file_matches_book_dat(self):
        """生成物必须等于"用 build_book.py 同一套逻辑从 BOOK.DAT 重新翻译"的结果。"""
        recs = build_book.load_records(build_book.BOOK_DAT)
        positions, bad = build_book.build_positions(recs)
        self.assertEqual(bad, 0)
        self.assertEqual(positions, self.positions)

    def test_reachable_book_moves_are_legal(self):
        stats = build_book.walk_book(self.positions, max_ply=10)
        self.assertEqual(stats["illegal"], [])
        self.assertGreater(stats["covered"], 1000)
        self.assertGreater(stats["edges"], 1000)

    def test_root_candidates_are_legal(self):
        board, red = rules.parse_fen(rules.START_FEN)
        legal = set(rules.legal_uci(board, rules.RED))
        node = self.positions[rules.pos_key(board, red)]
        self.assertEqual(len(node), 16)
        self.assertTrue(set(node) <= legal)
        self.assertEqual(max(node.values()), 1473)

    def test_six_common_first_moves_present(self):
        node = server.book_probe([])
        for uci in ("h2e2", "b2e2", "c3c4", "g3g4", "c0e2", "g0e2",
                    "b0c2", "h0g2", "h2d2", "b2f2", "b2d2", "h2f2"):
            self.assertIn(uci, node)


class BookFormat(unittest.TestCase):
    """格式版本：旧 v1 库必须"明确报错 + 纯引擎可用"，不能静默变成空库。"""

    def _write(self, payload):
        import tempfile
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        if isinstance(payload, str):
            f.write(payload)
        else:
            json.dump(payload, f, ensure_ascii=False)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_current_file_loads(self):
        positions, max_ply, err = server.load_book(server.BOOK_FILE)
        self.assertIsNone(err)
        self.assertEqual(len(positions), 10841)
        self.assertEqual(max_ply, 24)

    def test_v1_book_reports_instead_of_empty(self):
        # 旧版是按着法序列做键的字典（没有 format / positions）
        path = self._write({"": {"h2e2": 1473}, "h2e2 h9g7": {"h0g2": 955}})
        positions, _max_ply, err = server.load_book(path)
        self.assertEqual(positions, {})
        self.assertIn("v1", err)
        self.assertIn("build_book.py", err)

    def test_unknown_format_reports(self):
        path = self._write({"format": 3, "positions": {"00000000": {"h2e2": 1}}})
        positions, _max_ply, err = server.load_book(path)
        self.assertEqual(positions, {})
        self.assertIn("format", err)
        self.assertIn("build_book.py", err)

    def test_engine_only_mode_still_works(self):
        """旧库被拒后，服务端各查询接口仍能正常降级（不抛异常、走引擎）。"""
        old = server.BOOK_TREE, server.BOOK_ERROR
        try:
            server.BOOK_TREE = {}
            server.BOOK_ERROR = "stub"
            self.assertIsNone(server.book_probe([]))       # 查库直接落空
            self.assertEqual(server.book_top({}), [])
        finally:
            server.BOOK_TREE, server.BOOK_ERROR = old

    def test_broken_json_reports(self):
        path = self._write("{not json")
        positions, _max_ply, err = server.load_book(path)
        self.assertEqual(positions, {})
        self.assertIn("JSON", err)

    def test_missing_file_reports(self):
        positions, _max_ply, err = server.load_book("/nonexistent/book_tree.json")
        self.assertEqual(positions, {})
        self.assertIn("找不到", err)


class RulesParity(unittest.TestCase):
    """规则实现与前端 index.html 的关键点一致（这里只放会被开局库依赖的部分）。"""

    def test_start_legal_moves(self):
        board, _ = rules.parse_fen(rules.START_FEN)
        self.assertEqual(len(rules.legal_moves(board, rules.RED)), 44)
        self.assertEqual(len(rules.legal_moves(board, rules.BLACK)), 44)

    def test_fen_roundtrip(self):
        board, red = rules.parse_fen(rules.START_FEN)
        self.assertEqual(rules.board_to_fen(board, red), rules.START_FEN + " w - - 0 1")

    def test_facing_kings(self):
        board, red = rules.parse_fen("4k4/9/9/9/9/9/9/9/9/4K4 w - - 0 1")
        self.assertTrue(rules.king_attacked(board, rules.RED))
        # 照面时不能沿中路"飞将"，红帅只能横走
        self.assertEqual(sorted(rules.legal_uci(board, rules.RED)), ["e0d0", "e0f0"])

    def test_knight_cannot_land_on_own_piece(self):
        # 这条曾经漏检：马 a2 落点 c3 有自己的兵，Pikafish 判 Illegal move 后直接退出进程
        moves = "b2b1 b7e7 h0g2 b9c7 b1i1 h9g7 b0a2 a9a8 e0e1 a8f8 e1e2 f8f1".split()
        board, red = rules.replay(moves)
        self.assertNotIn("a2c3", rules.legal_uci(board, rules.RED))


if __name__ == "__main__":
    unittest.main(verbosity=2)
