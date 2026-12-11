#!/usr/bin/env python3
"""
Kirim ringkasan harian ke channel atau grup Telegram lewat bot.

Butuh dua secret di repo GitHub (Settings -> Secrets and variables -> Actions):
  TELEGRAM_BOT_TOKEN   token dari @BotFather
  TELEGRAM_CHAT_ID     ID channel/grup, misalnya @namachannel atau -1001234567890

Pesan hanya dikirim sekali sehari, pada run yang jatuh di jam
TELEGRAM_HOUR_UTC (bawaan 0 UTC = sekitar 07.00 WIB), kecuali FORCE_TELEGRAM=1.
"""

import html
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "site", "data.json")


def fmt(n):
    return f"{n or 0:,}".replace(",", ".")


def build_message(d, site_url):
    s, a = d["summary"], d["actions"]
    e = html.escape
    lines = [
        "🤖 <b>Ringkasan otomatis 24 jam OSM Indonesia</b>",
        "",
        f"👥 {fmt(s['contributors'])} kontributor · {fmt(s['changesets'])} changeset",
        f"➕ {fmt(a['create']['total'])} dibuat · ✏️ {fmt(a['modify']['total'])} diubah · 🗑 {fmt(a['delete']['total'])} dihapus",
        f"🌱 {fmt(d['new_mappers']['count'])} new mapper",
    ]
    if d.get("top_provinces"):
        top = ", ".join(e(p["province"]) for p in d["top_provinces"][:3])
        lines.append(f"📍 Provinsi teraktif: {top}")
    if d.get("top_contributors"):
        top = ", ".join(e(u["user"]) for u in d["top_contributors"][:3])
        lines.append(f"🏅 Kontributor teraktif: {top}")
    if d.get("notes"):
        lines.append(f"📝 Catatan peta: {fmt(d['notes']['opened'])} baru, {fmt(d['notes']['closed'])} selesai")
    if d.get("forum"):
        lines.append(f"💬 Topik forum aktif: {fmt(d['forum']['active_topics'])}")
    rv = d.get("review") or {}
    if rv.get("flagged_count"):
        lines.append(f"⚠️ {fmt(rv['flagged_count'])} changeset layak dicek")
    if d.get("new_mappers", {}).get("count"):
        lines += ["", "Ada mapper baru. Yuk sapa mereka lewat halaman statistik 👇"]
    lines += ["", f'<a href="{site_url}">Lihat statistik lengkap</a>']
    return "\n".join(lines)


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("Secret Telegram belum diisi, lewati.")
        return

    hour = int(os.environ.get("TELEGRAM_HOUR_UTC", "0"))
    force = os.environ.get("FORCE_TELEGRAM") == "1"
    now = datetime.now(timezone.utc)
    if not force and now.hour != hour:
        print(f"Bukan jam kirim (sekarang {now.hour} UTC, jadwal {hour} UTC), lewati.")
        return

    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("sample"):
        print("data.json masih data contoh, lewati.")
        return

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    owner, _, name = repo.partition("/")
    site_url = os.environ.get("SITE_URL") or f"https://{owner}.github.io/{name}/"

    body = urllib.parse.urlencode({
        "chat_id": chat,
        "text": build_message(d, site_url),
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print("Terkirim:", json.loads(r.read()).get("ok"))
    except urllib.error.HTTPError as err:
        # jangan cetak URL (berisi token), cukup pesan dari Telegram
        print("Gagal kirim:", err.code, err.read().decode()[:300], file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
