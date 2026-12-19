# -*- coding: utf-8 -*-
"""中国象棋规则与局面哈希（纯标准库，供 build_book.py 与 server.py 共用）。

只做两件事：
1. 棋盘表示 + 走法生成/合法性判定（与前端 index.html 的规则一致：
   棋盘是长度 90 的一维数组，idx = row * 9 + col，row 0 是红方底线）；
2. ElephantEye（BOOK.DAT 的来源引擎）同款 Zobrist 哈希：用 RC4(key=0)
   生成随机表，lock1 就是 BOOK.DAT 记录里的 4 字节局面键。

服务端靠 lock1 做"局面 -> 候选着法"查找，因此同一局面的不同着法顺序
（转置）会命中同一条记录，这正是开局库去重的基础。
"""
import struct

RED, BLACK = "r", "b"
FILES = "abcdefghi"
START_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR"


# ============ 棋盘 / 走法 ============
def parse_fen(fen):
    """FEN -> (board, red_to_move)。board 长度 90，row 0 = 红方底线。"""
    board = [None] * 90
    parts = (fen or START_FEN).split()
    for ri, row in enumerate(parts[0].split("/")):
        r = 9 - ri
        c = 0
        for ch in row:
            if ch.isdigit():
                c += int(ch)
            else:
                if c < 9:
                    board[r * 9 + c] = ch
                c += 1
    red = len(parts) < 2 or parts[1] != "b"
    return board, red


def board_to_fen(board, red_to_move):
    rows = []
    for r in range(9, -1, -1):
        s, empty = "", 0
        for c in range(9):
            p = board[r * 9 + c]
            if not p:
                empty += 1
                continue
            if empty:
                s += str(empty)
                empty = 0
            s += p
        if empty:
            s += str(empty)
        rows.append(s)
    return "/".join(rows) + (" w" if red_to_move else " b") + " - - 0 1"


def side_of(p):
    return RED if p.isupper() else BLACK


def in_board(r, c):
    return 0 <= r <= 9 and 0 <= c <= 8


