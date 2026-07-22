"""抖音点赞 → Notion 导入（直连 Notion API，幂等，可断点续传）。

流程：查询库中已有作品 → 读 CSV → 对新增作品：下载封面直传 Notion → 建页。
- 已入库/已记录进度的作品自动跳过，可随时中断重跑
- 点赞序号从库内最小值向下递减分配，增量同步的新点赞永远排在最前
- 顺带回填已入库页面的 常客/年份 属性（幂等）

用法: python notion_import.py [config.json 路径]
"""

import csv
import time
from pathlib import Path

import httpx

from sync_config import load_config

CFG = load_config()
TOKEN = CFG["_token"]
DS_ID = CFG["data_source_id"]
CSV = CFG["_likes_csv"]
PROGRESS = CFG["_state_dir"] / "import_progress.txt"
TZ = CFG.get("timezone_offset", "+08:00")
REGULAR_N = int(CFG.get("regular_author_threshold", 10))
API = "https://api.notion.com/v1"
HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Notion-Version": "2025-09-03",
    "Content-Type": "application/json",
}
MIN_INTERVAL = 0.34  # ~3 req/s，Notion API 配额
IMAGE_HINTS = ("douyinpic.com", ".jpeg", ".jpg", ".webp", ".png", ".heic")
DOUYIN_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    " (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
)

client = httpx.Client(headers=HEADERS, timeout=30)
# multipart 上传专用：不能带默认 Content-Type: application/json，否则污染 multipart 边界
upload_client = httpx.Client(
    headers={"Authorization": HEADERS["Authorization"], "Notion-Version": HEADERS["Notion-Version"]},
    timeout=60,
)
douyin_client = httpx.Client(
    headers={"User-Agent": DOUYIN_UA, "Referer": "https://www.douyin.com/"},
    timeout=30,
    follow_redirects=True,
)
_last_req = 0.0


def req(method: str, url: str, **kw) -> httpx.Response:
    """限速 + 429/5xx 重试的请求封装"""
    global _last_req
    c = upload_client if "files" in kw else client
    for attempt in range(6):
        wait = MIN_INTERVAL - (time.monotonic() - _last_req)
        if wait > 0:
            time.sleep(wait)
        _last_req = time.monotonic()
        try:
            resp = c.request(method, url, **kw)
        except httpx.HTTPError as e:
            print(f"[net-retry] {e}", flush=True)
            time.sleep(2 * (attempt + 1))
            continue
        if resp.status_code == 429:
            time.sleep(float(resp.headers.get("Retry-After", 2)) + 0.5)
            continue
        if resp.status_code >= 500:
            time.sleep(2 * (attempt + 1))
            continue
        return resp
    return resp


def existing_pages() -> list[dict]:
    """查询数据源中已有页面的关键属性"""
    pages, cursor = [], None
    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        r = req("POST", f"{API}/data_sources/{DS_ID}/query", json=body).json()
        for page in r.get("results", []):
            p = page["properties"]
            rich = p.get("作品ID", {}).get("rich_text", [])
            author = p.get("作者", {}).get("rich_text", [])
            date = (p.get("发布时间", {}).get("date") or {}).get("start", "")
            year_sel = p.get("年份", {}).get("select")
            pages.append({
                "page_id": page["id"],
                "wid": rich[0]["plain_text"] if rich else "",
                "author": author[0]["plain_text"] if author else "",
                "date": date or "",
                "regular": p.get("常客", {}).get("checkbox", False),
                "year": year_sel["name"] if year_sel else "",
                "seq": p.get("点赞序号", {}).get("number"),
                "downloaded": p.get("已下载", {}).get("checkbox", False),
            })
        if not r.get("has_more"):
            return pages
        cursor = r.get("next_cursor")


def backfill_existing(pages: list[dict], regulars: set[str], downloaded_ids: set[str]) -> None:
    """给已入库页面回填 常客/年份/已下载（已下载只补勾不取消，本地文件是既成事实）"""
    fixed = 0
    for p in pages:
        want_regular = p["author"] in regulars
        want_year = p["date"][:4]
        props = {}
        if p["regular"] != want_regular:
            props["常客"] = {"checkbox": want_regular}
        if want_year and p["year"] != want_year:
            props["年份"] = {"select": {"name": want_year}}
        if not p["downloaded"] and p["wid"] in downloaded_ids:
            props["已下载"] = {"checkbox": True}
        if props:
            r = req("PATCH", f"{API}/pages/{p['page_id']}", json={"properties": props})
            fixed += r.status_code == 200
    print(f"回填已入库页面: {fixed} 条", flush=True)


def pick_cover(row: dict) -> str | None:
    if (u := row["静态封面"]).startswith("http"):
        return u
    first = (row["下载地址"].split(" ") or [""])[0]
    if first.startswith("http") and any(h in first.lower() for h in IMAGE_HINTS):
        return first
    return None


def upload_cover(work_id: str, url: str) -> str | None:
    """自行下载封面并 single_part 直传（抖音 CDN 拒绝 HEAD，不能用 external_url 模式）"""
    try:
        img = douyin_client.get(url)
        if img.status_code != 200 or len(img.content) < 1000:
            return None
    except httpx.HTTPError:
        return None
    ctype = img.headers.get("content-type", "image/jpeg").split(";")[0]
    ext = {"image/webp": "webp", "image/png": "png"}.get(ctype, "jpeg")
    r = req("POST", f"{API}/file_uploads", json={"filename": f"{work_id}.{ext}", "content_type": ctype})
    if r.status_code != 200:
        return None
    fid = r.json()["id"]
    r = req("POST", f"{API}/file_uploads/{fid}/send",
            files={"file": (f"{work_id}.{ext}", img.content, ctype)})
    if r.status_code != 200 or r.json().get("status") != "uploaded":
        return None
    return fid


