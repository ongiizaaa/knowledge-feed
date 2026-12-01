#!/usr/bin/env python3
"""ตัวดึงข้อมูลของ Knowledge Feed

อ่านรายการแหล่งที่ติดตามจาก sources.json แล้วดึงรายการใหม่จาก
  - YouTube (ผ่าน RSS ของช่อง ไม่ต้องใช้ API key)
  - RSS / Atom ของบล็อกและแหล่ง research
  - เพจ Facebook สาธารณะ (ผ่าน Apify ต้องตั้งค่า APIFY_TOKEN และมีค่าใช้จ่ายต่อโพสต์)
รวมกับของเดิมใน data/feed.json แล้วเขียนทับไฟล์เดิม

ใช้เฉพาะ standard library ของ Python จึงไม่ต้องติดตั้งอะไรเพิ่ม
รัน:  python3 fetch.py
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCES_FILE = ROOT / "sources.json"
OUT_FILE = ROOT / "data" / "feed.json"

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
MAX_BYTES = 5 * 1024 * 1024
CHANNEL_ID = r"UC[\w-]{22}"
YT_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={}"

ATOM = "{http://www.w3.org/2005/Atom}"
YT = "{http://www.youtube.com/xml/schemas/2015}"
MEDIA = "{http://search.yahoo.com/mrss/}"


# ---------------------------------------------------------------- helpers

def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_get(url, tries=3):
    """ดึง URL คืนค่าเป็น bytes ลองซ้ำเมื่อพลาด"""
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept-Language": "en-US,en;q=0.8,th;q=0.6",
                "Cookie": "SOCS=CAI; CONSENT=YES+1",
            })
            with urllib.request.urlopen(req, timeout=25) as resp:
                return resp.read(MAX_BYTES)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"ดึงไม่ได้: {last}")


def to_iso(value):
    """แปลงวันที่จาก Atom (ISO 8601) หรือ RSS (RFC 822) เป็น ISO แบบ UTC"""
    if not value:
        return None
    value = value.strip()
    dt = None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(raw, limit=260):
    """ตัดแท็ก HTML ออก เหลือข้อความสั้น ๆ"""
    if not raw:
        return ""
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
    return text


def safe_url(url):
    url = (url or "").strip()
    return url if re.match(r"^https?://", url, re.I) else ""


def local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def child_text(el, *names):
    for child in el:
        if local(child.tag) in names and (child.text or "").strip():
            return child.text.strip()
    return ""


def short_hash(text, n=12):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


# ---------------------------------------------------------------- YouTube

def resolve_channel_id(url):
    """หา channel ID จากลิงก์ช่อง เช่น https://www.youtube.com/@handle"""
    direct = re.search(rf"/channel/({CHANNEL_ID})", url)
    if direct:
        return direct.group(1)
    if not re.match(r"^https?://", url):
        url = "https://www.youtube.com/" + url.lstrip("/")
    page = http_get(url).decode("utf-8", "replace")
    patterns = [
        rf'<link rel="canonical" href="https://www\.youtube\.com/channel/({CHANNEL_ID})"',
        rf'feeds/videos\.xml\?channel_id=({CHANNEL_ID})',
        rf'"externalId":"({CHANNEL_ID})"',
        rf'<meta itemprop="(?:identifier|channelId)" content="({CHANNEL_ID})"',
        rf'"channelId":"({CHANNEL_ID})"',
    ]
    for pattern in patterns:
        found = re.search(pattern, page)
        if found:
            return found.group(1)
    raise RuntimeError("หา channel ID จากลิงก์นี้ไม่เจอ")


def parse_youtube(xml_bytes):
    root = ET.fromstring(xml_bytes)
    feed_title = (root.findtext(f"{ATOM}title") or "").strip()
    items = []
    for entry in root.findall(f"{ATOM}entry"):
        vid = (entry.findtext(f"{YT}videoId") or "").strip()
        if not re.fullmatch(r"[\w-]{6,20}", vid):
            continue
        link = ""
        for ln in entry.findall(f"{ATOM}link"):
            if ln.get("rel", "alternate") == "alternate":
                link = ln.get("href", "")
                break
        link = safe_url(link) or f"https://www.youtube.com/watch?v={vid}"
        group = entry.find(f"{MEDIA}group")
        summary, views = "", None
        if group is not None:
            summary = clean_text(group.findtext(f"{MEDIA}description") or "", 200)
            stats = group.find(f"{MEDIA}community/{MEDIA}statistics")
            if stats is not None and (stats.get("views") or "").isdigit():
                views = int(stats.get("views"))
        items.append({
            "id": f"yt:{vid}",
            "title": (entry.findtext(f"{ATOM}title") or "").strip(),
            "url": link,
            "published": to_iso(entry.findtext(f"{ATOM}published")),
            "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
            "summary": summary,
            "is_short": "/shorts/" in link,
            "views": views,
        })
    return feed_title, items


