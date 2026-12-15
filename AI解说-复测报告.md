# 「AI 解说」缺陷修复复测报告

| 项目 | 内容 |
| --- | --- |
| 复测对象 | 林澈针对上一轮 4 个缺陷的修复（P2 ×1、P3 ×3） |
| 被测文件 | `gui-web/index.html`、`gui-web/index-en.html` |
| 交接校验 | `index.html` = `ab603ea8…5db57d9ba0`、`index-en.html` = `633022d4…baba444ef0e`，与交接值逐一比对一致后才覆盖同名文件 |
| 测试环境 | Linux、Python 3.13、Node 22、Chrome（headless，puppeteer-core 驱动）；服务 `server.py`，难度中级（movetime 600ms） |
| 复测结论 | **4 项全部 PASS**，未发现遗留缺陷；两套回归测试全绿；修复未引入新问题 |

---

## 1. 修复实现确认（阅读 diff）

只改了两个页面（各 +52/−26），4 处改动与缺陷一一对应：

| 缺陷 | 修复点 | 关键代码 |
| --- | --- | --- |
| P2 摆谱取消丢失解说 | `setupOrig` 快照增加 `comments / cmtLastEval / cmtEvalHistory`，`restoreSetupOrig()` 深拷贝还原并 `renderComments()` | `openSetup()` / `restoreSetupOrig()` |
| P3 绝杀显示「多得 98.7 兵」 | `noteEngineEval()` 中只有双方评分都 `<99` 才计算 `evalDelta`；`renderComments()` 渲染时对 `|eval|>=99` 再兜底跳过；文案改为「较上一次引擎评分…」 | `noteEngineEval()` / `renderComments()` |
| P3 悔棋 delta 跨手 | 新增与开关无关的评分基准表 `cmtEvalHistory`（`cmtRecordEval()`），AI 应手时无论解说是否开启都记录；悔棋按手数截断后重建 `cmtLastEval` | `cmtRecordEval()` / `undo` |
| P3 关闭解说无样式 | 新增 `#commentCard.off` 三条规则（虚线边框 / 标题弱化 / 列表隐藏），原 `classList.toggle("off")` 保留 | 样式表 |

英文版改动与中文版逐条对应（文案为英文本地化），无遗漏。

## 2. 逐项复测结果

### 2.1 P2 摆谱取消后解说与评分基准完整恢复 —— PASS

用例：新局走 2 回合（4 条解说、`cmtLastEval={ply:4}`、history 4 条）→ 依次用三个入口改动摆谱 → 取消。

| 入口 | 编辑中解说条数 | 编辑中界面 | 取消后条数 | 解说内容 | 评分基准 | 棋谱/FEN | 渲染文本 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 标准开局 | 0 | 占位文案 | 4 | 逐字段一致 | `{ply:4,v:3.89}` 一致 | 一致 | 完全一致 |
| 清空棋盘 | 0 | 占位文案 | 4 | 逐字段一致 | 一致 | 一致 | 完全一致 |
| 导入 FEN | 0 | 占位文案 | 4 | 逐字段一致 | 一致 | 一致 | 完全一致 |

- 对比方式：对 `comments`（含 `tags` 数组）、`cmtLastEval`、`cmtEvalHistory` 做 JSON 全等比较，并对 `#comments` 的 `innerText/innerHTML` 做字符串全等比较，全部 `true`。
- 编辑过程中仍按预期清空：三个入口点击后 `comments.length === 0`、列表回到「走一步棋，这里会解释双方每一步的用意。」
- 取消后继续走棋：恢复的第 5、6 手正常生成解说，手数连续（1→6），无重复/断档。
- 证据：[取消前](docs/qa-ai-commentary/retest-p2-before-setup.png) · [编辑中已清空](docs/qa-ai-commentary/retest-p2-edit-cleared.png) · [取消后完整恢复](docs/qa-ai-commentary/retest-p2-after-cancel.png)

### 2.2 P3 绝杀只显示绝杀说明，不再出现「多得 X 兵」 —— PASS

用例：`3k5/9/9/9/R8/4R4/9/9/9/4K4 b`，我执黑先走 `d9d8`，AI（红）返回 `mate 1` 并成杀。

| 检查点 | 结果 |
| --- | --- |
| 人类那手的 `eval` | `99`（mate 标记） |
| 人类那手的 `evalDelta` | `null`（不再计算 99−x） |
| 渲染的评估行 | `评估：AI 已算出绝杀` |
| 是否出现「多得/扳回/X 兵」 | 否（全文匹配 `多得\|扳回\|兵` 均为 false） |
| 对局状态 | `对局结束：红方胜（将死）`，解说标 `绝杀` |
| 普通评分差对照 | `评估：AI 领先 4.0 兵 · 较上一次引擎评分，AI 多得 3.3 兵`，差值 3.31 = 3.96 − 0.65 自洽 |

证据：[绝杀局面评估行](docs/qa-ai-commentary/retest-p3-mate-eval.png)

### 2.3 P3 关闭解说 + 悔棋后同一手 delta 一致、不跨手 —— PASS

用例（复刻上一轮缺陷场景）：解说开启走 2 回合（4 手）→ 关闭解说再走 1 回合（第 5、6 手，不新增解说）→ 打开解说 → 悔棋回到第 4 手 → 重走同一手 → 再悔棋 → 再重走同一手。

| 观测点 | 第 1 次重走 | 第 2 次重走 |
| --- | --- | --- |
| 悔棋后 `cmtLastEval` | `{ply:4, v:3.91}` | `{ply:4, v:3.91}` |
| 该手解说评估 | 4.56 | 4.57 |
| 该手 `evalDelta` | **0.65** | **0.66** |
| 渲染文案 | 较上一次引擎评分，AI 多得 0.6 兵 | 较上一次引擎评分，AI 多得 0.7 兵 |
| 基准是否相邻一手 | 是（4→5） | 是（4→5） |
| 若跨手（对比第 2 手 0.64）应为 | 3.92 | 3.93 |

