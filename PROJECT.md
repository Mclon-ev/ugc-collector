# UGC-Cllector (`ugc-collector`) — 项目档案与上下文

> 本文档沉淀了 `ugc-collector` 项目的架构、版本演进、本地环境状态、待办规划与开发规范，供新会话快速继承上下文。

## 1. 项目基本信息

- **项目名称**：`UGC-Cllector`
- **GitHub 仓库**：`https://github.com/Mclon-ev/ugc-collector.git`
- **本地仓库路径**：`/Users/kommmmm/.gemini/antigravity/scratch/ugc-collector`
- **当前版本**：`v0.3.1`（开发中 / 待合并 PR）
- **核心定位**：三平台（淘宝/天猫 + 小红书 + 抖音）只读品牌舆情与商品评论（VOC）采集分析工具，采用「本地 Chrome 扩展取数桥 + 本地 Python/SQLite + MCP/Skill」架构。

---

## 2. 架构与核心模块

- **CLI 与 MCP 服务**：
  - `ugc_collector/cli.py`：提供 `doctor`、`fetch`、`export`、`summary`、`mcp`、`xhs-doctor`、`xhs-fetch`、`dy-doctor`、`dy-fetch` 等命令。
  - `ugc_collector/mcp_server.py`：暴露 6 个 MCP 工具：`ugc_doctor`、`ugc_fetch_taobao`、`ugc_fetch_xhs`、`ugc_fetch_douyin`、`ugc_summary`、`ugc_export_excel`。
- **跨平台并发 Bridge（`ugc_collector/bridge.py`）**：
  - 本地 HTTP Bridge 监听 `127.0.0.1:47851`，通过 `acquire_bridge` / `release_bridge` 引用计数共享实例。
  - 按平台（Taobao / XHS / Douyin）拆分任务队列：不同平台可并发执行，同一平台内串行执行。
- **Chrome MV3 扩展取数桥（`extension/background.js`、`extension/manifest.json`）**：
  - 按平台独立轮询（`platformPolling`）。
  - 小红书支持单标签页复用、自动滚动加载及 `window.open` 拦截（`300ms` 内清理多余弹出标签页）。
  - 通过 `sessionBaselineTabs` 记录基准标签页，任务结束调用 `client.close()` 时发送 `cleanup_tabs` 自动关闭采集期间新增的标签页。
  - 遇到滑块/风控/登录校验时，返回并透传 `page_url`，便于人工手动处理验证。
- **数据采集客户端与风控检测**：
  - `ugc_collector/taobao.py`、`ugc_collector/xhs.py`、`ugc_collector/douyin.py`、`ugc_collector/mtop.py`。
  - `mtop.py` 中的 `_extract_verify_url()` 与 `check_risk_text(payload_text, page_url)` 负责提取并输出滑块/验证链接；非风控类单条异常在循环中跳过，风控/验证码/登录异常立即中断并抛出。
- **本地存储（`ugc_collector/storage.py`）**：
  - SQLite 数据库路径：`/Users/kommmmm/.ugc-collector/ugc.db`。
  - 已启用 `timeout=30.0` 与 `PRAGMA journal_mode=WAL;`，支持多平台并发写入。
- **报告模板与一键安装**：
  - `SKILL.md`：定义了数据驱动的统一 Markdown 舆情分析报告模板（按实际数据源自动渲染，无数据平台/模块自动省略）。
  - `scripts/install.sh`：一键配置本机 Codex、Antigravity (AGY) 与 WorkBuddy 的 MCP 与 Skill。

---

## 3. 版本演进记录

- **`v0.2.0`**：实现淘宝/小红书/抖音跨平台并发（共享 Bridge + SQLite WAL + 扩展按平台轮询）；新增滑块/风控验证 URL 输出；优化小红书单标签复用、自动滚动与单条容错；提供 `./scripts/install.sh` 一键接入脚本。
- **`v0.2.1`**：在 `SKILL.md` 中固化统一、数据驱动的 Markdown 舆情分析报告输出模板（支持按数据源动态汇总与缺省省略）。
- **`v0.3.1`**：淘宝扩展桥使用 `taobao_page_reviews` 在详情页打开评价并翻页，合并网络响应和 DOM 评价卡片，同条评价优先保留接口数据；旧版 `taobao_rate` 仍可调用。
- **`v0.3.0`**：新增淘宝/天猫关键词搜索采集（支持综合 / 销量降序 / 价格升降序排序，默认抓前 10 个商品各 3 页评论，单品非风控异常跳过、风控立即中断），复用 CLI `fetch --keyword` 与 MCP `ugc_fetch_taobao` 入口。
- **`v0.2.2`**：新增采集结束后自动清理新增标签页功能（`sessionBaselineTabs` + `cleanup_tabs`），避免测试或采集后残留大量网页；发布 GitHub Release `v0.2.2`。

---

## 4. 本地环境与已有数据状态

- **已接入的本地 AI 客户端**：
  - **Codex**：`~/.codex/config.toml`、`~/.codex/skills/ugc-collector/SKILL.md`
  - **Antigravity (AGY)**：`/Users/kommmmm/.gemini/config/plugins/migrated-settings/mcp_config.json`、`skills/ugc-collector/SKILL.md`
  - **WorkBuddy**：`~/.workbuddy/mcp.json`、`~/.workbuddy/skills/ugc-collector/SKILL.md`
- **本地已采集数据（`/Users/kommmmm/.ugc-collector/ugc.db`）**：
  - 关键词 `曼卡龙 转运珠` 已完成采集与去重入库，共 **191 条**有效相关评论（抖音：31 条视频共 107 条评论；小红书：13 篇笔记共 84 条评论）。
- **测试命令**：
  - `uv run python -m unittest tests/test_core.py`（因包含本地 socket 通信测试 `test_bridge_server_roundtrip`，在沙箱中需开启 `BypassSandbox: true` 运行）。

---

## 5. 待办需求（Backlog）

- 暂无阻塞待办（淘宝关键词搜索采集已在 `v0.3.0` 实现）。

---

## 6. 开发规范与操作红线

1. **Git 与 PR 工作流**：
   - 每次新需求/修复/文档更新前，先同步 `main`（`git checkout main && git pull origin main`）并创建独立分支（`feat/<topic>`、`fix/<topic>`、`docs/<topic>`），严禁向已合并分支继续提交。
   - 提交前运行 `uv run python -m unittest tests/test_core.py`；涉及用户侧变更时同步更新版本号（`pyproject.toml`、`extension/manifest.json`、`scripts/install.sh`）与 `CHANGELOG.md`。
   - 推送分支并创建指向 `main` 的新 PR；PR 合并后切回 `main` 拉取最新代码、删除已合并分支，并在有版本变更时自动创建并推送 `v<version>` Annotated Tag。
2. **采集红线**：
   - 严格保持只读采集，不执行任何线上写操作。
   - 遇到滑块、验证码或风控拦截时立即停止并输出验证链接，交由人工处理，不做自动绕过。
   - 报告与汇总数据严格以数据库实际查询结果为准，严禁编造数量、原话或比例。
