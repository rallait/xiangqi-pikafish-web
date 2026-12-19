# 开局库 C 路线 v3 复测报告

- 复测对象：林澈 v3 交接（`opening-c-code.patch` + `book_tree.json` + `SHA256SUMS` + `HANDOFF.md`）
- 基线：`origin/main` `1351f7c`（干净树，`git worktree add --detach` 新建临时树复测）
- 交接目录：`/trae/shared/agv2_7d75bbae8f60c383d96000945edbc9a1a187b5c6/opening-c-handoff-v3/`（按要求保留）
- 方式：只读复测，不改功能代码；未提交、未推送
- 结论：**PASS**（3 个 P3 级观察项，均不阻塞；其中 bat 编码问题为基线已存在，与本次补丁无关）

---

## 1. 交接校验：13 个文件全量哈希一致

`git apply --check` → `git apply` → `cp book_tree.json gui-web/` 全部成功，`sha256sum -c SHA256SUMS` **13/13 OK**：

| 文件 | 结果 |
|---|---|
| `gui-web/server.py` | OK `543f9fe9…` |
| `gui-web/build_book.py` | OK `36f0eba7…` |
| `gui-web/xiangqi_rules.py`（新增） | OK `d337f2a9…` |
| `gui-web/book_tree.json`（生成物） | OK `527d1003…`，250,195 B |
| `gui-web/index.html` | OK `1628b178…` |
| `gui-web/index-en.html` | OK `f70ee500…` |
| `tests/test_server.py` | OK `ef20beb6…` |
| `tests/test_book.py`（新增） | OK `c9b7c7c1…` |
| `tests/test_rules.js` | OK `d568d5d4…` |
| `README.md` / `README_EN.md` / `usage.md` / `CONTRIBUTING.md` | OK `2408bff2…` / `42c3fece…` / `b8932953…` / `33ca4451…` |

- 补丁本身只含 12 个文本文件（`diff --git` 逐条核对），**不含 `engine/`**，不含 `book_tree.json`（按交接说明单独 `cp`）。
- 应用后 `git status --porcelain` 恰好 13 项：11 个 `M` + 2 个 `??`（`gui-web/xiangqi_rules.py`、`tests/test_book.py`），**没有 engine 改动、没有任何未声明文件**。
- 本机不存在 `6f01170` / `a8570ea`（`git cat-file` 报 `Not a valid object name`），补丁在 `1351f7c` 直接可用 → 与交接声明一致。

证据：[handoff_verify.log](docs/qa-opening-c-v3/handoff_verify.log)

---

## 2. P2-1：非法 FEN 结构（上一轮阻塞项）— 已修复

### 2.1 覆盖范围

16 种非法 FEN（含要求的 12 种）× 4 个接口（`/ai`、`/analyze`、`/ai_theme`、`/ai_exclude`）= **64 次请求，全部 `400` + `code=invalid_fen`，0 例外**：

| # | 用例 | 结果 |
|---|---|---|
| 1 | 走子方 `x` | 4/4 → 400 |
| 2 | 走子方缺失（只有棋盘） | 4/4 → 400 |
| 3 | 走子方大写 `W` | 4/4 → 400 |
| 4 | 半回合 `-1` | 4/4 → 400 |
| 5 | 回合数 `0` | 4/4 → 400 |
| 6 | 只有 5 段（缺回合数） | 4/4 → 400 |
| 7 | 共 7 段（多一段） | 4/4 → 400 |
| 8 | 棋盘只有 3 行 | 4/4 → 400 |
| 9 | 易位段 `KQ` | 4/4 → 400 |
| 10 | 过路兵段 `e3` | 4/4 → 400 |
| 11 | 缺红帅（子力数量） | 4/4 → 400 |
| 12 | 将帅照面（先手已能吃将） | 4/4 → 400 |
| 13~16（附加） | 半回合 `x`、回合数 `one`、行宽 10 列、非法字符 `X` | 各 4/4 → 400 |

错误文案清晰、带段号与实际值（样本）：

```
走子方 x  -> 400 {"code":"invalid_fen","error":"fen 第 2 段（走子方）只能是 w 或 b，实际 'x'"}
5 段     -> 400 {"code":"invalid_fen","error":"fen 必须是 6 段（棋盘 走子方 易位 过路兵 半回合 回合数），实际 5 段"}
回合数 0 -> 400 {"code":"invalid_fen","error":"fen 第 6 段（回合数）必须是正整数，实际 '0'"}
易位 KQ  -> 400 {"code":"invalid_fen","error":"fen 第 3 段（易位）只能是 -，实际 'KQ'"}
非字符串 -> 400 {"code":"invalid_fen","error":"fen 必须是字符串（FEN 局面）"}
```

### 2.2 引擎未受影响

