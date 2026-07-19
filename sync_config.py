"""共享配置加载：默认读取脚本同目录的 config.json，可用第一个命令行参数覆盖路径。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_config() -> dict:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "config.json"
    if not path.exists():
        sys.exit(f"配置文件不存在: {path}\n请复制 config.example.json 为 config.json 并填写。")
    cfg = json.loads(path.read_text(encoding="utf-8"))

    def resolve(p: str) -> Path:
        q = Path(p).expanduser()
        return q if q.is_absolute() else (ROOT / q).resolve()

    cfg["_token"] = resolve(cfg["notion_token_file"]).read_text().strip()
    cfg["_downloader_dir"] = resolve(cfg["downloader_dir"])
    cfg["_likes_csv"] = resolve(cfg["likes_csv"])
    cfg["_state_dir"] = resolve(cfg.get("state_dir", "./state"))
    cfg["_state_dir"].mkdir(parents=True, exist_ok=True)
    return cfg
