# 开局库 C 路线 v2（P2-1 / P2-2 / P3-1 补丁）独立复测报告

- 复核人：苏芮（测试）
- 交接：`/trae/shared/agv2_7d75bbae8f60c383d96000945edbc9a1a187b5c6/opening-c-handoff-v2/`
- 基准：`1351f7c` + v1 补丁 + v2 补丁（原因见第 0 节）
- 结论：**FAIL** —— P2-2、P3-1 已修复；P2-1 只修了“着法”类非法输入，**非法 FEN 结构仍可让引擎退出**（P2）

---

## 0. 基线说明：6f01170 在当前环境不存在

按要求先核对 `6f01170`：

```text
$ git cat-file -t 6f01170
致命错误：Not a valid object name 6f01170

$ git log --oneline --all
3986af0 feat: update workspace
1351f7c feat: 新增紫禁鎏金主题并同步文档
2c10ea8 feat: update workspace
```

当前工作区 HEAD 是 `3986af0`（上一轮复测报告的自动提交），没有 `6f01170`，也没有可 fetch 的远端更新。因此**无法执行 `git diff 1351f7c..6f01170`**，无法独立确认该提交是否夹带 engine 或他人改动。

改用任务允许的备选路线：`1351f7c` 干净树依次应用 v1、v2 补丁：

- `git apply --check v1` 通过；
- v1 应用后 `git apply --check v2` 通过；
- 最终 12 个文件 SHA-256 与 v2 HANDOFF 完全一致（`server.py=d990a761…`、`book_tree.json=527d1003…` 等）；
- v2 补丁的 base blob 与 v1 树一致，说明 v2 涉及文件的基线内容等价于 6f01170；但 6f01170 中未被 v2 触及的文件无法单独证明。

**这是本次复测的流程限制，需要林澈/负责人补交 6f01170 或推送后再确认。** 代码结论仍基于等价树完成。

证据：[evidence_meta2.log](docs/qa-opening-c-v2/evidence_meta2.log)

---

## 1. P2-1：非法请求拦截 —— **部分通过，仍有 P2**

### 1.1 已修复并通过的部分（51 项断言，0 失败）

对 `/ai`、`/ai_theme`、`/ai_exclude`、`/analyze` 逐项提交：

| 用例 | 结果 |
|---|---|
| 非法 UCI `a0a9` | 四接口均 400 `illegal_move`，原因含“第 1 手…非法” |
| 走对方子 `h9g7`（开局红先） | 四接口均 400 `illegal_move`，原因含“对方的棋子” |
| UCI 格式错误 `zz99` | 四接口均 400 `invalid_move` |
| `moves` 不是数组 / 元素非字符串 | 四接口均 400 `invalid_moves` / `invalid_move` |
| 非法棋盘 FEN（行数不足、将帅照面、类型错误） | 四接口均 400 `invalid_fen` |
| 送将/白脸将（相 e2 移开暴露帅） | 四接口均 400 `illegal_move` |
| 吃将（`check_move` 构造棋盘） | 返回“不能吃将/帅”，拦截正确 |
| 全部非法请求后 | `engine_pid` 14037 → 14037，日志无“进程已退出/正在重启” |
| 随后合法 `/ai`、`/ai_theme`、`/ai_exclude`、`/analyze` | 全部 200，着法合法 |
| `searchmoves` 混合非法项 | 过滤后只留合法项，`best=h2e2`，200 |
| `searchmoves` 全非法 | 过滤为空，200，引擎自由搜索 |
| `allow` 混合非法项 | 过滤后 `best=h2e2`，200 |
| `allow` 全非法 | 400 `invalid_allow`（“allow 中没有当前局面的合法着法”） |
| `exclude` 非法项 | 过滤后 200；合法排除项仍生效（中炮被排除） |

证据：[p21.log](docs/qa-opening-c-v2/p21.log)

### 1.2 未修复：非法 FEN 结构仍会杀引擎（P2）

`check_fen()` 只调用 `validate_setup_fen()`，后者只校验棋盘行、棋子数量/位置/将帅安全，**不校验 FEN 的字段结构**：走子方、半回合、回合数可以缺失或非法，仍会原样发给 Pikafish。

复现（服务 8731，`engine_pid` 逐次记录）：

| 请求 | 实际 |
|---|---|
| `POST /ai`，FEN `...RNBAKABNR x - - 0 1` | **500 `engine pipe broken`**，1.78 s，PID 16347→16396 |
| `POST /ai`，FEN 只有棋盘（无走子方） | **500**，1.77 s，PID 16396→16425 |
| `POST /ai`，走子方大写 `W` | **500**，1.67 s，PID 16425→16453 |
| `POST /ai`，半回合 `-1` | **500**，1.66 s，PID 16453→16487 |
| `POST /analyze`，走子方 `x` | **500**，1.67 s，PID 16487→16531 |
| `POST /ai_theme`（allow h2e2），走子方 `x` | **200** `{"best":"","tried":0}`，1.51 s，PID 16531→16549 |
| `POST /ai_exclude`（exclude h2e2），走子方 `x` | **200** `{"best":"","tried":0}`，1.57 s，PID 16549→16562 |

