# ugc-collector · 品牌舆情监测与商品 VOC 分析工具

独立、轻量的三平台（**淘宝/天猫 + 小红书 + 抖音**）只读评论与 UGC 采集分析工具。
采用 **「本机 Chrome 扩展取数桥 + 本地 Python/SQLite + MCP/Skill」** 架构，团队成员各自在自己电脑安装即可独立使用，互不挤号、不碰线上写操作。

## 一、团队成员 3 分钟上手（模式 B）

### 第 1 步：准备环境
- 安装 Google Chrome 与 `uv`（Mac：`brew install uv` 或见 [uv 官网](https://docs.astral.sh/uv/)）。
- 获取本工具目录（例如 `git clone` 到本地 `~/ugc-collector`）。

### 第 2 步：一键接入 AI 助手（或让你的 AI 自动执行）
在项目根目录运行一键安装脚本，会自动识别本机已安装的 **Codex / Antigravity / WorkBuddy**，并无损写入 MCP 与 Skill 配置：
```bash
./scripts/install.sh
```
> 也可以直接把本项目路径发给你的 AI 助手说：「帮我运行 `./scripts/install.sh` 安装 `ugc-collector`」。完成后重启或新开一个会话即可。

### 第 3 步：在 Chrome 加载取数桥扩展（只需一次）
1. Chrome 打开 `chrome://extensions`，打开右上角 **开发者模式**。
2. 点击 **加载已解压的扩展程序**，选择本目录下的 `extension/` 文件夹。
3. 在 Chrome 中登录日常使用的账号，并保持需要采集的平台标签页打开：
   - 淘宝/天猫：`https://www.taobao.com`
   - 小红书：`https://www.xiaohongshu.com`
   - 抖音：`https://www.douyin.com`

### 附：手动接入 AI 助手（可选，自动脚本已覆盖）

#### 方式 1：接入 Codex（`~/.codex/config.toml`）
在 `~/.codex/config.toml` 追加：
```toml
[mcp_servers.ugc-collector]
command = "/你的实际路径/ugc-collector/scripts/ugc.sh"
args = ["mcp"]
startup_timeout_sec = 60
tool_timeout_sec = 300
env = { PYTHONUTF8 = "1" }
```
并将本目录的 `SKILL.md` 复制到 `~/.codex/skills/ugc-collector/SKILL.md`，重启 Codex 即可。

#### 方式 2：接入 Antigravity
在插件的 `mcp_config.json` 中加入：
```json
{
  "mcpServers": {
    "ugc-collector": {
      "command": "/你的实际路径/ugc-collector/scripts/ugc.sh",
      "args": ["mcp"],
      "env": { "PYTHONUTF8": "1" }
    }
  }
}
```
并将 `SKILL.md` 放入对应插件的 `skills/ugc-collector/` 目录。

#### 方式 3：接入 WorkBuddy（腾讯）
1. **配置 MCP**：编辑 `~/.workbuddy/mcp.json`（Windows 为 `C:\Users\<用户名>\.workbuddy\mcp.json`，也可放在项目根目录 `.mcp.json`）：
   - **macOS / Linux**：
     ```json
     {
       "mcpServers": {
         "ugc-collector": {
           "command": "/你的实际路径/ugc-collector/scripts/ugc.sh",
           "args": ["mcp"],
           "env": { "PYTHONUTF8": "1" }
         }
       }
     }
     ```
   - **Windows**（无需 Bash，直接通过 `uv` 启动）：
     ```json
     {
       "mcpServers": {
         "ugc-collector": {
           "command": "uv",
           "args": [
             "run",
             "--project",
             "C:/你的实际路径/ugc-collector",
             "python",
             "-m",
             "ugc_collector.cli",
             "mcp"
           ],
           "env": { "PYTHONUTF8": "1" }
         }
       }
     }
     ```
2. **安装 Skill**（二选一）：
   - **手动放置**：将本目录的 `SKILL.md` 复制到 `~/.workbuddy/skills/ugc-collector/SKILL.md`（Windows 为 `C:\Users\<用户名>\.workbuddy\skills\ugc-collector\SKILL.md`，注意 `SKILL.md` 必须直接位于 `ugc-collector/` 文件夹第一层）。
   - **客户端导入**：在 WorkBuddy 中打开 **技能 → 添加技能 → 本地导入**，选择包含 `SKILL.md` 的文件夹。
3. **开始使用**：重启 WorkBuddy（或在设置中刷新 MCP 与技能列表），确认 Chrome 已加载 `extension/` 且登录目标平台后，即可在对话中直接输入下方「二、日常怎么用」的自然语言指令；首次可先让 WorkBuddy 执行 `ugc_doctor` 检查连通性。

---

## 二、日常怎么用（直接用自然语言对 AI 说）

- **品牌舆情监测**：
  > 「帮我做一次『某品牌 转运珠』的品牌舆情监测，抓小红书前 5 篇和抖音前 5 条视频的评论，按舆情简报模板输出，并导出 Excel。」
- **单品消费者反馈（VOC）**：
  > 「抓取淘宝商品 `123456789012` 的前 5 页评价，再结合小红书『示例关键词』的评论，输出一份商品消费者反馈报告。」
- **批量商品巡检**：
  > 「读取这份 `items.csv` 里的商品 ID，每个抓 3 页评论入库，汇总所有商品的 Top 痛点并导出表格。」

---

## 三、命令行直接用法（可选）

```bash
# 1. 淘宝商品评论（单品、批量清单或关键词搜索）
./scripts/ugc.sh --via bridge doctor
./scripts/ugc.sh --via bridge fetch --item-id 123456789012 --pages 3
./scripts/ugc.sh --via bridge fetch --input items.csv --pages 3
./scripts/ugc.sh --via bridge fetch --keyword "示例品牌 转运珠" --items 10 --pages 3 --sort sale-desc

# 2. 小红书 / 抖音 UGC
./scripts/ugc.sh xhs-fetch --keyword "示例关键词" --notes 5 --pages 1
./scripts/ugc.sh dy-fetch --keyword "示例品牌 转运珠" --videos 5

# 3. 统一汇总与跨平台导出 Excel（默认导出全部平台）
./scripts/ugc.sh summary --platform all
./scripts/ugc.sh export --platform all --out ugc-report.xlsx
```

## 目录结构
- `extension/`：Chrome MV3 取数桥扩展（淘宝 MTOP + 小红书/抖音原生响应截获）
- `ugc_collector/`：本地桥、淘宝/小红书/抖音采集模块、SQLite 存储与 Excel 导出、MCP 服务
- `scripts/ugc.sh`：基于 `uv` 的统一启动脚本
- `SKILL.md`：AI 助手技能规范与两套固定报告模板（舆情监测 / 商品 VOC）
- `tests/test_core.py`：离线单元测试
