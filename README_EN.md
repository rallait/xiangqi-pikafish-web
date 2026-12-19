<div align="center">

# Xiangqi (Chinese Chess) AI — Pikafish + Web GUI

**A fully offline, local Xiangqi program**<br>
Top-tier engine · 10,841-position professional opening book · clickable candidate moves · cyber aesthetics

[![Release](https://img.shields.io/github/v/release/rallait/xiangqi-pikafish-web?style=flat-square&color=00e5ff)](../../releases)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078d4?style=flat-square&logo=windows&logoColor=white)](../../releases)
[![License](https://img.shields.io/badge/License-MIT%20%2B%20GPL--3.0-green?style=flat-square)](#licenses)
[![Stars](https://img.shields.io/github/stars/rallait/xiangqi-pikafish-web?style=flat-square&color=ffd24d)](../../stargazers)

**[中文 README](README.md)** · [Ready-to-run zip](../../releases) · [Usage guide](usage.md)

</div>

![Cyber neon theme](docs/screenshot-cyber.png)

<details>
<summary>More theme screenshots (9 total)</summary>

| Sakura | Porcelain |
|---|---|
| ![Sakura](docs/screenshot-sakura.png) | ![Porcelain](docs/screenshot-porcelain.png) |
| **Nocturne** | **Black Gold** |
| ![Nocturne](docs/screenshot-nocturne.png) | ![Black Gold](docs/screenshot-gold.png) |
| **Classic Wood** | **Jade** |
| ![Classic Wood](docs/screenshot-wood.png) | ![Jade](docs/screenshot-jade.png) |
| **Ink Wash** | **Forbidden Gilt** |
| ![Ink Wash](docs/screenshot-ink.png) | ![Forbidden Gilt](docs/screenshot-imperial.png) |

</details>

## Features

- **Strong engine**: Pikafish 2026-09-06, threads and hash adapt to CPU/memory (capped at 8 threads / 512MB), five difficulty levels (default: 2s/move; thinking time scales up as the game deepens; the beginner level uses engine strength limiting rather than only a shorter search)
- **Professional opening book**: 10,841 positions (12,081 moves) translated from Eleeye's `BOOK.DAT`, keyed by position hash so transpositions share one entry, weighted by real professional game statistics — zero-latency master-level openings
- **Book safeguards**: mirror-equivalent moves are merged before sampling (so common first moves such as central cannon, pawn opening, elephant opening, horse opening, cross-palace cannon and palcorner cannon all appear); moves far colder than the position's top move are re-checked by the engine (MultiPV 3, 250 ms, cached per position) and replaced when outside the top 3 or 50 cp behind
- **Clickable candidate moves**: every AI move shows its top-3 candidates (Chinese notation + score + score bar + follow-up lines); **click any candidate to make the AI play that move instead**
- **AI coaching**: every move by either side gets 3–6 sentences — what the move does → its purpose and threat → the follow-up line and risk; recognizes 12 tactical patterns (horse-behind-cannon, double cannon, smothered palace mate, double-rook net, check with gain, pin, discovered check, double attack, winning trade, loose piece under attack, checkmate and check); can be switched off and only reuses the existing score / principal variation / candidates, with no extra engine request
- **AI preview**: in the coach card, hit **AI preview** and choose **3 / 5 moves** to replay the engine's main line step by step on the board (slide animation + start/end highlights + “AI expects…” captions); nothing is actually played, finishing or cancelling, a new game, undo or setup restores the previous position, and moves are locked during the preview
- **Manual position setup**: drop, right-click to add/remove, drag pieces anywhere, keyboard shortcuts (E clear / N start position / S play / Esc exit) and FEN import; usable mid-game, with "I play" and "who moves first" selectors — the engine then plays straight from that position with no book or repertoire
- **Thinking control**: stop the AI at any time; the status line shows live search depth, node count and elapsed time
- **Plain-language evaluation card**: verdicts like "slight advantage" / "winning" instead of raw centipawns, plus an evaluation bar, per-candidate score bars and Chinese-notation principal variation
- **Full rule enforcement**: perpetual check / perpetual chase violations, threefold repetition, 60-move draw rule, facing-kings (flying general) constraint
- **Polished UI**: 9 switchable themes (cyber neon / classic wood / jade / ink wash / porcelain / nocturne / black gold / sakura / forbidden gilt, `?theme=xxx` URL param supported), sliding move animation, landing ripple shockwave, capture shatter effects, full-screen check/checkmate banners, pulsing ring on the checked king, move-path arrows, captured-piece icons, move sounds
- **Move replay**: click any move in the notation to review that position (current move highlighted, captured pieces follow the reviewed ply); click the board / press Esc / hit "back to live" to return
- **Opening-repertoire mode**: the AI sticks to a chosen repertoire (Central Cannon, Elephant Opening, etc.) while adapting to your replies
- **PWA installable**: ships with a web app manifest + service worker — install it as a desktop app from the browser; static assets are cached for instant offline startup
- **English UI**: `gui-web/index-en.html` is a full English interface (piece glyphs and Chinese notation kept); just open `/index-en.html`

## AI Coaching and AI Preview

### AI coaching (the “AI Coach” card on the right)

- **Move-by-move explanations**: every move by you or the AI gets 3–6 sentences — what the move does → its purpose and threat → the follow-up line and risk; sentence patterns rotate so consecutive moves do not read from one template.
- **12 tactical patterns**: horse-behind-cannon, double cannon, smothered palace mate, double-rook net, check with gain, pin, discovered check, double attack, winning trade, loose piece under attack, checkmate and check. Detection only uses the positions before/after the move, legal moves and check/attack relations — it prefers missing a motif over reporting a false one.
- **Principal variation and candidates**: the `pv` and MultiPV candidates already returned for that move explain where the next 1–2 moves lead and why this move was chosen over the runner-up.
- **Toggleable**: untick **On** in the card header to stop generating text; undo removes the commentary for the undone moves, and a new game or a setup position clears it.
- **No extra cost**: only consumes the score, principal variation and candidates from the search that has already run — no additional engine request and no network access.

> **Where the opening book ends and the engine begins**: when the AI move comes from the professional opening book, that move has no engine score or PV attached (the book only stores moves and professional weights). The coach therefore focuses on book intent, the position and tactics; engine score changes and principal variations appear once play leaves the book and the engine selects the move.

### AI preview (inside the coach card)

- **Where**: the **AI preview** button in the AI Coach card, with a **3 / 5 moves** selector next to it.
- **Show, don’t play**: one click runs a single analysis of the current position, takes only the engine’s main line, and replays the next 3 or 5 moves on the board. No move is actually made and the game result is untouched.
- **What you see**: every step has a sliding move animation and start/end highlights, with a caption such as “AI expects: move 2, Black h9→g7”.
- **Restore anytime**: finishing the demo, clicking the button again, clicking the board, pressing Esc, starting a new game, undoing, opening setup or hitting Analyze all restore the exact pre-preview state — board, FEN, side to move, move list, commentary, evaluation panel (score / depth / nodes / elapsed) and button states.
- **Locked while running**: you cannot move or switch candidates during the preview; if the engine fails or the main line is shorter than the selected depth, the app explains why and leaves the position unchanged.
- **Relationship to the opening book**: preview always asks the engine, so an engine line can appear even during the opening; it is only a demonstration, never changes the book’s choice and never plays the move for you.

## Quick Start (Windows)

**Prerequisite**: install [Python 3.8+](https://www.python.org/downloads/) (make sure to check **Add python.exe to PATH**). No third-party packages needed.

**Option 1 (recommended)**: download the zip from [Releases](../../releases), extract anywhere, double-click `开始下棋.bat`.

**Option 2 (clone the source)**:

```bat
git clone https://github.com/rallait/xiangqi-pikafish-web.git
cd xiangqi-pikafish-web
开始下棋.bat
```

Your browser should open <http://127.0.0.1:8731> automatically (open it manually if not). Close the console window to quit.

## Opening Book Format (reusable)

`gui-web/book_tree.json` is converted from Eleeye's `BOOK.DAT` (see `build_book.py`) and can be reused by any Xiangqi program:

```json
{
  "format": 2,
  "max_ply": 24,
  "positions": {
    "052656d5": {"c3c4": 546, "b2e2": 1473, "c0e2": 311, ...},
    "7d1c9a04": {"h9g7": 50, "b7c7": 149, "g6g5": 57, ...}
  }
}
```

- **format**: book format version, always `2` (position-keyed). The old v1 (move-sequence-keyed) file is rejected at startup: the reason is printed in the console and returned as `book_error` by `/health`, telling you to re-run `build_book.py`
- **Key**: the position key — Zobrist `lock1` of ElephantEye / `BOOK.DAT` (8 lowercase hex digits). Different move orders that reach the same position (transpositions) share one entry
- **Value**: `{next_move: weight}` in UCI coordinates (e.g. `h2e2` = cannon to the centre file); weights come from Eleeye's professional game statistics
- **Lookup**: replay the moves from the initial position, hash the board, look it up; on a miss, look up the left-right mirrored position and mirror the moves back. The server also filters illegal moves before returning them
- **Size**: 12,081 entries / 10,841 positions, covering the first 12 rounds (`max_ply = 24`); regenerate with `python gui-web/build_book.py`

Coordinate system: `a0` is the bottom-left corner from Red's perspective; files `a`–`i`, ranks `0`–`9` — same convention as Pikafish.

## Repository Layout

```
engine/          Pikafish binaries (Windows/Linux/macOS/Android) + NNUE weights + licenses
gui-web/         Web UI and server
  index.html     Single-file frontend (SVG board, rule engine, animations, themes)
  server.py      HTTP server + UCI engine bridge (book, MultiPV candidates, perpetual-check avoidance)
  book_tree.json Opening book (10,841 positions, generated from BOOK.DAT)
  build_book.py  BOOK.DAT → book_tree.json converter
docs/            Screenshots
tests/           Automated regression tests
  test_rules.js  Rule tests (FEN round-trip, legal moves, facing kings, notation)
  test_server.py Server tests (book, difficulty scaling, score parsing + API)
开始下棋.bat      One-click launcher
usage.md         Usage guide (Chinese)
```

## Tests

No third-party dependencies:

```bash
node tests/test_rules.js                      # pure rule regression
python -m unittest discover -s tests -v       # server; API cases skip when the server is down
```

Rule tests extract the pure functions from `gui-web/index.html` and run them in Node without a DOM. Server tests cover book lookups, difficulty scaling, score parsing, illegal-move/FEN rejection (400, engine process must survive), and the `/health`, `/progress`, `/stop` and `/ai` (with `fen`) endpoints.

## Licenses

- Pikafish engine & NNUE weights: GPL-3.0 (see `engine/Copying.txt`, `engine/NNUE-License.md`)
- Opening book source data (BOOK.DAT from Eleeye): GPL
- Original code in this repo (gui-web, scripts, docs): MIT
