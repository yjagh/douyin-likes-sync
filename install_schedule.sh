#!/bin/zsh
# 安装 macOS launchd 每日定时任务
# 用法: ./install_schedule.sh [小时] [分钟]   默认 21:30

set -eu
ROOT="${0:A:h}"
HOUR="${1:-21}"
MINUTE="${2:-30}"
LABEL="com.douyin-likes-sync"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/state"
sed -e "s|__REPO_PATH__|$ROOT|g" -e "s|__HOUR__|$HOUR|g" -e "s|__MINUTE__|$MINUTE|g" \
    "$ROOT/launchd/$LABEL.plist.template" > "$PLIST"

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "已安装：每天 $HOUR:$MINUTE 自动同步（launchctl list | grep douyin 查看）"
echo "卸载：launchctl unload $PLIST && rm $PLIST"