def fetch_youtube(src):
    channel_id = src.get("channel_id") or resolve_channel_id(src["url"])
    try:
        xml_bytes = http_get(YT_FEED.format(channel_id))
    except RuntimeError:
        # channel_id ที่จดไว้อาจผิด ลองหาใหม่จากลิงก์ช่องอีกรอบ
        fresh = resolve_channel_id(src["url"])
        if fresh == channel_id:
            raise
        channel_id = fresh
        xml_bytes = http_get(YT_FEED.format(channel_id))
    title, items = parse_youtube(xml_bytes)
    return title, items, {"channel_id": channel_id}


# ---------------------------------------------------------------- RSS / Atom

def first_image(el, summary_html):
    for child in el.iter():
        name = local(child.tag)
        url = child.get("url") or child.get("href") or ""
        kind = (child.get("type") or "") + (child.get("medium") or "")
        if name == "thumbnail" and url:
            return safe_url(url)
        if name in ("content", "enclosure", "link") and url and "image" in kind:
            return safe_url(url)
    found = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', summary_html or "", re.I)
    return safe_url(html.unescape(found.group(1))) if found else ""


def parse_generic(xml_bytes, feed_url):
    root = ET.fromstring(xml_bytes)
    root_name = local(root.tag)
    if root_name == "feed":                      # Atom
        entries = [e for e in root if local(e.tag) == "entry"]
        feed_title = child_text(root, "title")
    else:                                         # RSS 2.0 หรือ RDF
        channel = next((c for c in root if local(c.tag) == "channel"), root)
        feed_title = child_text(channel, "title")
        entries = [e for e in root.iter() if local(e.tag) == "item"]

    items = []
    for entry in entries:
        link = child_text(entry, "link")
        if not link:
            for child in entry:
                if local(child.tag) == "link" and child.get("href") \
                        and child.get("rel", "alternate") == "alternate":
                    link = child.get("href")
                    break
        link = safe_url(link)
        guid = child_text(entry, "guid", "id") or link
        title = clean_text(child_text(entry, "title"), 300)
        if not link or not title:
            continue
        raw_summary = child_text(entry, "encoded", "description", "summary", "content")
        items.append({
            "id": "rss:" + short_hash(feed_url + "|" + guid, 16),
            "title": title,
            "url": link,
            "published": to_iso(child_text(entry, "pubDate", "published", "updated", "date")),
            "thumb": first_image(entry, raw_summary),
            "summary": clean_text(raw_summary),
            "is_short": False,
            "views": None,
        })
    return feed_title, items


def fetch_generic(src):
    title, items = parse_generic(http_get(src["url"]), src["url"])
    return title, items, {}


# ---------------------------------------------------------------- Facebook (Apify)

APIFY_ACTOR = "apify~facebook-posts-scraper"
APIFY_RUN = "https://api.apify.com/v2/acts/{}/run-sync-get-dataset-items?{}"
FB_PRICE_PER_POST = 0.005      # ราคาแพ็กเกจฟรีของ Apify ใช้คำนวณเพดานค่าใช้จ่ายต่อรอบ


def fb_key(url):
    """ย่อ URL เพจให้เหลือชื่อเพจ เพื่อจับคู่โพสต์กับแหล่งที่ติดตาม"""
    parts = urllib.parse.urlsplit((url or "").strip())
    query = urllib.parse.parse_qs(parts.query)
    if query.get("id"):
        return query["id"][0]
    segs = [seg for seg in parts.path.split("/") if seg]
    if segs[:1] == ["people"] and len(segs) >= 3:      # /people/ชื่อ/1000...
        return segs[2]
    if segs[:1] == ["p"] and len(segs) >= 2:           # /p/ชื่อ-1000.../
        return segs[1].rsplit("-", 1)[-1].lower()
    return urllib.parse.unquote(segs[0]).lower() if segs else ""