- `engine_pid`：`18449` → `18449`（全程一致）。
- 服务日志 `[engine] 进程已退出，正在重启` 次数：**0**（全程，含浏览器回归）。
- 日志 `500` 次数：**0**；`Traceback`：**0**（对照 v2 的 `500 engine pipe broken` 已消失）。
- 64 次非法请求后再发合法 `/ai`：`200`、`best` 为 4 位 UCI，正常出招。

### 2.3 合法 FEN 对照（不误杀内部格式）

3 组合法 FEN × 4 接口 = 12 次，**全部 200 且 `best` 为 4 位 UCI**：

| 合法 FEN | `/ai` | `/analyze` | `/ai_theme` | `/ai_exclude` |
|---|---|---|---|---|
| `3k5/9/9/9/2R6/9/9/9/9/5K3 w - - 0 1` | 200 | 200 | 200 | 200 |
| 标准开局 `… b - - 0 1`（黑先） | 200 | 200 | 200 | 200 |
| 内部格式 + 多余空白 `… w  -   -  0   1` | 200 | 200 | 200 | 200 |

即内部生成器输出的 `"<board> w|b - - 0 1"`（含空白规范化）原样通过，不会被新校验误杀。

证据：[fen_structure_v3.log](docs/qa-opening-c-v3/fen_structure_v3.log)

---

## 3. `/ai_theme`：409 `theme_unavailable` 与前端回落

### 3.1 真实“套路均不利”局面

```
FEN 2r1k4/9/9/9/9/9/9/9/9/3K5 w - - 0 1（红方只剩帅，必败，引擎评分 mate -1）
allow=[d0e0,d0d1,d0c0]
→ 409 {"ok":false,"code":"theme_unavailable","error":"套路内没有可用着法（均明显亏损或搜索未返回）"}
force=true 同一请求 → 200 {"best":"d0d1","score":"mate -1",…}
```

不再出现 v2 的 `200 {"ok":true,"best":""}` 空着；`force` 强制路径仍可用。
补充：`allow=["a0a1"]`（开局里明显劣着，进不了引擎前 6 候选）同样 409；正常套路 `allow=[h2e2,b2e2]` → `200 best=h2e2`，未误伤。

### 3.2 中英文页面回落 `/ai`

真实服务 409 已由上面的 API 用例确认；页面侧用请求拦截注入真实 409 响应体，验证前端分支：

- 中文页：状态栏出现 `「飞相局」当前着法均不利，AI 自由发挥…`，随后确实发出 `/ai` 并完成 AI 落子（共 4 手），无 JS 错误。
- 英文页：状态栏出现 `「Elephant Opening」No good opening moves here — AI plays freely…`，同样回落 `/ai` 并落子，无 JS 错误。

证据：[theme_real_409.log](docs/qa-opening-c-v3/theme_real_409.log)、[browser.log](docs/qa-opening-c-v3/browser.log)

---

## 4. 回归测试

| 套件 | 期望 | 实际 | 结果 |
|---|---|---|---|
| `node tests/test_rules.js` | 27 项 | **27 PASS**，`规则测试全部通过` | PASS |
| `python -m unittest discover -s tests`（服务已启动） | 70 项含 LiveAPI | **Ran 70 tests … OK**，LiveAPI 5 项 + LiveRequestValidation 5 项均实际执行 | PASS |

浏览器回归（Chrome headless，1280×1080，33 项断言 **0 失败**）：

- 中文页 `?theme=imperial`：9 套主题选择器、名称「紫禁鎏金」、`theme-color=#0B0807`、localStorage 写入、9 套逐一切换、刷新保持。
- 对局：`炮二平五` → AI `马8进7`；候选面板文案「开局库候选（职业实战出现频率 · 左右镜像已合并 · 点击候选可改走该手）」；候选 1~6 条；候选面板恰有 1 条 `✅` 标记 AI 实际着法；解说 ≥2 条；点击第 2 条候选成功改走。
- AI 预演：3 步开始/取消（着法记录不变）；5 步跑完自动还原（按钮复原、着法记录不变）。
- PWA：ServiceWorker `xq-v7` 已激活并控制页面，缓存下重载主题保持，缓存下走子仍出现新库文案/候选 → 新书生效。
- 英文页：`Theme · Forbidden Gilt`、9 套主题、无中文残留（棋子/楚河汉界/「御」除外）。
- 首着候选镜像标记抽样 6 局：每局恰 1 条 `✅`，含 `✅ 兵七进一（实走 兵三进一）` 这类镜像代表手标注。
- 控制台：中文页、英文页累计错误均为 0。

截图：[shots/](docs/qa-opening-c-v3/shots)（`cn-imperial.png`、`cn-candidates.png`、`cn-preview3.png`、`cn-theme409-fallback.png`、`en-imperial.png`）

---

## 5. 性能与边界

