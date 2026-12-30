#!/usr/bin/env python3
"""ดึงรายชื่อคลิปจากช่อง YouTube สำหรับหน้า drive/ (ไม่ใช้ API key)
สะสมคลิปเก่าไว้ใน data/videos.json และเก็บของเดิมเมื่อช่องไหนดึงไม่ได้ชั่วคราว"""
import json, sys, time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from fetch import http_get, parse_youtube, resolve_channel_id

OUT = HERE.parent / "data" / "videos.json"
FEED = "https://www.youtube.com/feeds/videos.xml?"


def fetch(ch, known):
    """คืน (channel_id, ชื่อช่อง, คลิป) UULF คือเพลย์ลิสต์คลิปยาวของช่อง ไม่มี Shorts"""
    cid = ch.get("channel_id") or known.get("channel_id") or resolve_channel_id(ch["url"])
    urls = [FEED + "playlist_id=UULF" + cid[2:], FEED + "channel_id=" + cid]
    if ch.get("playlist_id"):
        urls.insert(0, FEED + "playlist_id=" + ch["playlist_id"])
    items, title, err = {}, "", None
    for n, url in enumerate(urls):
        try:
            t, rows = parse_youtube(http_get(url, tries=2))
        except Exception as exc:
            err = exc
            continue
        if "channel_id=" in url:
            title = t
        special = bool(ch.get("playlist_id")) and n == 0
        for r in rows:
            if special or not ch.get("match") or ch["match"] in r["title"]:
                items.setdefault(r["id"], r)
    if not items and err:
        raise err
    return cid, title, list(items.values())


def main():
    conf = json.loads((HERE / "shows.json").read_text(encoding="utf-8"))
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    known = {c["url"]: c for c in old.get("channels", [])}
    limit = int(conf.get("videos_per_channel", 60))
    status, items = {}, {}
    todo = conf["channels"]
    for rnd in range(3):                       # YouTube ตอบ 503 เป็นพัก ๆ จึงวนซ้ำเฉพาะช่องที่พลาด
        failed = []
        for ch in todo:
            k = known.get(ch["url"], {})
            entry = {"url": ch["url"], "cat": ch["cat"], "weight": ch.get("weight", 1),
                     "intl": ch.get("intl", False), "channel_id": k.get("channel_id", ""),
                     "name": ch.get("name") or k.get("name") or ch["url"].rsplit("@", 1)[-1], "ok": False, "error": ""}
            rows = {i["vid"]: i for i in old.get("items", []) if i["ch"] == ch["url"]}
            try:
                cid, title, got = fetch(ch, k)
                entry.update(ok=True, channel_id=cid)
                if title and not ch.get("name"):
                    entry["name"] = title
                for r in got:
                    if not r["is_short"] and "#shorts" not in r["title"].lower():
                        vid = r["id"][3:]
                        rows[vid] = {"vid": vid, "ch": ch["url"], "title": r["title"], "published": r["published"] or ""}
            except Exception as exc:
                entry["error"] = str(exc)[:160]
                failed.append(ch)
            items[ch["url"]] = sorted(rows.values(), key=lambda r: r["published"], reverse=True)[:limit]
            status[ch["url"]] = entry
        todo = failed
        if not todo:
            break
        time.sleep(15)
    for e in status.values():
        print("ok  " if e["ok"] else "FAIL", e["name"], len(items[e["url"]]), e["error"])
    OUT.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "channels": [status[c["url"]] for c in conf["channels"]],
                               "items": [i for c in conf["channels"] for i in items[c["url"]]]},
                              ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
