# ฟีดความรู้

ฟีดส่วนตัวที่รวมช่อง YouTube และ RSS ที่ติดตามไว้ในหน้าเดียว

- `sources.json` รายการแหล่งที่ติดตาม (แก้ไฟล์นี้เพื่อเพิ่มหรือลบ)
- `fetch.py` ตัวดึงข้อมูล ใช้ Python ล้วน ไม่ต้องติดตั้งอะไรเพิ่ม
- `data/feed.json` ข้อมูลที่ดึงมา (ระบบเขียนให้เอง ไม่ต้องแก้มือ)
- `index.html` หน้าเว็บ
- `.github/workflows/update.yml` ตั้งเวลาดึงวันละ 2 รอบ (06:07 และ 18:07 เวลาไทย)

## เพิ่มแหล่งใหม่

เพิ่มหนึ่งรายการใน `sources` ของ `sources.json`

```json
{ "type": "youtube",  "url": "https://www.youtube.com/@ชื่อช่อง" }
{ "type": "facebook", "name": "ชื่อเพจ", "url": "https://www.facebook.com/ชื่อเพจ" }
{ "type": "rss",      "name": "ชื่อบล็อก", "url": "https://example.com/feed" }
{ "type": "research", "name": "ชื่อแหล่ง", "url": "https://example.org/rss" }
```

บันทึกแล้วระบบจะดึงข้อมูลรอบใหม่ให้อัตโนมัติ ปิดแหล่งชั่วคราวได้ด้วย `"enabled": false`

## เพจ Facebook

ดึงผ่าน Apify (`apify/facebook-posts-scraper`) ใช้ได้กับเพจสาธารณะเท่านั้น

- ต้องเพิ่ม secret ชื่อ `APIFY_TOKEN` ใน Settings > Secrets and variables > Actions
- มีค่าใช้จ่ายต่อโพสต์ จึงดึงวันละครั้ง เพจละ 3 โพสต์ล่าสุด
- ปรับได้ใน `settings` ของ `sources.json`: `facebook_posts_per_page`, `facebook_every_hours`