def hms_to_sec(s: str) -> int:
    try:
        h, m, sec = s.split(":")
        return int(h) * 3600 + int(m) * 60 + int(sec)
    except ValueError:
        return 0


def build_page(row: dict, seq: int, downloaded: bool, regular: bool, cover_fid: str | None) -> dict:
    desc = " ".join(row["作品描述"].split())[:80] or row["作品ID"]
    props = {
        "标题": {"title": [{"text": {"content": desc}}]},
        "作品ID": {"rich_text": [{"text": {"content": row["作品ID"]}}]},
        "类型": {"select": {"name": row["作品类型"]}},
        "作者": {"rich_text": [{"text": {"content": row["账号昵称"][:200]}}]},
        "抖音链接": {"url": row["作品链接"]},
        "点赞序号": {"number": seq},
        "时长秒": {"number": hms_to_sec(row["视频时长"])},
        "热度": {"number": int(row["点赞数量"] or 0)},
        "已下载": {"checkbox": downloaded},
        "常客": {"checkbox": regular},
    }
    if row["发布时间"]:
        props["发布时间"] = {"date": {"start": row["发布时间"].replace(" ", "T") + TZ}}
        props["年份"] = {"select": {"name": row["发布时间"][:4]}}
    if topic := row["作品话题"][:200].strip():
        props["话题"] = {"rich_text": [{"text": {"content": topic}}]}
    music = " - ".join(x for x in (row["音乐标题"], row["音乐作者"]) if x.strip())[:100]
    if music:
        props["音乐"] = {"rich_text": [{"text": {"content": music}}]}
    page = {"parent": {"type": "data_source_id", "data_source_id": DS_ID}, "properties": props}
    if cover_fid:
        page["children"] = [{"type": "image", "image": {"type": "file_upload", "file_upload": {"id": cover_fid}}}]
    return page


def main():
    done = set(PROGRESS.read_text().split()) if PROGRESS.exists() else set()
    print(f"progress 文件已有 {len(done)} 条", flush=True)

    with open(CSV, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    print(f"CSV 共 {len(rows)} 行", flush=True)

    author_counts = {}
    for r in rows:
        author_counts[r["账号昵称"]] = author_counts.get(r["账号昵称"], 0) + 1
    regulars = {a for a, c in author_counts.items() if c >= REGULAR_N}
    print(f"常客作者(点赞≥{REGULAR_N}次): {len(regulars)} 人", flush=True)

    # 已下载集合：优先读采集器的下载记录数据库（实时），归档 CSV 作为补充
    downloaded_ids = set()
    record_db = CFG["_downloader_dir"] / "Volume" / "DouK-Downloader.db"
    if record_db.exists():
        import sqlite3
        with sqlite3.connect(record_db) as conn:
            downloaded_ids |= {r[0] for r in conn.execute("SELECT ID FROM download_data")}
    if pattern := CFG.get("downloaded_archive_glob"):
        from glob import glob as fglob
        p = Path(pattern).expanduser()
        if not p.is_absolute():
            p = Path(__file__).resolve().parent / pattern
        for f in fglob(str(p)):
            with open(f, encoding="utf-8-sig") as fh:
                downloaded_ids |= {r["作品ID"] for r in csv.DictReader(fh)}
    print(f"本地已下载记录: {len(downloaded_ids)} 条", flush=True)

    pages = existing_pages()
    print(f"Notion 库中已有 {len(pages)} 条", flush=True)
    backfill_existing(pages, regulars, downloaded_ids)
    done |= {p["wid"] for p in pages if p["wid"]}

    # 收集待导入的新行；点赞序号从库内最小值向下递减分配，
    # 保证增量同步的新点赞（CSV 尾部追加、批内新在前）仍排在最前
    seen, new_rows = set(), []
    for row in rows:
        wid = row["作品ID"]
        if wid in done or wid in seen:
            continue
        seen.add(wid)
        new_rows.append(row)
    skip = len(rows) - len(new_rows)
    existing_seqs = [p["seq"] for p in pages if p["seq"] is not None]
    min_seq = min(existing_seqs) if existing_seqs else len(new_rows) + 1
    print(f"新增待导入 {len(new_rows)} 条，序号从 {min_seq - len(new_rows)} 起", flush=True)

    ok = fail = no_cover = 0
    t0 = time.time()
    with PROGRESS.open("a") as prog:
        for i, row in enumerate(new_rows):
            wid = row["作品ID"]
            seq = min_seq - len(new_rows) + i

            cover_fid = None
            if url := pick_cover(row):
                cover_fid = upload_cover(wid, url)
            if not cover_fid:
                no_cover += 1

            r = req("POST", f"{API}/pages",
                    json=build_page(row, seq, wid in downloaded_ids, row["账号昵称"] in regulars, cover_fid))
            if r.status_code == 200:
                ok += 1
                prog.write(wid + "\n")
                prog.flush()
            else:
                fail += 1
                msg = r.json().get("message", "")[:150]
                print(f"[fail] seq={seq} id={wid} {r.status_code} {msg}", flush=True)

            if ok and ok % 50 == 0:
                rate = ok / (time.time() - t0) * 3600
                remain = len(new_rows) - ok - fail
                print(f"[进度] 成功 {ok} 失败 {fail} 跳过 {skip} 无封面 {no_cover} | "
                      f"速率 {rate:.0f} 条/时 剩余约 {remain / max(rate, 1) * 60:.0f} 分钟", flush=True)

    print(f"[完成] 成功 {ok} 失败 {fail} 跳过 {skip} 无封面(纯文本页) {no_cover} "
          f"耗时 {(time.time() - t0) / 60:.1f} 分钟", flush=True)


if __name__ == "__main__":
    main()
