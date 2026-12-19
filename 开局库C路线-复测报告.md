# 开局库 C 路线（局面键 + 质量兜底 + 首着多样性）独立复测报告

- 复核人：苏芮（测试）
- 基线：`origin/main` = `1351f7c`
- 交接：`/trae/shared/agv2_7d75bbae8f60c383d96000945edbc9a1a187b5c6/opening-c-handoff/`
- 复核方式：在 `1351f7c` 的独立干净工作树上应用补丁，不采信林澈自测结论；结构与选着用独立脚本、真实 Pikafish、真实浏览器复核
- 结论：**FAIL**（核心改造本身达标；2 项明确验收点未达成，另 1 项 P3）

---

## 0. 结论摘要

| 验收项 | 结果 |
|---|---|
| 补丁可应用、12 个声明文件哈希/大小一致、无越界改动 | 通过 |
| 重跑生成确定性、10,841 局面 / 6,750 边 / 0 非法 / 0 重复键 | 通过 |
| 转置命中、镜像命中/回退 | 通过 |
| 兜底阈值、>50cp 才替换、LRU、引擎不可用保留书着、不误伤 | 通过 |
| 2 万次首着六体系齐全、无冷门孤例、首着无 >50cp 劣着 | 通过 |
| 马不再吃己方子、白脸将回归 | 通过 |
| 直接提交非法着时引擎不退出 | **不通过（P2-1）** |
| 旧 `book_tree.json` 不兼容时清晰报错 | **不通过（P2-2）** |
| 两套回归 + LiveAPI | 通过（46/46） |
| 中英文页、紫禁鎏金、解说、预演、候选面板、PWA、控制台 | 通过；候选 ✅ 镜像标记有 P3 |
| 性能/内存/依赖/engine/bat/git status | 通过（有可接受的回退） |

**是否建议推送：暂不建议。** P2-2 属于本次新增的数据格式升级风险，建议补“版本校验 + 明确报错”后再推；P2-1 是既有问题，但验收项已明确要求，建议一并加服务端着法合法性拦截。P3 可与下次 UI 改动一起修。

---

## 1. 交接校验

在 `/tmp/oc-old`（`1351f7c` 干净树）执行：

```bash
git apply --check -v opening-c-code.patch   # 退出码 0
git apply            opening-c-code.patch
cp opening-c-handoff/book_tree.json gui-web/
```

补丁只涉及 11 个文件（`CONTRIBUTING.md`、`README.md`、`README_EN.md`、`usage.md`、`gui-web/build_book.py`、`server.py`、`index.html`、`index-en.html`、新增 `xiangqi_rules.py`、`tests/test_server.py`、新增 `tests/test_book.py`），加上交接的 `book_tree.json` 共 12 个声明文件；**没有 `engine/`、`开始下棋.bat`、PWA 资源等其他改动**。

应用后逐文件 SHA-256 与 HANDOFF 完全一致：

| 文件 | 实测 SHA-256 | 结果 |
|---|---|---|
| `gui-web/xiangqi_rules.py` | `d337f2a9…3ac9` | 一致 |
| `gui-web/build_book.py` | `e9c8a979…8827` | 一致 |
| `gui-web/book_tree.json` | `51c006bc…d067`（250,196 B） | 一致 |
| `gui-web/server.py` | `6f786d1c…937d` | 一致 |
| `gui-web/index.html` | `75ef5d54…e07f` | 一致 |
| `gui-web/index-en.html` | `08499db7…d11d` | 一致 |
| `tests/test_server.py` | `d5555c90…f428` | 一致 |
| `tests/test_book.py` | `7ebfb9a6…89c5` | 一致 |
| `README.md` / `README_EN.md` / `usage.md` / `CONTRIBUTING.md` | `d65bbcd7…` / `f4919a6e…` / `1c86f361…` / `33ca4451…` | 一致 |

`engine/` 全量 SHA-256 与 `1351f7c` 逐文件一致；跑服务后二进制权限被 `chmod 755`，复核结束已恢复 `644`，`git status` 不再出现 engine。最终 status 只有上表 10 个修改 + 2 个新增。

证据：[patch_check.log](docs/qa-opening-c/patch_check.log)、[handoff_hash.log](docs/qa-opening-c/handoff_hash.log)、[applied_hash.log](docs/qa-opening-c/applied_hash.log)、[git_status.log](docs/qa-opening-c/git_status.log)

---

## 2. 结构与生成

