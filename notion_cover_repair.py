"""补挂缺失的封面：扫描库中无内容的页面，下载封面直传并挂载。

导入中断或个别封面失败后运行本脚本兜底；幂等、可断点续传。
用法: python notion_cover_repair.py [config.json 路径]
"""

import csv
import time

import httpx

from notion_import import API, DS_ID, douyin_client, pick_cover, req
from sync_config import load_config

CFG = load_config()
CSV = CFG["_likes_csv"]
PROGRESS = CFG["_state_dir"] / "cover_repair_progress.txt"


def upload_direct(wid: str, url: str) -> str | None:
    try:
        img = douyin_client.get(url)
        if img.status_code != 200 or len(img.content) < 1000:
            return None
    except httpx.HTTPError:
        return None
    ctype = img.headers.get("content-type", "image/jpeg").split(";")[0]
    ext = {"image/webp": "webp", "image/png": "png"}.get(ctype, "jpeg")
    r = req("POST", f"{API}/file_uploads", json={"filename": f"{wid}.{ext}", "content_type": ctype})
    if r.status_code != 200:
        return None
    fid = r.json()["id"]
    r = req("POST", f"{API}/file_uploads/{fid}/send",
            files={"file": (f"{wid}.{ext}", img.content, ctype)})
    if r.status_code != 200 or r.json().get("status") != "uploaded":
        return None
    return fid


def main():
    done = set(PROGRESS.read_text().split()) if PROGRESS.exists() else set()
    print(f"progress 已有 {len(done)} 条", flush=True)

    covers = {}
    with open(CSV, encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            covers[row["作品ID"]] = pick_cover(row)

    pages, cursor = [], None
    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        r = req("POST", f"{API}/data_sources/{DS_ID}/query", json=body).json()
        for page in r.get("results", []):
            rich = page["properties"].get("作品ID", {}).get("rich_text", [])
            if rich:
                pages.append((page["id"], rich[0]["plain_text"]))
        if not r.get("has_more"):
            break
        cursor = r.get("next_cursor")
    print(f"库中共 {len(pages)} 页", flush=True)

    ok = skip_done = has_content = no_url = fail = 0
    t0 = time.time()
    with PROGRESS.open("a") as prog:
        for page_id, wid in pages:
            if wid in done:
                skip_done += 1
                continue
            blocks = req("GET", f"{API}/blocks/{page_id}/children?page_size=1").json()
            if blocks.get("results"):
                has_content += 1
                prog.write(wid + "\n")
                prog.flush()
                continue
            url = covers.get(wid)
            if not url:
                no_url += 1
                prog.write(wid + "\n")
                prog.flush()
                continue
            fid = upload_direct(wid, url)
            if not fid:
                fail += 1
                print(f"[fail] {wid} 封面上传失败", flush=True)
                continue
            r = req("PATCH", f"{API}/blocks/{page_id}/children", json={
                "children": [{"type": "image", "image": {"type": "file_upload", "file_upload": {"id": fid}}}]
            })
            if r.status_code == 200:
                ok += 1
                prog.write(wid + "\n")
                prog.flush()
            else:
                fail += 1
                print(f"[fail] {wid} 挂载失败 {r.status_code} {r.json().get('message', '')[:120]}", flush=True)

            if ok and ok % 100 == 0:
                rate = ok / (time.time() - t0) * 3600
                print(f"[进度] 补图 {ok} 已有内容 {has_content} 失败 {fail} | {rate:.0f} 条/时", flush=True)

    print(f"[完成] 补图 {ok} 已有内容跳过 {has_content} 无可用图 {no_url} 失败 {fail} "
          f"续传跳过 {skip_done} 耗时 {(time.time() - t0) / 60:.1f} 分钟", flush=True)


if __name__ == "__main__":
    main()