- 期望：400 `invalid_fen`，错误原因明确，引擎 PID 不变，无 watchdog 重启；
- 实际：引擎退出并重启（日志 4 次“进程已退出，正在重启”）；`/ai_theme`、`/ai_exclude` 还在引擎死亡后返回 200 空着，前端若拿到会表现为“AI 不出招”；
- 合法 FEN 随后可恢复（200），说明看门狗能兜底，但验收点“全部 400、PID 不变”未达成。

证据：[fen_edges.log](docs/qa-opening-c-v2/fen_edges.log)、[fen_edges_endpoints.log](docs/qa-opening-c-v2/fen_edges_endpoints.log)、[server_8731.log](docs/qa-opening-c-v2/server_8731.log)

**修复建议**：`check_fen()` 增加严格 FEN 结构校验：必须 6 段；走子方只能是 `w`/`b`；王车易位与吃过路兵字段为 `-`；半回合、回合数为非负整数；不满足直接 `BadRequest("invalid_fen")`。这样四个接口会统一在进引擎前返回 400。

---

## 2. P2-2：旧库 / 缺失 / 损坏库的报错 —— 通过

| 场景 | `/health` | 启动日志 | 纯引擎 |
|---|---|---|---|
| 旧 v1 `book_tree.json` | `book:0`、`book_format:2`、`book_error:"book_tree.json 是旧版格式 v1（按着法序列索引，没有 \"format\": 2），已停用开局库：请重新运行 python gui-web/build_book.py 生成新版 book_tree.json"` | 同一句 `[book] …` | `/ai` 200，`h2e2 cp34` |
| 缺失 `book_tree.json` | `book:0`、`book_error:"找不到 book_tree.json（开局库停用，AI 只用引擎）"` | `[book] 找不到…` | `/ai` 200，`b2e2 cp33` |
| 损坏 JSON | `book:0`、`book_error:"book_tree.json 不是合法 JSON：请重新运行 python gui-web/build_book.py 生成新版 book_tree.json"` | `[book] …` | `/ai` 200，`b2e2 cp40` |
| 换回 v2 库 | `book:10841`、`book_error:null` | — | `/ai` 书着 200 |

旧库报错明确指向 v1 与 `build_book.py`，满足验收。缺失库文案虽未带 `build_book.py`，但已说明“开局库停用，AI 只用引擎”，不影响判定；可作为后续文案优化（见 6.1）。

证据：[book_errors.log](docs/qa-opening-c-v2/book_errors.log)、[oldbook_server.log](docs/qa-opening-c-v2/oldbook_server.log)、[missing_server.log](docs/qa-opening-c-v2/missing_server.log)、[corrupt_server.log](docs/qa-opening-c-v2/corrupt_server.log)

---

## 3. P3-1：镜像手候选标记 —— 通过

中文页 6 局抽样：

```text
✅ 炮八平五（实走 炮二平五）（约 59%）
✅ 兵七进一（实走 兵三进一）（约 22%）
✅ 炮八平六（约 1%）
...
```

- 每局**有且只有 1 个 ✅**；
- AI 走 `炮二平五` 时，列表显示代表手 `炮八平五`，并在括号内标“实走 炮二平五”，与着法记录 `1. 炮二平五` 一致；
- 点击另一条候选：`1. 炮二平四` → `1. 炮八平五`，改走行为正常。

英文页抽样 15 局（含至少 6 局采样）：

```text
✅ 炮八平五 (played 炮二平五)(~59%)
✅ 兵七进一 (played 兵三进一)(~22%)
```

- 每局唯一 ✅；`played` 文案与 AI 实际着法一致；无中文残留（棋子/楚河汉界/御除外）。

截图：[中文镜像](docs/qa-opening-c-v2/shots/cn-mirror.png)、[英文镜像](docs/qa-opening-c-v2/shots/en-mirror.png)

---

## 4. 回归与浏览器

| 项目 | 结果 |
|---|---|
| `node tests/test_rules.js` | **27/27 通过**（新增镜像标记用例全过） |
| `python -m unittest discover -s tests` | **64/64 通过，0 skipped，2.73 s**；LiveAPI 7 项全跑 |
| 中文页紫禁鎏金 / 9 套选择器 | 通过 |
| AI 解说 | 走子后 ≥2 条，含“炮二平五…马8进7” |
| AI 预演 3 步 | 开始有旁白/取消按钮，取消后旁白隐藏、着法不变 |
| AI 预演 5 步 | 跑完自动还原，按钮恢复“AI 预演” |
| PWA | SW `xq-v7` active + controller；缓存下刷新主题保持；英文页重载后仍出现 6 条开局库候选、1 条 ✅ |
| 控制台 | 0 error |

