#!/bin/zsh
# 抖音点赞 → Notion 每日增量同步（纯本地流水线，无 AI 参与）
# 步骤：1) TikTokDownloader 拉取最新几页喜欢列表元数据（追加进 CSV）
#       2) notion_import.py 幂等导入新增作品（含封面直传）
# 用法: daily_sync.sh [config.json 路径]（默认脚本同目录）

set -u
ROOT="${0:A:h}"
CONFIG="${1:-$ROOT/config.json}"
LOG="$ROOT/state/daily_sync.log"
UV="${UV_BIN:-$HOME/.local/bin/uv}"

mkdir -p "$ROOT/state"
DOWNLOADER=$(python3 -c "
import json, pathlib
cfg = json.load(open('$CONFIG'))
p = pathlib.Path(cfg['downloader_dir']).expanduser()
print(p if p.is_absolute() else (pathlib.Path('$ROOT') / p).resolve())
")

echo "===== $(date '+%F %T') 同步开始 =====" >> "$LOG"

cd "$DOWNLOADER" || { echo "TikTokDownloader 目录不存在: $DOWNLOADER" >> "$LOG"; exit 1; }

SYNC_OUT=$("$UV" run --no-dev main.py 2>&1)
echo "$SYNC_OUT" | tail -6 >> "$LOG"

if ! echo "$SYNC_OUT" | grep -q "共获取到"; then
    echo "[警告] 元数据拉取失败（大概率 Cookie 已过期，需要重新写入），跳过 Notion 导入" >> "$LOG"
    exit 1
fi

"$UV" run --no-dev python "$ROOT/notion_import.py" "$CONFIG" >> "$LOG" 2>&1
echo "===== $(date '+%F %T') 同步结束 =====" >> "$LOG"