```bash
python3 gui-web/build_book.py   # 连续跑两次
```

两次输出 SHA-256 均为 `51c006bc9c32058f15a2e958c1d428786bab99e9886b0f36a668b46dd621d067`，与交接文件逐字节一致；单次构建约 6.7 s。

| 指标 | 实测 | 要求 |
|---|---|---|
| BOOK.DAT 记录 | 12,081 | — |
| 局面数 | **10,841** | 10,841 |
| 候选边（全库候选着法） | 12,081 | — |
| 24 手内可达局面 | 6,489 | — |
| 有库记录的可达局面 | 4,755 | — |
| 可达边 | **6,750** | 6,750 |
| 最大手数 | 24 | 24 |
| 非法书着 | **0** | 0 |
| 重复局面键 | **0** | 0 |
| 解码失败 | 0 | — |
| 文件体积 | 250,196 B | — |

- 用 `object_pairs_hook` 检查 JSON 层面无重复局面键；`BOOK.DAT` 的 12,081 条记录 `(lock1, move)` 全部唯一。
- 抽样 400 个“有库记录”的可达局面，`book_probe()` 返回的每个着法都在当前局面合法。
- **转置**：手写 2 组 + 自动发现 5 组不同着法顺序到达同一局面，`book_probe()` 返回完全相同节点。例如：
  - `c3c4 h9g7 b0c2` ↔ `b0c2 h9g7 c3c4`
  - `h2e2 h9g7 c3c4` ↔ `c3c4 h9g7 h2e2`
- **镜像**：6 组左右镜像局面直接命中，候选逐着互为镜像、权重一致；另找到“直接键不存在、仅镜像键存在”的局面 `h0i2 c6c5 c0e2 b9c7`，回退后候选由 `i0i1:6` 镜像为 `a0a1:6`，正确。

证据：[build1.log](docs/qa-opening-c/build1.log)、[build2.log](docs/qa-opening-c/build2.log)、[verify_core.log](docs/qa-opening-c/verify_core.log)

### 2.1 旧库不兼容行为（P2-2）

用**新代码 + 旧 v1 `book_tree.json`（51,101 条序列键）** 启动服务：

- `/health` 返回 `"book": 0`；
- 启动日志、请求日志均**没有任何警告或错误**；
- `/ai` 静默改走引擎（600 ms 级思考），用户只会感觉“开局库没了、首着变慢变单一”。

HANDOFF §11.2 已把“旧库当空库、不报错”写成已知限制，但本次验收项要求“旧 `book_tree.json` 不兼容时是否有清晰报错”。实测**没有清晰报错**，判不通过。

证据：[server_compat.log](docs/qa-opening-c/server_compat.log)

---

## 3. 质量兜底

用独立脚本直接调用 `server` 的纯函数，并用真实引擎/真实 HTTP 复核；没有复用林澈的断言。

### 3.1 触发阈值

| 场景 | 期望 | 实测 |
|---|---|---|
| 书着组权重 1% | 复核 | True |
| 书着组权重 4.9% | 复核 | True |
| 书着组权重 5.0% | 不复核（严格 `<5%`） | False |
| 书着组权重 6% | 不复核 | False |
| 最热权重 8、选次热 | 复核 | True |
| 最热权重 8、选最热 | 不复核 | False |
| 最热权重 9、选次热 | 不复核 | False |
| 单候选 | 不复核 | False |
| 根节点中炮/仙人/飞相/起马 | 不复核 | False |
| 根节点过宫炮/士角炮 | 复核 | True |

### 3.2 裁决与替换

| 场景 | 实测 |
|---|---|
| 书着落后引擎首选 50cp | 保留 |
| 落后 51cp | 替换为引擎首选 |
| 书着即引擎首选 | 保留 |
| 掉出前 3，定向补搜落后 40cp | 保留（`verified`） |
| 掉出前 3，定向补搜落后 51cp | 替换 |
| 掉出前 3，拿不到定向评分 | 替换 |
| 空候选 | 保留书着 |
| 绝杀分 | 不误判 |

### 3.3 缓存与引擎不可用

- 同一 `moves+level` 第二次复核命中 LRU，假引擎只被调用 1 次；
- 写入 300 个不同键后缓存长度稳定为 256，最旧键被淘汰；
- 命中旧键后该键移到队尾，后续淘汰不误删；
- 真实服务上把引擎二进制改名并杀掉引擎进程后，连续 5 次抽到过宫炮/士角炮（本应复核）仍返回 `200`、`book:true`、`book_guard:"ok"`，日志只有 `[book] 质量复核跳过：找不到引擎`；恢复二进制后服务自动恢复。
- 难度 1/2/4/5 各 120 次首着：`fallback` 均为 0。

