"""在 Notion 中创建"抖音点赞库"数据库（16 个属性，含 formula）。

前置：已创建 internal integration、token 存入文件、目标父页面已连接该集成。
用法: python create_database.py <父页面ID或URL> [config.json 路径]
     （config 此时只需 notion_token_file；成功后把输出的数据源 ID 填回 config）

注意：Notion 公开 API 无法创建视图，画廊/排行/分组等视图需在 Notion 界面手动添加，
      画廊视图记得把"卡片预览"设为"页面内容"。
"""

import json
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent

if len(sys.argv) < 2:
    sys.exit(__doc__)
parent_raw = sys.argv[1]
m = re.search(r"([0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", parent_raw)
if not m:
    sys.exit(f"无法从 {parent_raw} 解析页面 ID")
parent_id = m.group(1)

cfg_path = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "config.json"
cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {"notion_token_file": "~/.notion_token"}
token = Path(cfg["notion_token_file"]).expanduser().read_text().strip()

YEAR_COLORS = {"2026": "red", "2025": "pink", "2024": "purple", "2023": "blue",
               "2022": "green", "2021": "yellow", "2020": "orange", "2019": "brown", "2018": "gray"}

properties = {
    "标题": {"title": {}},
    "作品ID": {"rich_text": {}},
    "类型": {"select": {"options": [
        {"name": "视频", "color": "blue"},
        {"name": "图集", "color": "pink"},
        {"name": "实况", "color": "green"},
    ]}},
    "作者": {"rich_text": {}},
    "抖音链接": {"url": {}},
    "发布时间": {"date": {}},
    "年份": {"select": {"options": [{"name": y, "color": c} for y, c in YEAR_COLORS.items()]}},
    "点赞序号": {"number": {}},
    "时长秒": {"number": {}},
    "时长": {"formula": {"expression":
        'format(floor(prop("时长秒") / 60)) + ":" + if(prop("时长秒") - floor(prop("时长秒") / 60) * 60 < 10, "0", "") + format(prop("时长秒") - floor(prop("时长秒") / 60) * 60)'}},
    "热度": {"number": {}},
    "热度等级": {"formula": {"expression":
        'if(prop("热度") >= 1000000, "🔥🔥🔥 爆款", if(prop("热度") >= 100000, "🔥🔥 热门", "🔥"))'}},
    "话题": {"rich_text": {}},
    "音乐": {"rich_text": {}},
    "已下载": {"checkbox": {}},
    "常客": {"checkbox": {}},
}

resp = httpx.post(
    "https://api.notion.com/v1/databases",
    headers={"Authorization": f"Bearer {token}", "Notion-Version": "2025-09-03",
             "Content-Type": "application/json"},
    json={
        "parent": {"type": "page_id", "page_id": parent_id},
        "title": [{"text": {"content": "抖音点赞库"}}],
        "initial_data_source": {"properties": properties},
    },
    timeout=30,
)
data = resp.json()
if resp.status_code != 200:
    sys.exit(f"创建失败 {resp.status_code}: {data.get('message')}")

ds = data["data_sources"][0]["id"]
print("数据库创建成功！")
print(f"数据库 URL: {data.get('url')}")
print(f"数据源 ID（填入 config.json 的 data_source_id）: {ds}")