def pseudo_moves(board, i, side):
    """伪合法着法（不检查走后是否被将）：返回目标格 idx 列表。"""
    p = board[i]
    if p is None or side_of(p) != side:
        return []
    t = p.upper()
    row, col = divmod(i, 9)
    res = []

    def add(r, c):
        if not in_board(r, c):
            return
        q = board[r * 9 + c]
        if q is None or side_of(q) != side:
            res.append(r * 9 + c)

    if t == "K":
        r0, r1 = (0, 2) if side == RED else (7, 9)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = row + dr, col + dc
            if r0 <= rr <= r1 and 3 <= cc <= 5:
                add(rr, cc)
        # 白脸将不在这里生成"飞过去吃将"的着法：由 king_attacked 统一判定
        # （与前端 index.html 的 pseudoMoves 一致）
    elif t == "A":
        r0, r1 = (0, 2) if side == RED else (7, 9)
        for dr, dc in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            rr, cc = row + dr, col + dc
            if r0 <= rr <= r1 and 3 <= cc <= 5:
                add(rr, cc)
    elif t == "B":
        r0, r1 = (0, 4) if side == RED else (5, 9)
        for dr, dc in ((2, 2), (2, -2), (-2, 2), (-2, -2)):
            rr, cc = row + dr, col + dc
            if r0 <= rr <= r1 and 0 <= cc <= 8 and \
                    board[(row + dr // 2) * 9 + (col + dc // 2)] is None:
                add(rr, cc)
    elif t == "N":
        for dr, dc, lr, lc in ((2, 1, 1, 0), (2, -1, 1, 0), (-2, 1, -1, 0), (-2, -1, -1, 0),
                               (1, 2, 0, 1), (1, -2, 0, -1), (-1, 2, 0, 1), (-1, -2, 0, -1)):
            # 蹩马腿；落点不能是自己的子（这条与前端 pseudoMoves 的 N 分支一致）
            if in_board(row + dr, col + dc) and in_board(row + lr, col + lc) and \
                    board[(row + lr) * 9 + (col + lc)] is None:
                add(row + dr, col + dc)
    elif t == "R":
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = row + dr, col + dc
            while in_board(rr, cc):
                q = board[rr * 9 + cc]
                if q is None:
                    res.append(rr * 9 + cc)
                else:
                    if side_of(q) != side:
                        res.append(rr * 9 + cc)
                    break
                rr += dr
                cc += dc
    elif t == "C":
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = row + dr, col + dc
            jumped = False
            while in_board(rr, cc):
                q = board[rr * 9 + cc]
                if not jumped:
                    if q is None:
                        res.append(rr * 9 + cc)
                    else:
                        jumped = True
                else:
                    if q is not None:
                        if side_of(q) != side:
                            res.append(rr * 9 + cc)
                        break
                rr += dr
                cc += dc
    elif t == "P":
        if side == RED:
            add(row + 1, col)
            if row >= 5:          # 过河后才能左右平移
                add(row, col - 1)
                add(row, col + 1)
        else:
            add(row - 1, col)
            if row <= 4:
                add(row, col - 1)
                add(row, col + 1)
    return res


def find_king(board, side):
    target = "K" if side == RED else "k"
    for i, p in enumerate(board):
        if p == target:
            return i
    return -1


def apply_move(board, frm, to):
    nb = list(board)
    nb[to] = nb[frm]
    nb[frm] = None
    return nb


def king_attacked(board, side):
    k = find_king(board, side)
    if k < 0:
        return True
    opp = BLACK if side == RED else RED
    for i, p in enumerate(board):
        if p is not None and side_of(p) == opp and k in pseudo_moves(board, i, opp):
            return True
    # 白脸将：两将同列且中间无子也算被攻击（将帅不能照面）
    ek = find_king(board, opp)
    if ek >= 0 and ek % 9 == k % 9:
        col = k % 9
        lo, hi = sorted((k // 9, ek // 9))
        if not any(board[r * 9 + col] is not None for r in range(lo + 1, hi)):
            return True
    return False


def legal_moves(board, side):
    """真正合法的着法：[(from, to)]。"""
    out = []
    for i, p in enumerate(board):
        if p is None or side_of(p) != side:
            continue
        for to in pseudo_moves(board, i, side):
            if not king_attacked(apply_move(board, i, to), side):
                out.append((i, to))
    return out


def uci_of(frm, to):
    fr, fc = divmod(frm, 9)
    tr, tc = divmod(to, 9)
    return "%s%d%s%d" % (FILES[fc], fr, FILES[tc], tr)


def move_to_sq(uci):
    """'h2e2' -> (from_idx, to_idx)；格式不对返回 None。"""
    if not isinstance(uci, str) or len(uci) != 4:
        return None
    if uci[0] not in FILES or uci[2] not in FILES:
        return None
    if not (uci[1].isdigit() and uci[3].isdigit()):
        return None
    fr, tr = int(uci[1]), int(uci[3])
    if not (0 <= fr <= 9 and 0 <= tr <= 9):
        return None
    return FILES.index(uci[0]) + fr * 9, FILES.index(uci[2]) + tr * 9


def legal_uci(board, side):
    return [uci_of(f, t) for f, t in legal_moves(board, side)]


def replay(moves):
    """从初始局面重放着法序列 -> (board, red_to_move)；序列不可重放时返回 None。

    这里只做"起手格必须有子"的粗校验：开局库查表只需要局面，不需要逐步合法性；
    真正的合法性由 serve 端在返回前用 legal_uci 再过滤一次。
    """
    board, red = parse_fen(START_FEN)
    for m in moves or []:
        sq = move_to_sq(m)
        if sq is None:
            return None
        frm, to = sq
        if board[frm] is None:
            return None
        board = apply_move(board, frm, to)
        red = not red
    return board, red


def mirror_board(board):
    """左右镜像（file 0<->8）。象棋规则左右对称，镜像局面与原著法等价。"""
    nb = [None] * 90
    for i, p in enumerate(board):
        if p is not None:
            r, c = divmod(i, 9)
            nb[r * 9 + (8 - c)] = p
    return nb


def mirror_uci(uci):
    return "%s%s%s%s" % (FILES[8 - FILES.index(uci[0])], uci[1],
                         FILES[8 - FILES.index(uci[2])], uci[3])


# ============ Zobrist（与 ElephantEye BOOK.DAT 一致） ============
class _RC4:
    """base/rc4prng.h 的 InitZero：key 为 4 字节全 0。"""

    def __init__(self):
        self.s = list(range(256))
        j = 0
        for i in range(256):
            j = (j + self.s[i] + 0) & 255
            self.s[i], self.s[j] = self.s[j], self.s[i]
        self.x = 0
        self.y = 0

    def next_byte(self):
        self.x = (self.x + 1) & 255
        self.y = (self.y + self.s[self.x]) & 255
        self.s[self.x], self.s[self.y] = self.s[self.y], self.s[self.x]
        return self.s[(self.s[self.x] + self.s[self.y]) & 255]

    def next_long(self):
        b = [self.next_byte() for _ in range(4)]
        return b[0] | (b[1] << 8) | (b[2] << 16) | (b[3] << 24)


def _build_zobrist():
    rc4 = _RC4()
    z = lambda: (rc4.next_long(), rc4.next_long(), rc4.next_long())  # key, lock0, lock1
    player = z()
    table = [[z() for _ in range(256)] for _ in range(14)]
    return player, table


_ZOBR_PLAYER, _ZOBR_TABLE = _build_zobrist()
_PT_INDEX = {"K": 0, "A": 1, "B": 2, "N": 3, "R": 4, "C": 5, "P": 6}


def _to_sq(row, col):
    """内部坐标 -> ElephantEye 方格号（file 3..11, rank 3..12）。"""
    return (col + 3) + ((9 - row) + 3) * 16


def from_sq(sq):
    """ElephantEye 方格号 -> (row, col)。"""
    f = sq & 15
    r = sq >> 4
    return 9 - (r - 3), f - 3


def mirror_sq(sq):
    f = sq & 15
    r = sq >> 4
    return (14 - f) + r * 16


def zobrist_lock1(board, red_to_move):
    l1 = 0
    for i, p in enumerate(board):
        if p is None:
            continue
        row, col = divmod(i, 9)
        idx = _PT_INDEX[p.upper()] + (7 if p.islower() else 0)
        l1 ^= _ZOBR_TABLE[idx][_to_sq(row, col)][2]
    if not red_to_move:
        l1 ^= _ZOBR_PLAYER[2]
    return l1


def pos_key(board, red_to_move):
    """局面键：8 位小写十六进制（BOOK.DAT 的 lock1）。"""
    return "%08x" % zobrist_lock1(board, red_to_move)