证据：[verify_core.log](docs/qa-opening-c/verify_core.log)、[engine_down.log](docs/qa-opening-c/engine_down.log)、[guard_levels.log](docs/qa-opening-c/guard_levels.log)

### 3.4 不误伤正常书着

- 真实服务 200 次首着：`ok` 176、`verified` 24、`fallback` **0**；
- 150 条随机书内路径（深度 1–23 手）：有库记录的 40 次中 `ok` 37、`verified` 3、`fallback` **0**；
- 12 个根节点首着用 Pikafish（level 4，每手 2 s，`searchmoves` 定向）逐个评分：最好 22cp，最差 3cp，**最大分差 19cp**，无任何 >50cp 的劣着。

证据：[api_latency.log](docs/qa-opening-c/api_latency.log)、[api_deep.log](docs/qa-opening-c/api_deep.log)、[root_quality.log](docs/qa-opening-c/root_quality.log)

---

## 4. 首着多样性（20,000 次）

用 `random.Random(20261219)` 直接调用 `book_pick(root, rng)` 20,000 次：

| 体系 | 次数 | 占比 | HANDOFF 记录 |
|---|---|---|---|
| 中炮 | 7,525 | 37.62% | 37.7% |
| 仙人指路 | 4,646 | 23.23% | 23.4% |
| 飞相 | 3,462 | 17.31% | 17.6% |
| 起马 | 1,856 | 9.28% | 9.0% |
| 过宫炮 | 1,322 | 6.61% | 6.5% |
| 士角炮 | 1,189 | 5.95% | 5.8% |
| 边马 / 冷门 | 0 | 0% | 0% |

- 12 个具体首着（六体系左右各一）全部出现，镜像两手比例接近（中炮 3,806 : 3,719）；
- 权重不足最热组 2% 的 `h2c2/b2g2`（边炮）、`b0a2/h0i2`（边马）一次未出现；
- 与旧版对比（旧服务 100 次）：中炮 84%、仙人 16%、其余 0，验证了“旧版只有两种首着”的判断。

证据：[verify_core.log](docs/qa-opening-c/verify_core.log)、[perf_old_api.log](docs/qa-opening-c/perf_old_api.log)

---

## 5. 规则 bug

| 用例 | 结果 |
|---|---|
| 自定义局面：红马 a2、红兵 c3，马伪合法着法不含 `a2c3` | 通过 |
| 历史现场 `a2c3`（马吃己方兵）在完整规则下非法 | 通过（旧版会放行，Pikafish 报 `Illegal move: a2c3` 后退出） |
| 前端 `pseudoMoves` 的 N 分支已校验落点 | 通过（`!b[dest] || sideOf(dest)!==side`） |
| 白脸将 `4k4/9/9/9/9/9/9/9/9/4K4 w`：帅只能 `e0d0/e0f0` | 通过 |
| 白脸将双方均判 `king_attacked` | 通过 |
| 标准开局红/黑各 44 着 | 通过 |
| 构建期 24 手内 0 非法书着 | 通过 |

### 5.1 直接提交非法着（P2-1）

```http
POST /ai  {"moves":["a0a9"],"level":3}
```

- 期望：服务端用规则拒绝非法序列（400），引擎进程不退出；
- 实际：`500 {"error":"engine pipe broken"}`，耗时 1.69 s；服务日志出现
  `[engine] 进程已退出，正在重启…`，Pikafish 被非法 `position startpos moves a0a9` 直接终止；
- 约 3 s 后看门狗重启完成，`/health` 恢复，下一次 `/ai` 正常返回书着（2.3 ms）。

该行为在旧版同样存在（`uci_list` 只校验格式、`replay` 只校验起手格有子），不是 C 路线引入；但本次验收项明确要求“直接提交非法着时不会让引擎退出”，判不通过。建议在 `/ai`、`/ai_theme`、`/ai_exclude` 调用引擎前，用 `xiangqi_rules.replay + legal_uci` 逐步校验，非法返回 400。

证据：[illegal_move.log](docs/qa-opening-c/illegal_move.log)

---

## 6. 回归与浏览器

### 6.1 自动回归

