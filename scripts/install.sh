#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT_DIR

python3 - <<'PY'
import json
import os
import shutil
from pathlib import Path

root = Path(os.environ["ROOT_DIR"]).resolve()
ugc_sh = str(root / "scripts" / "ugc.sh")
skill_src = root / "SKILL.md"
home = Path.home()

mcp_entry = {
    "command": ugc_sh,
    "args": ["mcp"],
    "env": {"PYTHONUTF8": "1"},
}

configured = []


def update_json_mcp(json_path: Path) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if json_path.exists():
        text = json_path.read_text(encoding="utf-8").strip()
        if text:
            data = json.loads(text)
    servers = data.setdefault("mcpServers", {})
    servers["ugc-collector"] = mcp_entry
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def copy_skill(dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(skill_src, dest_dir / "SKILL.md")


# 1. Codex
codex_dir = home / ".codex"
if codex_dir.exists():
    copy_skill(codex_dir / "skills" / "ugc-collector")
    cfg_path = codex_dir / "config.toml"
    cfg_text = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
    if "[mcp_servers.ugc-collector]" not in cfg_text:
        block = (
            "\n[mcp_servers.ugc-collector]\n"
            f'command = "{ugc_sh}"\n'
            'args = ["mcp"]\n'
            "startup_timeout_sec = 60\n"
            "tool_timeout_sec = 300\n"
            'env = { PYTHONUTF8 = "1" }\n'
        )
        cfg_path.write_text(cfg_text.rstrip() + "\n" + block, encoding="utf-8")
    configured.append("Codex (~/.codex)")

# 2. Antigravity (AGY)
agy_plugins = home / ".gemini" / "config" / "plugins"
if agy_plugins.exists():
    migrated = agy_plugins / "migrated-settings"
    target_plugin = migrated if migrated.exists() else (agy_plugins / "ugc-collector")
    if target_plugin != migrated and not (target_plugin / "plugin.json").exists():
        target_plugin.mkdir(parents=True, exist_ok=True)
        (target_plugin / "plugin.json").write_text(
            json.dumps(
                {
                    "name": "ugc-collector",
                    "displayName": "UGC Collector",
                    "version": "0.1.0",
                    "description": "Taobao, Xiaohongshu, and Douyin UGC collector.",
                },
                ensure_ascii=False,
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
    update_json_mcp(target_plugin / "mcp_config.json")
    copy_skill(target_plugin / "skills" / "ugc-collector")
    configured.append(f"Antigravity ({target_plugin})")

# 3. WorkBuddy
wb_dir = home / ".workbuddy"
if wb_dir.exists():
    update_json_mcp(wb_dir / "mcp.json")
    copy_skill(wb_dir / "skills" / "ugc-collector")
    configured.append("WorkBuddy (~/.workbuddy)")

if configured:
    print("已成功为以下 AI 客户端配置 ugc-collector (MCP + Skill):")
    for item in configured:
        print(f"  - {item}")
else:
    print("未检测到 ~/.codex、~/.gemini/config/plugins 或 ~/.workbuddy 目录，请参考 README.md 手动配置。")

if not shutil.which("uv"):
    print("\n[提示] 未在 PATH 中检测到 uv，请先安装: brew install uv")

print(
    "\n下一步只需完成 Chrome 扩展加载：\n"
    f"  1. Chrome 打开 chrome://extensions -> 开启「开发者模式」->「加载已解压的扩展程序」-> 选择 {root / 'extension'}\n"
    "  2. 在 Chrome 打开并登录需要采集的平台（taobao.com / xiaohongshu.com / douyin.com）\n"
    "  3. 重启或新开一个 AI 会话，即可直接调用 ugc-collector"
)
PY
