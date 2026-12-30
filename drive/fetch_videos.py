#!/usr/bin/env python3
"""ดึงรายชื่อคลิปจากช่อง YouTube สำหรับหน้า drive/ (ไม่ใช้ API key)
สะสมคลิปเก่าไว้ใน data/videos.json และเก็บของเดิมเมื่อช่องไหนดึงไม่ได้ชั่วคราว"""
import html, json, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from fetch import MAX_BYTES, UA, http_get, parse_youtube

OUT = HERE.parent / "data" / "videos.json"
LOCKED = set()
FEED = "https://www.youtube.com/feeds/videos.xml?"


UNITS = {"วินาที": 0, "ชม.": 1 / 24, "นาที": 0, "ชั่วโมง": 1 / 24, "วัน": 1, "สัปดาห์": 7, "เดือน": 30.4, "ปี": 365,
         "sec": 0, "min": 0, "h": 1 / 24, "d": 1, "w": 7, "mo": 30.4, "y": 365}
AGO = re.compile(r"(\d+)\s*(วินาที|นาที|ชั่วโมง|ชม\.|วัน|สัปดาห์|เดือน|ปี|sec|min|mo|h|d|w|y)[a-z]*\s*(?:ที่ผ่านมา|ที่แล้ว|ago)")


def walk(node):
    if isinstance(node, dict):
        yield node
        node = node.values()
    if isinstance(node, (list, type({}.values()))):
        for child in node:
            yield from walk(child)


def texts(node):
    for d in walk(node):
        for k in ("content", "simpleText", "text", "accessibilityText"):
            if isinstance(d.get(k), str):
                yield d[k].strip()


def ago(strings):
    """แปลง '3 days ago' เป็นวันที่โดยประมาณ"""
    for t in strings:
        m = AGO.search(t)
        if m:
            dt = datetime.now(timezone.utc) - timedelta(days=int(m[1]) * UNITS[m[2]])
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return ""


def length(strings):
    for t in strings:
        if re.fullmatch(r"(\d+:)?\d{1,2}:\d\d", t):
            n = 0
            for part in t.split(":"):
                n = n * 60 + int(part)
            return n
    return 0


def get_page(url, thai):
    """ขอหน้าเว็บเป็นภาษาเดียวกับช่อง YouTube จะได้ไม่แปลชื่อคลิปให้"""
    lang = "th" if thai else "en"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": lang,
                                               "Cookie": f"SOCS=CAI; CONSENT=YES+1; PREF=hl={lang}&gl=TH"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read(MAX_BYTES).decode("utf-8", "replace")


def read_page(url):
    """อ่านรายชื่อคลิปจากหน้าช่องหรือหน้าเพลย์ลิสต์ คืน (channel_id, ชื่อ, คลิป)"""
    page = get_page(url, "hl=th" in url)
    m = re.search(r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S)
    if not m:
        raise RuntimeError("หน้าเว็บไม่มีรายการคลิป")
    data = json.loads(m[1])
    cid = re.search(r'"externalId":"(UC[\w-]{22})"', page)
    name = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    rows = {}
    for d in walk(data):
        if "lockupViewModel" in d:
            v = d["lockupViewModel"]
            if v.get("contentType") != "LOCKUP_CONTENT_TYPE_VIDEO":
                continue
            vid = v.get("contentId", "")
            title = v.get("metadata", {}).get("lockupMetadataViewModel", {}).get("title", {}).get("content", "")
        else:
            v = d.get("videoRenderer") or d.get("playlistVideoRenderer")
            if not v:
                continue
            vid = v.get("videoId", "")
            title = "".join(r.get("text", "") for r in v.get("title", {}).get("runs", []))
        ss = list(texts(v))
        dur = length(ss)
        if vid == "Uga_e9cr2Sk":
            print("DEBUG", ss, json.dumps(v)[:100], re.findall(r"BADGE_[A-Z_]+|THUMBNAIL_OVERLAY_[A-Z_]+", json.dumps(v)))
        if any(t != title and len(t) < 40 and re.search(r"สมาชิก|members", t, re.I) for t in ss):
            LOCKED.add(vid)                                       # คลิปเฉพาะสมาชิกช่อง เล่นในแอปไม่ได้
            continue
        if not rows and not ago(ss):
            print("    ไม่พบวันที่ใน", ss[:14])
        if re.fullmatch(r"[\w-]{11}", vid) and title and dur:       # ไม่มีความยาว = ไลฟ์ที่ยังไม่จบหรือคลิปที่ซ่อน
            rows.setdefault(vid, {"vid": vid, "title": title, "published": ago(ss), "dur": dur})
    return cid and cid[1], html.unescape(name[1]) if name else "", list(rows.values())


