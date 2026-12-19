# -*- coding: utf-8 -*-
"""一次性构建工具：把 ElephantEye 官方 BOOK.DAT（Zobrist 哈希开局库）翻译成
"局面键 -> 候选着法 + 权重" 的 JSON 开局库，供 server.py 离线查询。

与旧版的区别（为什么换成局面键）
--------------------------------
旧版按"着法序列"（"h2e2 h9g7 h0g2"）做键，同一个局面经不同着法顺序到达时
会被存成不同节点：5.1 万个键里只有 4,755 个真正不同的局面，体积 5 MB，
其中约 90% 是转置/镜像重复，而且玩家一旦走出一手书外着法就再也回不到库里。

BOOK.DAT 本身是按局面哈希（Zobrist lock1）存的，所以新版直接以局面键为键：
  * 同一局面的任何着法顺序都复用同一节点（转置命中）；
  * 文件从 5.0 MB 降到约 0.25 MB，启动加载更快；
  * 玩家走出书外着法后，只要局面仍在库里，AI 依然能按库应招。

候选着法在服务端还会再做一次合法性过滤（见 server.py），因此这里即使收录了
从起点暂不可达的局面（BOOK.DAT 里有、但 24 手内走不到），也不会走出非法着。

用法：python build_book.py
输出：book_tree.json（生成物，不要手改）
"""
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import xiangqi_rules as xr  # noqa: E402

BOOK_DAT = os.path.join(HERE, "BOOK.DAT")
OUT_FILE = os.path.join(HERE, "book_tree.json")
MAX_PLY = 24          # 开局库只覆盖前 12 回合（24 个半回合）
BOOK_FORMAT = 2       # 2 = 按"局面键"索引（v1 是旧的"着法序列"索引）


def load_records(path):
    """读 BOOK.DAT：每条 8 字节 = 4B lock1 + 2B 着法 + 2B 权重。"""
    with open(path, "rb") as f:
        data = f.read()
    recs = []
    for off in range(0, len(data) - 7, 8):
        lock, wmv, wvl = struct.unpack_from("<IHH", data, off)
        recs.append((lock, wmv, wvl))
    recs.sort(key=lambda r: r[0])
    return recs


def decode_move(wmv):
    """ElephantEye 的着法编码 -> UCI；坐标越界返回 None。"""
    fr, fc = xr.from_sq(wmv & 255)
    tr, tc = xr.from_sq((wmv >> 8) & 255)
    if not (0 <= fr <= 9 and 0 <= tr <= 9 and 0 <= fc <= 8 and 0 <= tc <= 8):
        return None
    return xr.uci_of(fr * 9 + fc, tr * 9 + tc)


def build_positions(recs):
    """lock1 -> {uci: 权重}。同一局面同一着法出现多次时取较大权重。"""
    positions = {}
    bad = 0
    for lock, wmv, wvl in recs:
        uci = decode_move(wmv)
        if uci is None:
            bad += 1
            continue
        node = positions.setdefault("%08x" % lock, {})
        if wvl > node.get(uci, 0):
            node[uci] = wvl
    return positions, bad


def walk_book(positions, max_ply=MAX_PLY):
    """从初始局面沿"库里有的着法"展开，校验每步合法并与局面键一致。

    返回统计：可达局面数、有库记录的局面数、边数、最大手数、非法着法（应为 0）。
    """
    board, red = xr.parse_fen(xr.START_FEN)
    start_key = xr.pos_key(board, red)
    seen = {start_key}
    stack = [(board, red, 0, start_key)]
    edges = set()
    covered = set()          # 真正在库里有候选着法的局面
    illegal = []
    deepest = 0
    while stack:
        board, red, ply, key = stack.pop()
        deepest = max(deepest, ply)
        if ply >= max_ply:
            continue
        node = positions.get(key)
        mirrored = False
        if node is None:
            node = positions.get(xr.pos_key(xr.mirror_board(board), red))
            mirrored = node is not None
        if node is None:
            continue
        covered.add(key)
        side = xr.RED if red else xr.BLACK
        legal = set(xr.legal_uci(board, side))
        for uci, _w in node.items():
            real = xr.mirror_uci(uci) if mirrored else uci
            if real not in legal:
                illegal.append((key, real, xr.board_to_fen(board, red)))
                continue
            edges.add((key, real))
            frm, to = xr.move_to_sq(real)
            nb = xr.apply_move(board, frm, to)
            nk = xr.pos_key(nb, not red)
            if nk not in seen:
                seen.add(nk)
                stack.append((nb, not red, ply + 1, nk))
    return {"positions": len(seen), "covered": len(covered), "edges": len(edges),
            "max_ply": deepest, "illegal": illegal}


def main():
    recs = load_records(BOOK_DAT)
    positions, bad = build_positions(recs)
    print("BOOK.DAT: %d 条记录 / %d 个局面（解码失败 %d）" % (len(recs), len(positions), bad))

    stats = walk_book(positions)
    if stats["illegal"]:
        print("!! 发现 %d 条非法书着，前 3 条：" % len(stats["illegal"]))
        for row in stats["illegal"][:3]:
            print("   ", row)
        raise SystemExit(1)
    print("库内可达局面：%d（有库记录 %d，最大 %d 手），边 %d，非法着法 0"
          % (stats["positions"], stats["covered"], stats["max_ply"], stats["edges"]))

    doc = {"format": BOOK_FORMAT, "max_ply": MAX_PLY, "positions": positions}
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print("已写出 %s：%d 字节，%d 个局面，%d 条候选着法"
          % (OUT_FILE, os.path.getsize(OUT_FILE), len(positions),
             sum(len(v) for v in positions.values())))


if __name__ == "__main__":
    main()