- 两次重算差值差 0.01 兵，属引擎搜索抖动范围；基准手数始终是上一手（ply 4），不再出现上一轮「2.67 → 6.36」的跨 3 手现象。
- 关键点：关闭解说期间走的两手也进入了 `cmtEvalHistory`（悔棋前 history 有 ply 1–6，悔棋后精确截断到 1–4），这正是修复的核心。
- 证据：[悔棋重算后的分差](docs/qa-ai-commentary/retest-p3-undo-delta.png)

### 2.4 P3 关闭解说后卡片虚线边框 + 列表隐藏，无死代码 —— PASS

关闭解说后的计算样式（`getComputedStyle`）实测：

| 属性 | 开启 | 关闭 | 恢复开启 |
| --- | --- | --- | --- |
| `#commentCard` class | `card` | `card off` | `card` |
| border-style | solid | **dashed** | solid |
| opacity | 1 | **0.85** | 1 |
| 标题颜色 | 主题蓝 | 弱化灰蓝 | 主题蓝 |
| `.comments` display / 高度 | block / 150px | **none / 0px** | block / 150px |
| 关闭提示 | 隐藏 | 显示「解说已关闭…」 | 隐藏 |

- 关闭状态下再走一手：棋局正常推进（4 手），解说仍为 2 条不新增，请求只有 `/health`、`/ai`、`/progress`。
- 死代码检查（两页结果一致）：
  - 旧文案 `比上一轮` / `上一轮多得` / `since the previous search`：**0 处**，已全部替换。
  - `cmtLastEval` 7 处引用全部在用（声明、清空、记录、读取、悔棋重建、快照、还原）；`cmtEvalHistory` 9 处引用全部在用。
  - `off` 相关代码 4 处（3 条 CSS + 1 处 `classList.toggle`），样式与脚本一一对应，无孤立 class 操作、无未使用的残留变量。
- 证据：[关闭解说后的卡片](docs/qa-ai-commentary/retest-p3-commentary-off.png)

## 3. 回归测试

| 套件 | 命令 | 结果 |
| --- | --- | --- |
| 规则 | `node tests/test_rules.js` | 17 条断言全部 PASS，输出「规则测试全部通过」 |
| 服务端 | `python -m unittest discover -s tests` | 13 个用例 OK（服务已启动，Live API 用例未跳过） |

两套测试均在修复版文件覆盖后运行。

## 4. 解说核心逻辑抽查（无回归）

| 抽查项 | 结果 |
| --- | --- |
| 开局前 8 回合（16 手）逐手语义复核 | 16 条解说全部通过：记谱/行棋方/AI 归属与 `moveList` 一致；「将军/绝杀」标签与真实将军状态 100% 对应；「得子/兑子」与是否吃子 100% 对应；标签数均 ≤3。**0 处不一致** |
| 英文版 | `AI Coach / why each move / On`；正文与标签为英文（剥离开局/主变里的中文着法记号后无中文）；关闭提示 `Commentary is off. Tick “On” to resume from the next move.` 正常 |
| 关闭解说是否影响引擎/多请求 | 同 2 回合对局：开启与关闭两种状态下请求完全一致（共 7 次：`/health` 1、`/ai` 2、`/progress` 4），**没有因为解说新增任何接口**；关闭时解说条数 0，开启时 4 条 |
| 请求端点白名单 | 全流程只出现 `/health`、`/ai`、`/ai_exclude`、`/ai_theme`、`/stop`、`/progress`，无新增端点 |

## 5. 资源与边界

| 检查项 | 结果 |
| --- | --- |
| `engine/` 全部文件 + `gui-web/book_tree.json` | 内容 SHA-256 与测试前基线逐一比对：12 项全部 OK |
| 源码改动范围 | `git status` 仅 `gui-web/index.html`、`gui-web/index-en.html` 两个文件被修改；`server.py`、测试、引擎、开局库未动 |
| 引擎文件权限 | 运行时 `server.py` 会 `chmod +x`，测试结束已还原为 `644`，`git status` 无模式变更 |
| 临时产物 | 测试脚本位于仓库外 `/tmp/qa-tools`，未入库；`__pycache__` 已清理 |

## 6. 观察项（非缺陷，供参考）

1. 直接向 `/ai` 提交**非法着法**（例如 `moves:["d9e9"]`）会让 Pikafish 进程退出，服务返回 500 并自动重启引擎。前端只会提交自己的合法着法（`moveList` 由规则引擎生成），全部 UI 流程（本次约 200 次 `/ai` 调用）均为 200；这与 `validateSetupBoard()` 注释里「皮卡鱼遇到非法局面直接退出」的既有设计一致，不属本次修复引入。
2. 英文版解说里的引擎主变仍是中文着法记号（如 `Engine line: 炮2进7 炮八平五 …`），与英文版棋谱列表的既有约定一致，属既有表现。
3. `/health` 仍返回 `nnue_ok:false`（`Threads=4` 时引擎不打印 NNUE 行），搜索与评分数值正常，与上一轮结论一致，与本次修复无关。

## 7. 结论与建议

- 4 个缺陷均已修复并通过复测，无遗留、无新增。
- 建议修复分支按现状合入；后续若再动解说相关代码，重点回归：**摆谱取消的三条路径**、**mate 分不参与兵力差值**、**悔棋按手数截断评分基准**、**`.off` 样式与 `classList.toggle` 的配对**。