def fetch(ch, known):
    cid, title, rows, errs = ch.get("channel_id") or known.get("channel_id"), "", {}, []
    lang = "hl=en" if ch.get("intl") else "hl=th&gl=TH"          # ได้ชื่อคลิปตามต้นฉบับ ไม่ใช่คำแปล
    pages = [ch["url"] + "/videos?" + lang]
    if ch.get("playlist_id"):
        pages.insert(0, "https://www.youtube.com/playlist?hl=th&gl=TH&list=" + ch["playlist_id"])
    for n, url in enumerate(pages):
        try:
            c, t, got = read_page(url)
            special = "/playlist?" in url
            if not special:
                cid, title = cid or c, t
            for r in got:
                if special or not ch.get("match") or ch["match"] in r["title"]:
                    rows.setdefault(r["vid"], r)
        except Exception as exc:
            errs.append(f"page: {exc}")
    if cid:                                             # RSS มีวันที่แน่นอน ใช้เติมและสำรอง
        for q in ("playlist_id=UULF" + cid[2:], "channel_id=" + cid):
            try:
                t, got = parse_youtube(http_get(FEED + q, tries=1))
            except Exception as exc:
                errs.append(f"rss: {exc}")
                continue
            if "channel_id" in q and not title:
                title = t
            for r in got:
                vid = r["id"][3:]
                if vid in rows:
                    rows[vid]["published"] = r["published"] or rows[vid]["published"]
                elif not r["is_short"] and "#shorts" not in r["title"].lower() and (q[0] == "p" or not rows) \
                        and (not ch.get("match") or ch["match"] in r["title"]):
                    rows[vid] = {"vid": vid, "title": r["title"], "published": r["published"] or "", "dur": 0}
            break
    if not rows:
        raise RuntimeError("; ".join(errs) or "ไม่พบคลิป")
    return cid, title, list(rows.values()), errs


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
    for rnd in range(2):                       # YouTube ตอบ 503 เป็นพัก ๆ จึงวนซ้ำเฉพาะช่องที่พลาด
        failed = []
        for ch in todo:
            k = known.get(ch["url"], {})
            entry = {"url": ch["url"], "cat": ch["cat"], "weight": ch.get("weight", 1),
                     "intl": ch.get("intl", False), "channel_id": k.get("channel_id", ""),
                     "name": ch.get("name") or k.get("name") or ch["url"].rsplit("@", 1)[-1], "ok": False, "error": ""}
            rows = {i["vid"]: i for i in old.get("items", []) if i["ch"] == ch["url"]}
            try:
                cid, title, got, errs = fetch(ch, k)
                entry.update(ok=True, channel_id=cid or "", error="; ".join(errs)[:160])
                if title and not ch.get("name"):
                    entry["name"] = title.removesuffix(" - YouTube")
                for r in got:
                    if 0 < r["dur"] < 180 or "teaser" in r["title"].lower():   # ตัดทีเซอร์และสปอตสั้น ๆ
                        rows.pop(r["vid"], None)
                        continue
                    was = rows.get(r["vid"], {})
                    if was.get("published") and r["published"][:10] != was["published"][:10] and not r["dur"] == 0:
                        r["published"] = was["published"]          # วันที่เดิมละเอียดกว่าค่าประมาณ
                    r["published"] = r["published"] or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    r["dur"] = r["dur"] or was.get("dur", 0)
                    rows[r["vid"]] = dict(r, ch=ch["url"])
            except Exception as exc:
                entry["error"] = str(exc)[:160]
                failed.append(ch)
            if ch.get("match"):
                rows = {v: r for v, r in rows.items() if ch.get("playlist_id") or ch["match"] in r["title"]}
            rows = {v: r for v, r in rows.items() if v not in LOCKED}
            for r in rows.values():
                r.setdefault("dur", 0)
            items[ch["url"]] = sorted(rows.values(), key=lambda r: r["published"], reverse=True)[:limit]
            status[ch["url"]] = entry
        todo = failed
        if not todo:
            break
        time.sleep(20)
    for e in status.values():
        print("ok  " if e["ok"] else "FAIL", e["name"], len(items[e["url"]]), e["error"])
    print("คลิปเฉพาะสมาชิกที่ตัดออก", len(LOCKED))
    OUT.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "channels": [status[c["url"]] for c in conf["channels"]],
                               "items": [i for c in conf["channels"] for i in items[c["url"]]]},
                              ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
