<div align="center">

# 中国象棋 AI · Pikafish + Web GUI

**本地离线运行的中国象棋对弈程序**<br>
顶级引擎 · 10,841 局面职业开局库 · 可点击候选着法 · 赛博美学

[![Release](https://img.shields.io/github/v/release/rallait/xiangqi-pikafish-web?style=flat-square&color=00e5ff)](../../releases)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078d4?style=flat-square&logo=windows&logoColor=white)](../../releases)
[![License](https://img.shields.io/badge/License-MIT%20%2B%20GPL--3.0-green?style=flat-square)](#许可)
[![Stars](https://img.shields.io/github/stars/rallait/xiangqi-pikafish-web?style=flat-square&color=ffd24d)](../../stargazers)

**[English README](README_EN.md)** · [下载即用版](../../releases) · [使用说明](usage.md)

</div>

![赛博霓虹主题](docs/screenshot-cyber.png)

<details>
<summary>更多主题截图（共 9 套，点击展开）</summary>

| 樱花粉雪 | 青花瓷韵 |
|---|---|
| ![樱花粉雪](docs/screenshot-sakura.png) | ![青花瓷韵](docs/screenshot-porcelain.png) |
| **暗夜紫罗** | **曜石黑金** |
| ![暗夜紫罗](docs/screenshot-nocturne.png) | ![曜石黑金](docs/screenshot-gold.png) |
| **经典木纹** | **墨玉青金** |
| ![经典木纹](docs/screenshot-wood.png) | ![墨玉青金](docs/screenshot-jade.png) |
| **水墨宣纸** | **紫禁鎏金** |
| ![水墨宣纸](docs/screenshot-ink.png) | ![紫禁鎏金](docs/screenshot-imperial.png) |

</details>

## 功能

| 类别 | 说明 |
|------|------|
| **强引擎** | Pikafish 2026-09-06，线程数与哈希按 CPU/内存自适应（上限 8 线程 / 512MB），五档难度（默认高级 2s/步，随对局深入自动加时，越下越强；入门档用引擎限强而不是只压短思考时间） |
| **职业开局库** | 由 Eleeye BOOK.DAT 翻译的 10,841 个局面（12,081 条着法），按局面键索引、转置复用，按职业比赛统计权重选着，零延迟 |
| **AI 候选着法** | 每步给出前 3 候选（中文记谱 + 我方视角分差 + 评分条 + 续着），**点击候选即可让 AI 改走该手** |
| **AI 棋理解说** | 双方每一步自动生成 3–6 句：动作/目的 → 战术/威胁 → 主变/风险；识别马后炮、重炮、闷宫、双车错、抽将、牵制、闪击、捉双、兑子得子、无根子被攻、绝杀、将军 12 类战术；可开关，只消费已有评分/主变/候选，不额外请求引擎 |
| **AI 预演** | 解说卡片内点「AI 预演」，选 3 步 / 5 步，把引擎主变逐步演示在棋盘上（滑行动画 + 起止高亮 + 「AI 预想」旁白）；不真正落子，结束/取消/新局/悔棋/摆谱自动还原；演示期间禁止走子 |
| **手动摆谱** | 空盘摆放 / 工具栏点选 / 右键放删 / 拖动改位 / 快捷键（E 清空、N 开局、S 开始、Esc 退出）/ FEN 导入；对局中途也能进，可设「我执」与「谁先走」，接管后不走套路和开局库，引擎直接按摆出的局面行棋 |
| **思考控制** | AI 思考时可随时点「停止思考」；状态区实时显示搜索深度、节点数与耗时 |
| **局势评估卡** | 白话结论（我方略优 / 对方大优…）+ 主题色形势条 + 最近 12 手评估走势折线 + 中文主变 + 多候选评分条 |
| **棋谱回看** | 着法记录逐手可点，回看任意历史局面（当前步高亮、战损同步回到该手），点棋盘 / Esc / 「回到当前」返回 |
| **规则完备** | 长将/长捉违规判定、三次重复局面、六十回合和棋、将帅照面（白脸将）约束 |
| **美术** | 9 套主题随时切换（赛博霓虹/经典木纹/墨玉青金/水墨宣纸/青花瓷韵/暗夜紫罗/曜石黑金/樱花粉雪/紫禁鎏金，支持 `?theme=xxx` 链接直达），落子滑行动画、落点涟漪冲击波、吃子碎裂特效、将军/绝杀全屏横幅、被将军方老将红圈脉冲、走子路径箭头、战损小棋子图标、落子音效 |
| **套路模式** | AI 按指定开局套路（中炮、飞相、仙人指路等）见招拆招 |
| **PWA** | 自带 manifest + service worker，可从浏览器"安装"成桌面应用，静态资源离线缓存秒开 |
| **英文界面** | `gui-web/index-en.html` 全英文 UI（棋子字与中文记谱保留），访问 `/index-en.html` 即用 |

## AI 棋理解说与 AI 预演

### AI 棋理解说（右侧「AI 解说」卡）

- **逐步解说**：你与 AI 每走一步，自动生成 3–6 句——这步做了什么 → 目的与威胁 → 后续主变/风险；同一局内会轮换句式，避免每步一个模板。
- **12 类战术识别**：马后炮、重炮、闷宫、双车错、抽将、牵制、闪击、捉双、兑子得子、无根子被攻、绝杀、将军。判定只基于走子前后的局面、合法着法与将军/捉子关系，宁可漏报不误报。
- **主变与候选**：用这一步已经返回的 `pv` 和 MultiPV 候选，说明接下来 1–2 步的走向，以及为什么选这手而不是次优。
- **可开关**：卡片右上角取消勾选「开启」后不再生成文本；悔棋会同步删掉被悔掉的解说，新局或摆谱导入新局面前会清空。
- **零额外开销**：只消费本次搜索已有的评分、主变与候选，不新增引擎请求、不联网。

> **开局库阶段的解说边界**：AI 的着法来自职业开局库时，这一步本身没有引擎评分和主变（库里只有着法与职业权重），解说会以开局库意图、局面与战术读法为主；脱离开局库、由引擎搜索选着后，才会有引擎评分变化与主变续着。

### AI 预演（解说卡片内）

- **入口**：「AI 解说」卡片里的 **AI 预演** 按钮，旁边可选 **3 步 / 5 步**。
- **只演不下**：点一次会对当前局面做一次分析，只取引擎主变，在棋盘上临时演示接下来 3/5 步；不会真正落子，也不改变对局结果。
- **演示效果**：每步都有落子滑行动画与起止点高亮，旁白逐条显示「AI 预想：第 N 步 红方 炮二平五」。
- **随时还原**：演示结束、再点一次按钮、点棋盘、按 Esc、开新局、悔棋、摆谱或点分析，都会完整恢复到演示前的局面——棋盘、FEN、行棋方、着法记录、解说、评估面板（评分/深度/节点/耗时）与按钮状态。
- **期间锁定**：演示过程中不能走子或改走候选；引擎失败或主变不足所选步数时会提示原因，并保持原局面。
- **与开局库的关系**：预演走的是引擎分析，因此开局阶段也能看到引擎主变；它只是演示，不会改变开局库选着，也不会替你把棋走出去。

## 快速开始（Windows）

**前提**：安装 [Python 3.8+](https://www.python.org/downloads/)（安装时务必勾选 **Add python.exe to PATH**）。无需安装任何第三方包。

**方式一（推荐，免装 git）**：到 [Releases](../../releases) 下载 zip，解压到任意目录，双击 `开始下棋.bat`。

**方式二（克隆源码）**：

```bat
git clone https://github.com/rallait/xiangqi-pikafish-web.git
cd xiangqi-pikafish-web
开始下棋.bat
```

浏览器会自动打开 <http://127.0.0.1:8731>（如未自动打开请手动访问）。关闭黑色命令行窗口即退出程序。

## 职业开局库格式（可复用）

`gui-web/book_tree.json` 由 Eleeye 的 `BOOK.DAT` 转换而来（转换脚本 `build_book.py`），结构极简，任何象棋程序都可以直接复用：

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

- **format**：库格式版本，固定为 `2`（按局面键索引）。旧版 v1 按"着法序列"索引，服务端会拒绝加载并在启动日志和 `/health` 的 `book_error` 里提示重跑 `build_book.py`
- **key**：局面键，即 ElephantEye / BOOK.DAT 的 Zobrist `lock1`（8 位小写十六进制）。同一局面的不同着法顺序（转置）算同一个键，所以 `炮二平五 马8进7 马二进三` 与 `马二进三 马8进7 炮二平五` 共用一条记录
- **value**：`{下一着: 权重}`，UCI 坐标着法（如 `h2e2` = 炮二平五）；权重来自 Eleeye 职业比赛对局统计，可按权重随机/排序选着
- 查询方式：从初始局面重放当前着法序列得到棋盘，算 `lock1` 查表；直接查不到时再查左右镜像局面（把返回着法镜像回来）。服务端还会用完整规则过滤一次非法着法
- 规模：12,081 条记录 / 10,841 个局面，覆盖开局前 12 回合（`max_ply = 24`）；重跑 `python gui-web/build_book.py` 可再生成

坐标系约定：`a0` 为棋盘左下角（红方视角），列 `a-i`，行 `0-9`，与 Pikafish 一致。

## 目录结构

```
engine/          Pikafish 引擎（Windows/Linux/macOS/Android 二进制 + NNUE 权重 + 官方许可）
gui-web/         Web 界面与服务端
  index.html     单文件前端（棋盘 SVG、规则引擎、动画特效、主题系统）
  index-en.html  英文版前端
  manifest.json / sw.js / icon-*.png   PWA 安装与离线缓存
  server.py      HTTP 服务 + UCI 引擎桥接（开局库、MultiPV 候选、长将排除）
  book_tree.json 职业开局库（10,841 局面，由 BOOK.DAT 生成）
  build_book.py  BOOK.DAT → book_tree.json 转换脚本
docs/            界面截图
tests/           自动化回归测试
  test_rules.js  规则测试（FEN 往返、合法着法、白脸将、中文记谱）
  test_server.py 服务端测试（开局库/难度/评分换算 + 接口联测）
开始下棋.bat     一键启动
usage.md         使用说明
```

## 测试

无需第三方依赖，改完代码建议跑一遍：

```bash
node tests/test_rules.js                      # 纯规则回归，零依赖
python -m unittest discover -s tests -v       # 服务端；接口用例在服务未启动时自动跳过
```

规则测试直接从 `gui-web/index.html` 抽取纯函数执行，不依赖 DOM；服务端测试覆盖开局库查询、难度加时、评分换算、非法着法与非法 FEN 拦截（返回 400 且引擎进程不能被搞挂），以及 `/health`、`/progress`、`/stop`、带 `fen` 的 `/ai` 接口。

## 许可

- Pikafish 引擎与 NNUE 权重：GPL-3.0（见 `engine/Copying.txt`、`engine/NNUE-License.md`）
- 开局库源数据 BOOK.DAT 来自 Eleeye（GPL）
- 本仓库自研代码（gui-web、脚本、文档）：MIT
