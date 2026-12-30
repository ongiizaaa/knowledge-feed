#!/usr/bin/env python3
"""ดึงรายชื่อตอนพอดแคสต์ (ไฟล์เสียง) สำหรับหน้า drive/ ตามรายการใน shows.json
ใช้เฉพาะ standard library   รัน: python3 drive/fetch_audio.py"""
import hashlib, html, json, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "data" / "audio.json"
MAX_BYTES = 30 * 1024 * 1024
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"


def read_head(url, want):
    """อ่าน feed แค่พอได้จำนวนตอนที่ต้องการ (บางรายการมี 2,000 ตอน ไฟล์ใหญ่มาก)"""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (podcast feed reader)"})
    buf, seen = bytearray(), 0
    with urllib.request.urlopen(req, timeout=30) as resp:
        while seen < want and len(buf) < MAX_BYTES:
            chunk = resp.read(65536)
            if not chunk:
                return bytes(buf)
            start = max(0, len(buf) - 8)
            buf += chunk
            seen += buf.count(b"</item>", start)
    end = buf.rfind(b"</item>")
    if end < 0:
        raise RuntimeError("feed ใหญ่เกินไปหรือไม่มีตอน")
    return bytes(buf[:end + 7]) + b"</channel></rss>"


def seconds(text):
    text = (text or "").strip()
    if not re.fullmatch(r"\d+(:\d+){0,2}(\.\d+)?", text):
        return 0
    total = 0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return int(total)


def iso(text):
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(xml, show, limit):
    rows, root = [], ET.fromstring(xml)
    pic = lambda el: re.sub(r"^http://", "https://", el.get("href") or "") if el is not None else ""
    cover = pic(root.find("channel/" + ITUNES + "image"))
    for it in root.iter("item"):
        enc = it.find("enclosure")
        src = (enc.get("url") or "").strip() if enc is not None else ""
        if not re.match(r"https?://", src):
            continue
        src = re.sub(r"^http://", "https://", src)
        key = (it.findtext("guid") or src).strip()
        rows.append({
            "id": "a:" + hashlib.sha1((show["url"] + key).encode()).hexdigest()[:14],
            "cat": show["cat"], "show": show["name"],
            "title": html.unescape((it.findtext("title") or "ไม่มีชื่อตอน").strip()),
            "src": src, "dur": seconds(it.findtext(ITUNES + "duration")),
            "published": iso(it.findtext("pubDate")),
            "img": pic(it.find(ITUNES + "image")) or cover,
        })
    rows.sort(key=lambda r: r["published"], reverse=True)
    return rows[:limit]


def main():
    conf = json.loads((HERE / "shows.json").read_text(encoding="utf-8"))
    limit = int(conf.get("episodes_per_show", 30))
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))["items"]
    except (OSError, ValueError, KeyError):
        old = []
    items, bad = [], []
    for show in conf["shows"]:
        rows, err = [], None
        for attempt in range(3):
            try:
                rows = parse(read_head(show["url"], limit), show, limit)
                if not rows:
                    raise RuntimeError("ไม่พบไฟล์เสียง")
                break
            except Exception as exc:          # รายการเดียวพัง ไม่ให้ล้มทั้งชุด
                err = exc
                time.sleep(2 * attempt)
        if not rows:
            bad.append({"name": show["name"], "error": str(err)[:200]})
            rows = [dict(r, cat=show["cat"]) for r in old if r["show"] == show["name"]]
        print("ok  " if not bad or bad[-1]["name"] != show["name"] else "FAIL", show["name"], len(rows), err or "")
        items += rows
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "failed": bad, "items": items}, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