def apify_run(payload, max_items, max_charge):
    """สั่งรัน Actor หนึ่งครั้งแล้วรอผล ไม่ลองซ้ำเอง เพื่อไม่ให้เสียเงินซ้ำ"""
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("ยังไม่ได้ตั้งค่า APIFY_TOKEN ใน GitHub Secrets")
    query = urllib.parse.urlencode({
        "timeout": 280, "maxItems": max_items, "maxTotalChargeUsd": f"{max_charge:.2f}", "format": "json"})
    req = urllib.request.Request(
        APIFY_RUN.format(APIFY_ACTOR, query), data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=320) as resp:
            data = json.loads(resp.read(MAX_BYTES * 4).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", "replace")
        raise RuntimeError(f"Apify ตอบ {exc.code}: {clean_text(detail, 140)}")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"เรียก Apify ไม่สำเร็จ: {exc}")
    if not isinstance(data, list):
        raise RuntimeError("Apify ส่งข้อมูลกลับมาในรูปแบบที่ไม่รู้จัก")
    return data


def parse_facebook_post(post):
    """แปลงโพสต์หนึ่งรายการจาก Apify เป็นรายการในฟีด คืน None ถ้าใช้ไม่ได้"""
    if not isinstance(post, dict):
        return None
    url = safe_url(post.get("url"))
    post_id = str(post.get("postId") or "").strip()
    if not url or not (post_id or url):
        return None
    text = clean_text(post.get("text") or "", 2000)
    preview = clean_text(post.get("previewTitle") or "", 200)
    body = text or preview
    if len(body) > 120:
        title = body[:120].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
        summary = clean_text(body[len(title) - 1:], 220)
    else:
        title, summary = body, (preview if text and preview else "")
    if not title:
        title = "โพสต์วิดีโอ" if post.get("isVideo") else "โพสต์รูปภาพ"
    published = to_iso(post.get("time"))
    if not published and isinstance(post.get("timestamp"), (int, float)):
        published = datetime.fromtimestamp(post["timestamp"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    thumb = ""
    for media in post.get("media") or []:
        if isinstance(media, dict) and safe_url(media.get("thumbnail")):
            thumb = safe_url(media["thumbnail"])
            break
    likes = post.get("likes")
    return {
        "id": "fb:" + (post_id if re.fullmatch(r"[\w.-]{3,80}", post_id) else short_hash(url, 16)),
        "title": title,
        "url": url,
        "published": published,
        "thumb": thumb,
        "summary": summary,
        "is_short": False,
        "views": None,
        "likes": int(likes) if isinstance(likes, (int, float)) else None,
        "is_video": bool(post.get("isVideo")),
    }


def fetch_facebook_batch(sources, per_page):
    """ดึงทุกเพจในการรันครั้งเดียว คืน dict: key ของเพจ -> รายการโพสต์ (หรือ Exception)"""
    keys = [fb_key(src["url"]) for src in sources]
    try:
        budget = len(sources) * per_page
        posts = apify_run(
            {"startUrls": [{"url": src["url"]} for src in sources], "resultsLimit": per_page, "captionText": False},
            max_items=budget, max_charge=max(0.05, budget * FB_PRICE_PER_POST * 1.5 + 0.01))
    except RuntimeError as exc:
        return {key: exc for key in keys}
    grouped = {key: [] for key in keys}
    for post in posts:
        item = parse_facebook_post(post)
        if not item:
            continue
        key = fb_key(post.get("facebookUrl") or "")
        if key not in grouped and len(keys) == 1:
            key = keys[0]
        if key in grouped and len(grouped[key]) < per_page:
            grouped[key].append(item)
    return {key: rows if rows else RuntimeError("ไม่ได้โพสต์กลับมาเลย เพจอาจไม่เปิดสาธารณะหรือลิงก์ไม่ถูก")
            for key, rows in grouped.items()}


def hours_since(iso):
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return 1e9
    return (datetime.now(timezone.utc) - then).total_seconds() / 3600


# ---------------------------------------------------------------- main

def source_id(src):
    kind = src.get("type", "rss")
    return f"{kind}-{short_hash(src['url'].strip().lower().rstrip('/'), 10)}"


def main():
    config = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    settings = config.get("settings", {})
    per_source = int(settings.get("max_items_per_source", 60))
    max_age = int(settings.get("max_age_days", 365))

    try:
        old = json.loads(OUT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old.get("sample"):          # ทิ้งข้อมูลตัวอย่างเมื่อรันจริงครั้งแรก
        old = {}
    old_items = {it["id"]: it for it in old.get("items", [])}
    old_status = {s["id"]: s for s in old.get("sources", [])}

    stamp = now_iso()
    merged, status, ok_count, tried = {}, [], 0, 0

    # Facebook เสียเงินต่อโพสต์ จึงดึงเฉพาะเพจที่ถึงรอบ และรวมทุกเพจไว้ในการรันครั้งเดียว
    fb_every = float(settings.get("facebook_every_hours", 20))
    fb_per_page = max(1, int(settings.get("facebook_posts_per_page", 3)))
    fb_due = [src for src in config.get("sources", [])
              if src.get("type") == "facebook" and src.get("enabled", True)
              and hours_since(old_status.get(source_id(src), {}).get("last_ok")) >= fb_every]
    fb_results = fetch_facebook_batch(fb_due, fb_per_page) if fb_due else {}
    fb_due_ids = {source_id(src) for src in fb_due}

    for src in config.get("sources", []):
        sid = source_id(src)
        kind = src.get("type", "rss")
        prev = old_status.get(sid, {})
        entry = {
            "id": sid,
            "type": kind,
            "name": src.get("name") or prev.get("name") or src["url"],
            "url": src["url"],
            "enabled": src.get("enabled", True),
            "ok": prev.get("ok", None),
            "error": "",
            "last_checked": prev.get("last_checked"),
            "last_ok": prev.get("last_ok"),
        }
        kept = {i: it for i, it in old_items.items() if it.get("source_id") == sid}

        if entry["enabled"] and kind == "facebook" and sid not in fb_due_ids:
            pass                                          # ยังไม่ถึงรอบ ใช้ข้อมูลเดิมไปก่อน
        elif entry["enabled"]:
            tried += 1
            try:
                if kind == "facebook":
                    result = fb_results.get(fb_key(src["url"]))
                    if not isinstance(result, list):
                        raise result or RuntimeError("ไม่พบผลลัพธ์ของเพจนี้")
                    feed_title, items, extra = "", result, {}
                else:
                    fetcher = fetch_youtube if kind == "youtube" else fetch_generic
                    feed_title, items, extra = fetcher(src)
                if not src.get("name") and feed_title:
                    entry["name"] = feed_title
                entry.update(extra)
                for it in items:
                    before = kept.get(it["id"], {})
                    it["source_id"] = sid
                    it["type"] = kind
                    it["first_seen"] = before.get("first_seen", stamp)
                    it["published"] = it["published"] or before.get("published") or it["first_seen"]
                    kept[it["id"]] = it
                entry.update(ok=True, last_ok=stamp)
                ok_count += 1
                print(f"  ok   {entry['name']}: {len(items)} รายการ")
            except Exception as exc:                      # แหล่งเดียวพัง ไม่ให้ล้มทั้งชุด
                entry.update(ok=False, error=str(exc)[:200])
                print(f"  FAIL {entry['name']}: {exc}", file=sys.stderr)
            entry["last_checked"] = stamp

        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = sorted(kept.values(), key=lambda it: it["published"], reverse=True)
        rows = [it for it in rows if it["published"] >= cutoff][:per_source]
        entry["count"] = len(rows)
        entry["latest_title"] = rows[0]["title"] if rows else ""
        entry["latest_at"] = rows[0]["published"] if rows else None
        status.append(entry)
        if entry["enabled"]:
            for it in rows:
                merged[it["id"]] = it

    items = sorted(merged.values(), key=lambda it: it["published"], reverse=True)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(
        {"generated_at": stamp, "sources": status, "items": items},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"เขียน {OUT_FILE.name}: {len(items)} รายการ จาก {ok_count}/{tried} แหล่ง")
    return 1 if tried and ok_count == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