```bash
node tests/test_rules.js            # 17 项全部通过
python -m unittest discover -s tests # 46 项全部通过（含 5 项 LiveAPI，服务在 8731）
```

证据：[unittest_full.log](docs/qa-opening-c/unittest_full.log)

### 6.2 浏览器（Chrome headless，1280×1080）

| 检查 | 结果 |
|---|---|
| 中文页 `?theme=imperial`：body 主题、9 套选择器、名称“紫禁鎏金”、`theme-color=#0B0807`、`localStorage.xq_theme=imperial` | 通过 |
| 9 套主题逐一点击（cyber/wood/jade/ink/porcelain/nocturne/gold/sakura/imperial），主题与 theme-color 同步 | 9/9 通过 |
| 刷新后保持 imperial | 通过 |
| 走子后 AI 应手、解说 ≥2 条 | 通过 |
| 候选面板文案“开局库候选（职业实战出现频率 · 左右镜像已合并 · 点击候选可改走该手）” | 通过 |
| 点击第二条候选可改走 AI 着法 | 通过 |
| AI 预演：3 步开始/取消、旁白与按钮复原、着法记录不变 | 通过 |
| AI 预演：5 步跑完自动还原、着法记录不变 | 通过 |
| PWA：Service Worker `xq-v7` 已激活并控制页面；缓存下刷新后主题保持；重新走子仍出现新候选文案 | 通过 |
| 英文页 `Forbidden Gilt`、9 套主题、除棋子/楚河汉界/御外无中文残留 | 通过 |
| 全程控制台错误 | 0 |

截图：[中文紫禁鎏金](docs/qa-opening-c/shots/cn-imperial.png)、[候选面板](docs/qa-opening-c/shots/cn-candidates.png)、[AI 预演](docs/qa-opening-c/shots/cn-preview.png)、[英文页](docs/qa-opening-c/shots/en-imperial.png)

### 6.3 候选面板 ✅ 镜像标记（P3-1）

- 现象：执黑开局连开 6 局，其中 2 局候选列表**没有任何 ✅**；主对局中 AI 走 `马2进3`，候选列表却只显示 `马8进7`。
- 原因：`book_top()` 每组只返回权重最大的“代表手”（如 `炮八平五`），`book_pick()` 组内随机可能选中它的镜像（`炮二平五`）；前端用 `c.uci === played` 精确比较，镜像命中时标不上 ✅。
- 影响：棋理上两手等价、候选文案也写明“镜像已合并”，不影响走子正确性；但“AI 刚走了开局库，候选面板却一个都没勾”会让用户困惑，`book_top` 注释“AI 实际走的那手一定在列表里”也不成立。
- 建议：前端按 `min(uci, mirror(uci))` 比较并标记整组，或 `book_top` 额外带上实际 `played`；不要只改注释。

证据：[browser.log](docs/qa-opening-c/browser.log)

---

## 7. 性能与边界

| 指标 | 旧（v1 序列键） | 新（v2 局面键） | 说明 |
|---|---|---|---|
| `book_tree.json` | 5,036,782 B | 250,196 B | −95.0% |
| `json.load` 中位（20 次） | 31.35 ms | **3.56 ms** | −88.6% |
| 服务进程 RSS | 32.3–35.1 MB | **18.9–20.4 MB** | −约 40% |
| 单次 `book_probe` CPU | 0.0002 ms（纯 dict） | 1.34 ms（重放+Zobrist+合法过滤） | 绝对增量可忽略 |
| `/ai` 首着 P50 | 0.4 ms | **2.1 ms** | 200 次实测 |
| `/ai` 首着 P95 | 0.9 ms | **3.0 ms** | 200 次实测 |
| `/ai` 首着最慢 | 18.1 ms | **556.7 ms** | 首次触发过宫/士角复核；缓存后 2–3 ms |
| 每请求 CPU（1000 次书内首着） | 0.24 ms | 1.77 ms | 仍远低于网络/渲染开销 |

- 难度 1/2/4/5 各 120 次：P50 均约 2.0–2.1 ms；每个难度进程内首次复核约 554 ms，之后回落。
- `server.py` 只 import 标准库 + 本地 `xiangqi_rules`；`build_book.py`/`xiangqi_rules.py` 只用 `json/os/struct/sys`；无 `package.json`/`requirements.txt`/`pyproject.toml`。
- `engine/` 与基线逐文件 SHA-256 相同；跑服务造成的 `755` 已恢复 `644`。
- `开始下棋.bat`、`gui-web/启动服务.bat` 与基线一致，脚本仍是 `python server.py` / `python -u server.py`；Linux 下等价启动成功。Windows 双击本身无法在当前 Linux 环境执行，未做真机验证。
- 交接目录保持原样，未删除；复核结束后待推送再清。