| 指标 | 实测 |
|---|---|
| `book_tree.json` 加载（`json.load`，7 次） | P50 **4.0 ms** / P95 6.0 ms / max 6.1 ms（10,841 局面，`format:2`） |
| 非法 FEN 校验（`/ai` 400，30 次） | P50 **0.55 ms** / P95 0.93 ms / max 11.6 ms（不触发引擎） |
| 首着（库，level 3，12 次） | P50 **2.3 ms** / P95 3.1 ms |
| 首着（库，level 5，12 次） | P50 2.2 ms / P95 **251.6 ms** / max 555.1 ms（少数局触发库着引擎复核，设计如此） |
| 首着（禁用库，level 3，8 次） | P50 703.8 ms / P95 704.5 ms（纯引擎 200 ms 搜索 + MultiPV 切换开销） |
| 第 2 手（库，level 3，10 次） | P50 2.1 ms / P95 2.6 ms |

边界：

- `git diff 1351f7c` 仅 11 个已跟踪文件 + 2 个新增文件（= SHA256SUMS 的 13 项），`engine/` 改动 **0 行**，`开始下棋.bat` 改动 **0 行**。
- `server.py` 导入全部为 Python 标准库 + 同目录 `xiangqi_rules`；仓库无 `requirements.txt` / `package.json` / `node_modules`；前端无 CDN/外链脚本。
- 双击 bat：`cd /d %~dp0gui-web` → `python server.py`，逻辑可用（见观察项 3 的编码提醒）。

证据：[perf_v3.log](docs/qa-opening-c-v3/perf_v3.log)、[server_8731.log](docs/qa-opening-c-v3/server_8731.log)

---

## 6. 缺陷与观察项

### P3-1（观察，非阻塞）409 会在 DevTools 留下一条网络层资源日志

- 复现：任意触发 `/ai_theme` 409 的请求（如上面的必败局面）。
- 期望：业务流程无报错、控制台无 JS 异常。
- 实际：功能与文案都正常，但 Chrome 控制台会记录 `Failed to load resource: the server responded with a status of 409 (Conflict)`。
- 说明：这是浏览器对非 2xx 响应的固有网络日志，不是 JS 异常（`pageerror` 为 0）；若验收口径要求“控制台绝对零红字”，需要把 409 改成 200 + `code`（会牺牲语义）。建议维持现状，仅在验收说明中注明。

### P3-2（观察，基线已存在，与本次补丁无关）bat 文件 GBK 编码 + `chcp 65001`

- 复现：查看 `开始下棋.bat`（`git diff 1351f7c -- 开始下棋.bat` 为 0 行，`1351f7c` 原文件即如此）。
- 期望：Windows 控制台中文提示正常显示。
- 实际：文件为 GBK 字节，但脚本先执行 `chcp 65001`，`title`/`echo` 的中文在部分 Windows 环境可能显示为乱码；不影响 `python server.py` 启动。
- 建议：后续单独修（改存 UTF-8 或去掉 `chcp 65001`），不属于本轮 C 路线范围。

### P3-3（观察，文案一致性）英文页 409 提示使用中文直角引号

- `「Elephant Opening」No good opening moves here — AI plays freely…` 其余英文界面用 `"…"`，引号风格不统一；不影响功能与「无中文残留」判定（不含汉字）。

---

## 7. 提交准备状态

- 当前改动**未提交、未推送**；临时复测树位于 `1351f7c` + 未提交改动。
- 提交清单（13 项，与 SHA256SUMS 完全一致）：

```
M  CONTRIBUTING.md
M  README.md
M  README_EN.md
M  gui-web/book_tree.json
M  gui-web/build_book.py
M  gui-web/index-en.html
M  gui-web/index.html
M  gui-web/server.py
M  tests/test_rules.js
M  tests/test_server.py
M  usage.md
?? gui-web/xiangqi_rules.py
?? tests/test_book.py
```

- 建议提交时确认 `engine/` 无 mode 变化（跑过服务后执行 `chmod 644 engine/Pikafish-Linux-x86-64-universal`）。
- 结论：**可以进入提交/推送环节**，P3 项不阻塞。

---

## 8. 复现命令

```bash
git worktree add --detach /tmp/oc-v3 1351f7c
cd /tmp/oc-v3
git apply --check /trae/shared/.../opening-c-handoff-v3/opening-c-code.patch
git apply /trae/shared/.../opening-c-handoff-v3/opening-c-code.patch
cp /trae/shared/.../opening-c-handoff-v3/book_tree.json gui-web/book_tree.json
sha256sum -c SHA256SUMS
node tests/test_rules.js
cd gui-web && BROWSER=true python3 server.py     # 另开终端
cd /tmp/oc-v3 && python3 -m unittest discover -s tests
python3 /tmp/qa-tools/fen_v3.py                   # 16×4 非法 FEN + 合法对照 + 409
node /tmp/qa-tools/browser_v3.js                  # 中英文/主题/解说/预演/PWA/409 回落
```
