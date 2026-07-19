#!/bin/zsh
# 一键安装：clone TikTokDownloader（默认用 yjagh 的 fork 作为稳定源）→ 打补丁 → 装依赖
# 用法: ./setup.sh [仓库地址]
#   默认源: https://github.com/yjagh/TikTokDownloader（锁定实测 commit）
#   想追官方最新: ./setup.sh https://github.com/JoeanAmier/TikTokDownloader

set -eu
ROOT="${0:A:h}"
REPO="${1:-https://github.com/yjagh/TikTokDownloader.git}"
PINNED_COMMIT="db7ba89c71c57c351d873acb88b3659c4992d40d"
DEST="$ROOT/TikTokDownloader"

command -v uv >/dev/null || { echo "需要先安装 uv: https://docs.astral.sh/uv/"; exit 1; }

if [ -d "$DEST/.git" ]; then
    echo "TikTokDownloader 已存在，跳过 clone"
else
    git clone "$REPO" "$DEST"
    cd "$DEST"
    if git checkout -q "$PINNED_COMMIT" 2>/dev/null; then
        echo "已锁定实测 commit ${PINNED_COMMIT:0:8}"
    else
        echo "[警告] 该源没有实测 commit，使用默认分支 HEAD（补丁可能失败）"
    fi
fi

cd "$DEST"
for p in "$ROOT"/patches/*.patch; do
    if git apply --check "$p" 2>/dev/null; then
        git apply "$p"
        echo "已应用补丁: ${p:t}"
    elif git apply --reverse --check "$p" 2>/dev/null; then
        echo "补丁已存在，跳过: ${p:t}"
    else
        echo "[警告] 补丁不适用（上游可能已修复或改动）: ${p:t}"
    fi
done

uv sync --no-dev
echo ""
echo "安装完成。接下来："
echo "1. cd TikTokDownloader && uv run --no-dev main.py  # 首次运行：选语言、同意声明、写入 Cookie"
echo "2. 编辑 Volume/settings.json: accounts_urls 填主页链接、tab=favorite、download=false、max_pages 按需"
echo "3. 建 Notion 集成并存 token，运行 create_database.py 建库"
echo "4. cp config.example.json config.json 并填写，然后 ./daily_sync.sh 试跑"
echo "详见 README.md"