---

## 8. 缺陷清单（按严重程度）

### P2-1 直接提交非法着法会让 Pikafish 退出（验收项未达成）

- 复现：启动服务后 `POST /ai {"moves":["a0a9"],"level":3}`。
- 期望：400 拒绝，引擎进程存活。
- 实际：500 `engine pipe broken`；日志 `[engine] 进程已退出，正在重启…`；约 3 s 后自动恢复。
- 影响：单次请求失败 + 引擎重启窗口；前端正常对弈不会发送非法着法，但手工调 API/第三方脚本可触发。既有问题，非本次引入。
- 证据：[illegal_move.log](docs/qa-opening-c/illegal_move.log)
- 建议：引擎调用前用 `xiangqi_rules.replay` + 逐步 `legal_uci` 校验，非法序列直接 400；`uci_list` 只做格式校验不够。

### P2-2 旧版 `book_tree.json` 被静默当成空库

- 复现：新代码 `gui-web/` 保留旧 v1 `book_tree.json`（51,101 条序列键），启动后 `GET /health`。
- 期望：启动时明确报错/警告“库版本不兼容，请重新运行 build_book.py”（或拒绝启动）。
- 实际：`book: 0`，无任何日志；`/ai` 静默改走引擎，首着变慢且失去多样性。
- 影响：升级包漏替换 `book_tree.json` 时用户无感知；HANDOFF §11.2 已记录该限制，但验收项要求清晰报错。
- 证据：[server_compat.log](docs/qa-opening-c/server_compat.log)
- 建议：加载后校验 `version == 2` 且 `positions` 非空；不满足时打印醒目错误（至少 `[book] 警告：book_tree.json 版本不兼容…`），并让 `/health` 暴露 `book_ok:false`。

### P3-1 候选面板在 AI 选中镜像手时不显示 ✅

- 复现：执黑开局，重复“开始新对局”直到 AI 首着为 `炮二平五`（约 1/2 概率）；或主对局中 AI 走 `马2进3`。
- 期望：候选面板标出 AI 实际着法（或按镜像组合并后标出整组）。
- 实际：列表只显示代表手 `炮八平五`/`马8进7`，没有任何 ✅。
- 影响：不影响棋局正确性，但用户无法从面板确认 AI 走了开局库；与 `book_top` 注释不符。
- 证据：[browser.log](docs/qa-opening-c/browser.log)
- 建议：前端用镜像规范键比较，或 `book_top` 把实际 `played` 一并返回。

### P3-2（观察项）引擎异常退出时日志有 BrokenPipe 回溯

- 引擎死亡/被 kill 时，`do_POST` 与 `_watchdog` 会打印 `BrokenPipeError` 的 `Exception ignored` 回溯，随后才打印“进程已退出，正在重启”。
- 不影响功能，但会干扰用户排障；可在写响应/看门狗访问 `self.proc` 时捕获 `BrokenPipeError`。
- 证据：[illegal_move.log](docs/qa-opening-c/illegal_move.log)

### 非本次改动（仅记录）

- 英文页对局记录仍显示中文记谱（`炮二平五 … 马8进7`）；候选文案已英文化，棋盘/摆谱用汉字棋子属象棋符号。若要求英文页完全无中文，需要单独做记谱本地化。
- `SingleInstanceHTTPServer` 的 `allow_reuse_address=False` 在 Linux 快速重启时可能因 TIME_WAIT 误报“服务已经在运行”；该逻辑基线已存在，不是本次改动。

---

## 9. 复核环境与清理

- 复核工作树：`/tmp/oc-new`（`1351f7c` + 补丁 + 交接 `book_tree.json`），`/tmp/oc-old`（原始 `1351f7c` 对照），均为独立本地分支，未提交、未推送。
- 服务：`python3 server.py`（8731）、旧版对照 8733、旧库兼容实验 8734；复核后 8731 仍在运行用于预览。
- 交接目录 `/trae/shared/.../opening-c-handoff/` **未删除**，等待推送后再清。
- 证据目录：[docs/qa-opening-c](docs/qa-opening-c)