证据：[node_rules.log](docs/qa-opening-c-v2/node_rules.log)、[unittest_full.log](docs/qa-opening-c-v2/unittest_full.log)、[browser.log](docs/qa-opening-c-v2/browser.log)、[browser_results.json](docs/qa-opening-c-v2/browser_results.json)、[pwa_check.log](docs/qa-opening-c-v2/pwa_check.log)

---

## 5. 性能与边界

| 指标 | 实测 |
|---|---|
| 10 手合法序列校验 | median 0.341 ms，p95 0.363 ms |
| 40 手合法序列校验 | median 1.456 ms，p95 1.580 ms，max 3.611 ms |
| `book_tree.json` | 250,195 B；`json.load` median 4.12 ms，p95 5.76 ms |
| 冷启动 200 次首着 | P50 2.1 ms，P95 2.8 ms，P99 203.4 ms，**max 553.7 ms**（首次过宫/士角复核） |
| 首着分布 | `ok` 180、`verified` 20、`fallback` 0 |
| 服务 RSS | 21,068 KB |
| 构建确定性 | 两次均为 `527d1003…`；10,841 局面 / 6,750 边 / 0 非法 / 0 解码失败 |
| 依赖 | 无 `package.json`/`requirements.txt`/`pyproject.toml`；import 全部标准库 + 本地 `xiangqi_rules` |
| engine | 与 `1351f7c` 全量 SHA-256 相同；跑服务造成的权限变更已恢复 644 |
| bat | `开始下棋.bat`、`gui-web/启动服务.bat` 相对 `1351f7c` 无 diff |
| 最终 diff | 11 个已跟踪文件 + 2 个新增文件，全部为开局库/文档/测试；无 engine、无 bat、无其他资源 |

Windows 双击 bat 无法在当前 Linux 环境真机执行；已验证等价的 `python3 server.py` 可启动、可服务。另在 Linux 快速重启时仍会遇到基线已有的“端口 TIME_WAIT 误判为已在运行”，与本次 C 路线改动无关。

证据：[perf_validation.log](docs/qa-opening-c-v2/perf_validation.log)、[perf_api_cold.log](docs/qa-opening-c-v2/perf_api_cold.log)、[v2_build1.log](docs/qa-opening-c-v2/v2_build1.log)、[v2_build2.log](docs/qa-opening-c-v2/v2_build2.log)、[evidence_meta2.log](docs/qa-opening-c-v2/evidence_meta2.log)

---

## 6. 缺陷与建议

### P2-1（剩余）非法 FEN 字段结构未校验，仍可让引擎退出

- 复现：见 1.2 节表格，最简一条：
  ```http
  POST /ai
  {"moves":[],"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR x - - 0 1","nobook":true,"level":1}
  ```
- 期望：400 `invalid_fen`，engine PID 不变，无重启。
- 实际：500 `engine pipe broken`，引擎退出重启；`/ai_theme`、`/ai_exclude` 为 200 空着。
- 影响：手工/第三方调用可反复杀引擎；`/ai_theme` 的空着可能被前端当成成功响应。正常 UI 不会生成这种 FEN，所以用户日常对局影响低，但验收项明确要求“全部 400、PID 不变”。
- 建议：严格校验 FEN 六段结构（见 1.2 节）。
- 证据：[fen_edges.log](docs/qa-opening-c-v2/fen_edges.log)、[fen_edges_endpoints.log](docs/qa-opening-c-v2/fen_edges_endpoints.log)

### 6.1 文案优化（非阻塞）

- 缺失 `book_tree.json` 时 `book_error` 为“找不到 book_tree.json（开局库停用，AI 只用引擎）”，未像旧库/损坏库那样给出 `python gui-web/build_book.py`；建议统一补上修复命令。

### 6.2 流程问题

- `6f01170` 在当前沙箱不存在，无法完成 `diff 1351f7c..6f01170` 的提交范围审计；本次用 v1+v2 等价树复测，最终文件哈希与 v2 HANDOFF 一致。建议推送或补交该 commit 后再确认“无他人改动”。

---

## 7. 结论

- **P2-2（旧库/缺失/损坏报错）**：通过。
- **P3-1（镜像手“实走”标记）**：通过，中英文均验证，点击改走正常。
- **P2-1（非法请求拦截）**：着法类非法输入已全部 400 且引擎 PID 不变；但**非法 FEN 字段结构仍能杀引擎**，P2-1 未闭环。
- 回归、浏览器、性能、依赖、engine、diff 范围均通过。

**总体：FAIL。** 修复 FEN 严格校验后，预计可转为 PASS。只测试未改功能代码；交接目录保留未删。
