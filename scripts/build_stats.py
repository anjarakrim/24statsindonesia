#!/usr/bin/env python3
"""
24hoursosmstatsindonesia - pengolah data
========================================
Dijalankan oleh GitHub Actions setiap jam. Mengambil data OSM 24 jam terakhir
untuk Indonesia dan menulis site/data.json yang dibaca oleh website.

Sumber data:
  1. OSM API 0.6 /changesets      -> changeset di Indonesia (user, provinsi,
                                     jumlah perubahan, diskusi)
  2. OSM API 0.6 /users           -> tanggal akun dibuat (new mapper)
  3. Replikasi per jam planet.osm -> create / modify / delete dan tag
  4. Osmose                       -> issue / warning yang terdeteksi
  5. geoBoundaries IDN ADM1       -> batas provinsi (diunduh sekali, di-cache)

Hanya memakai pustaka standar Python, tidak perlu pip install.
"""

import gzip
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# Pengaturan
# ---------------------------------------------------------------------------

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "cache")
HOURS_DIR = os.path.join(CACHE, "hours")
OUT = os.path.join(ROOT, "site", "data.json")
PROVINCES_FILE = os.path.join(CACHE, "provinces.geojson")

OSM_API = "https://api.openstreetmap.org/api/0.6"
REPL_HOUR = "https://planet.openstreetmap.org/replication/hour"
OSMOSE = "https://osmose.openstreetmap.fr/en/issues/open.json"
GEOBOUNDARIES_API = "https://www.geoboundaries.org/api/current/gbOpen/IDN/ADM1/"

# Forum OSM (Discourse)
FORUM = "https://community.openstreetmap.org"
FORUM_CATEGORY = "communities/id/58"      # kategori Communities > Indonesia
FORUM_SEARCH_TERMS = ["indonesia"]        # dicari juga di kategori lain

# Kotak kasar Indonesia (min_lon, min_lat, max_lon, max_lat)
INDONESIA_BBOX = (94.7, -11.2, 141.1, 6.3)

# Changeset dengan bbox lebih lebar dari ini (derajat) dianggap bukan edit
# lokal (misalnya edit massal lintas negara) dan dilewati.
MAX_CHANGESET_SPAN_DEG = 5.0

# Akun yang dibuat dalam N hari terakhir dihitung sebagai "new mapper".
NEW_MAPPER_DAYS = 30

# Untuk tag kunci ini kita simpan juga nilainya (highway=residential, dst).
VALUE_KEYS = {
    "highway", "building", "amenity", "landuse", "natural", "shop", "leisure",
    "waterway", "place", "railway", "tourism", "man_made", "power", "barrier",
    "surface", "office", "healthcare", "religion", "boundary", "water",
}

USER_AGENT = os.environ.get(
    "OSM_USER_AGENT",
    "24hoursosmstatsindonesia/1.0 (+https://github.com/)",
)

NOW = datetime.now(timezone.utc).replace(microsecond=0)
START = NOW - timedelta(hours=24)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def http_get(url, timeout=120, retries=3):
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  ! {url} percobaan {attempt}: {e}", file=sys.stderr)
            time.sleep(5 * attempt)
    raise last


def get_json(url, **kw):
    return json.loads(http_get(url, **kw))


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Batas provinsi + point in polygon
# ---------------------------------------------------------------------------

def load_provinces():
    if not os.path.exists(PROVINCES_FILE):
        print("Mengunduh batas provinsi dari geoBoundaries ...")
        meta = get_json(GEOBOUNDARIES_API)
        url = meta.get("simplifiedGeometryGeoJSON") or meta["gjDownloadURL"]
        data = http_get(url, timeout=300)
        os.makedirs(CACHE, exist_ok=True)
        with open(PROVINCES_FILE, "wb") as f:
            f.write(data)
    with open(PROVINCES_FILE, encoding="utf-8") as f:
        gj = json.load(f)

    provinces = []
    for feat in gj["features"]:
        props = feat.get("properties", {})
        name = props.get("shapeName") or props.get("name") or "?"
        geom = feat["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        xs = [p[0] for poly in polys for p in poly[0]]
        ys = [p[1] for poly in polys for p in poly[0]]
        provinces.append({
            "name": name,
            "polys": polys,
            "bbox": (min(xs), min(ys), max(xs), max(ys)),
        })
    print(f"  {len(provinces)} provinsi dimuat")
    return provinces


def _in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def province_of(lon, lat, provinces):
    for p in provinces:
        b = p["bbox"]
        if not (b[0] <= lon <= b[2] and b[1] <= lat <= b[3]):
            continue
        for poly in p["polys"]:
            if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                return p["name"]
    return None


# ---------------------------------------------------------------------------
# 1. Changeset di Indonesia (OSM API)
# ---------------------------------------------------------------------------

def fetch_changesets():
    """Semua changeset yang bbox-nya menyentuh kotak Indonesia, 24 jam terakhir."""
    bbox = ",".join(str(v) for v in INDONESIA_BBOX)
    found = {}

    # a) changeset yang sudah ditutup dalam jendela waktu, dipaging mundur
    upper = NOW
    for _ in range(200):  # batas aman
        url = (f"{OSM_API}/changesets.json?bbox={bbox}&closed=true"
               f"&time={iso(START)},{iso(upper)}&limit=100")
        batch = get_json(url).get("changesets", [])
        new = 0
        for cs in batch:
            if cs["id"] not in found:
                found[cs["id"]] = cs
                new += 1
        if len(batch) < 100 or new == 0:
            break
        oldest = min(parse_time(cs["created_at"]) for cs in batch)
        if oldest <= START:
            break
        upper = oldest
        time.sleep(1)

    # b) changeset yang masih terbuka
    url = f"{OSM_API}/changesets.json?bbox={bbox}&open=true&limit=100"
    for cs in get_json(url).get("changesets", []):
        found.setdefault(cs["id"], cs)

    print(f"  {len(found)} changeset menyentuh kotak Indonesia")
    return list(found.values())


def assign_provinces(changesets, provinces):
    result = []
    for cs in changesets:
        if "min_lon" not in cs:
            continue
        span = max(cs["max_lon"] - cs["min_lon"], cs["max_lat"] - cs["min_lat"])
        if span > MAX_CHANGESET_SPAN_DEG:
            continue
        lon = (cs["min_lon"] + cs["max_lon"]) / 2
        lat = (cs["min_lat"] + cs["max_lat"]) / 2
        prov = province_of(lon, lat, provinces)
        if prov:
            cs["province"] = prov
            result.append(cs)
    print(f"  {len(result)} changeset berpusat di provinsi Indonesia")
    return result


# ---------------------------------------------------------------------------
# 2. New mapper (OSM API /users)
# ---------------------------------------------------------------------------

def fetch_users(uids):
    users = {}
    uids = list(uids)
    for i in range(0, len(uids), 100):
        chunk = ",".join(str(u) for u in uids[i:i + 100])
        try:
            data = get_json(f"{OSM_API}/users.json?users={chunk}")
        except Exception as e:  # noqa: BLE001
            print(f"  ! gagal ambil user: {e}", file=sys.stderr)
            continue
        for item in data.get("users", []):
            u = item["user"]
            users[u["id"]] = {
                "name": u.get("display_name"),
                "account_created": u.get("account_created"),
                "changesets_total": (u.get("changesets") or {}).get("count"),
            }
        time.sleep(1)
    return users


# ---------------------------------------------------------------------------
# 3. Create / modify / delete + tag (replikasi per jam)
# ---------------------------------------------------------------------------

def seq_path(seq):
    s = f"{seq:09d}"
    return f"{s[0:3]}/{s[3:6]}/{s[6:9]}"


def current_hour_seq():
    txt = http_get(f"{REPL_HOUR}/state.txt").decode()
    for line in txt.splitlines():
        if line.startswith("sequenceNumber="):
            return int(line.split("=")[1])
    raise RuntimeError("sequenceNumber tidak ditemukan")


def summarize_diff(raw_gz, candidate_ids):
    """Ringkasan per changeset dari satu file .osc.gz, hanya untuk kandidat."""
    per_cs = defaultdict(lambda: {"create": Counter(), "modify": Counter(),
                                  "delete": Counter(), "tags": Counter(),
                                  "first": None, "last": None})
    action = None
    stream = gzip.GzipFile(fileobj=io.BytesIO(raw_gz))
    for event, el in ET.iterparse(stream, events=("start", "end")):
        tag = el.tag
        if event == "start":
            if tag in ("create", "modify", "delete"):
                action = tag
            continue
        if tag in ("node", "way", "relation"):
            cs_id = int(el.get("changeset", "0"))
            if cs_id in candidate_ids and action:
                s = per_cs[cs_id]
                s[action][tag] += 1
                ts = el.get("timestamp")
                if ts:
                    s["first"] = min(s["first"] or ts, ts)
                    s["last"] = max(s["last"] or ts, ts)
                if action != "delete":
                    for t in el.findall("tag"):
                        k = t.get("k")
                        if k in VALUE_KEYS:
                            s["tags"][f"{k}={t.get('v')}"] += 1
                        else:
                            s["tags"][k] += 1
            el.clear()
        elif tag in ("create", "modify", "delete"):
            action = None
            el.clear()
    # Counter -> dict agar bisa disimpan JSON
    return {str(k): {a: dict(v[a]) for a in ("create", "modify", "delete", "tags")}
            | {"first": v["first"], "last": v["last"]}
            for k, v in per_cs.items()}


def load_hour_summaries(candidate_ids):
    os.makedirs(HOURS_DIR, exist_ok=True)
    latest = current_hour_seq()
    seqs = range(latest - 24, latest + 1)  # 25 jam agar tepi jendela tertutup
    summaries = []
    for seq in seqs:
        path = os.path.join(HOURS_DIR, f"{seq}.json")
        if os.path.exists(path):
            with open(path) as f:
                summaries.append(json.load(f))
            continue
        print(f"  memproses diff jam #{seq} ...")
        raw = http_get(f"{REPL_HOUR}/{seq_path(seq)}.osc.gz", timeout=600)
        summ = summarize_diff(raw, candidate_ids)
        with open(path, "w") as f:
            json.dump(summ, f)
        summaries.append(summ)
        time.sleep(1)
    # buang cache lama
    for name in os.listdir(HOURS_DIR):
        try:
            if int(name.split(".")[0]) < latest - 30:
                os.remove(os.path.join(HOURS_DIR, name))
        except ValueError:
            pass
    return summaries


# ---------------------------------------------------------------------------
# 4. Osmose
# ---------------------------------------------------------------------------

LEVEL_NAME = {1: "major", 2: "normal", 3: "minor"}


def fetch_osmose():
    current = {}
    for level in (1, 2, 3):
        q = urllib.parse.urlencode({"country": "indonesia*", "item": "xxxx", "level": level})
        try:
            data = get_json(f"{OSMOSE}?{q}", timeout=300)
        except Exception as e:  # noqa: BLE001
            print(f"  ! Osmose level {level} gagal: {e}", file=sys.stderr)
            continue
        for g in data.get("errors_groups", []):
            key = f"{g['item']}/{g['class']}"
            row = current.setdefault(key, {
                "item": g["item"], "class": g["class"], "title": g.get("title"),
                "menu": g.get("menu"), "level": LEVEL_NAME[level], "count": 0,
            })
            row["count"] += g.get("count", 0)
        time.sleep(2)

    # Bandingkan dengan snapshot sekitar 24 jam lalu untuk melihat yang baru.
    snap_path = os.path.join(CACHE, "osmose_snapshots.json")
    snaps = []
    if os.path.exists(snap_path):
        with open(snap_path) as f:
            snaps = json.load(f)
    counts_now = {k: v["count"] for k, v in current.items()}
    snaps.append({"time": iso(NOW), "counts": counts_now})
    snaps = [s for s in snaps if parse_time(s["time"]) > NOW - timedelta(hours=30)]
    with open(snap_path, "w") as f:
        json.dump(snaps, f)

    # snapshot tertua yang usianya >= 20 jam dipakai sebagai pembanding
    base = next((s for s in snaps if parse_time(s["time"]) <= NOW - timedelta(hours=20)), None)
    for k, v in current.items():
        v["change_24h"] = (v["count"] - base["counts"].get(k, 0)) if base else None

    rows = list(current.values())
    return {
        "compared_with": base["time"] if base else None,
        "top_open": sorted(rows, key=lambda r: -r["count"])[:10],
        "top_new": sorted([r for r in rows if (r["change_24h"] or 0) > 0],
                          key=lambda r: -r["change_24h"])[:10],
        "total_open": sum(counts_now.values()),
    }


# ---------------------------------------------------------------------------
# 5. Forum OSM (community.openstreetmap.org, Discourse)
# ---------------------------------------------------------------------------

def _forum_topic(t, source):
    return {
        "id": t["id"],
        "title": t.get("title") or t.get("fancy_title"),
        "url": f"{FORUM}/t/{t.get('slug', 'topic')}/{t['id']}",
        "created_at": t.get("created_at"),
        "last_posted_at": t.get("last_posted_at") or t.get("bumped_at"),
        "posts_count": t.get("posts_count"),
        "views": t.get("views"),
        "last_poster": t.get("last_poster_username"),
        "source": source,
    }


def fetch_forum():
    topics = {}

    # a) Topik di kategori Indonesia yang ada aktivitas dalam 24 jam
    for page in range(5):
        data = get_json(f"{FORUM}/c/{FORUM_CATEGORY}/l/latest.json?page={page}")
        batch = data.get("topic_list", {}).get("topics", [])
        older_seen = False
        for t in batch:
            last = t.get("last_posted_at") or t.get("bumped_at")
            if last and parse_time(last) >= START:
                topics[t["id"]] = _forum_topic(t, "kategori Indonesia")
            elif not t.get("pinned"):
                older_seen = True
        if older_seen or not batch or not data["topic_list"].get("more_topics_url"):
            break
        time.sleep(1)

    # b) Topik di kategori lain yang menyebut Indonesia
    day = (START - timedelta(days=1)).strftime("%Y-%m-%d")
    for term in FORUM_SEARCH_TERMS:
        q = urllib.parse.quote(f"{term} after:{day} order:latest")
        try:
            data = get_json(f"{FORUM}/search.json?q={q}")
        except Exception as e:  # noqa: BLE001
            print(f"  ! pencarian forum '{term}' gagal: {e}", file=sys.stderr)
            continue
        tmap = {t["id"]: t for t in data.get("topics", [])}
        for p in data.get("posts", []):
            if parse_time(p["created_at"]) < START:
                continue
            t = tmap.get(p["topic_id"])
            if t and t["id"] not in topics:
                topics[t["id"]] = _forum_topic(t, "pencarian")
        time.sleep(2)

    rows = sorted(topics.values(), key=lambda r: r["last_posted_at"] or "", reverse=True)
    start_s = iso(START)
    for r in rows:
        r["new"] = bool(r["created_at"] and r["created_at"] >= start_s)
    return {
        "category_url": f"{FORUM}/c/{FORUM_CATEGORY}",
        "active_topics": len(rows),
        "new_topics": sum(r["new"] for r in rows),
        "topics": rows[:15],
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    os.makedirs(CACHE, exist_ok=True)
    print(f"Jendela: {iso(START)} s/d {iso(NOW)}")

    provinces = load_provinces()

    print("1. Changeset ...")
    raw_cs = fetch_changesets()
    candidate_ids = {cs["id"] for cs in raw_cs}
    changesets = assign_provinces(raw_cs, provinces)
    id_cs = {cs["id"]: cs for cs in changesets}

    print("2. User ...")
    uids = {cs["uid"] for cs in changesets if "uid" in cs}
    users = fetch_users(uids)

    print("3. Diff per jam ...")
    summaries = load_hour_summaries(candidate_ids)

    actions = {a: Counter() for a in ("create", "modify", "delete")}
    tags = Counter()
    start_s, now_s = iso(START), iso(NOW)
    for summ in summaries:
        for cs_id, s in summ.items():
            if int(cs_id) not in id_cs:
                continue
            # lewati bagian yang sepenuhnya di luar jendela 24 jam
            if s.get("last") and s["last"] < start_s:
                continue
            for a in actions:
                actions[a].update(s[a])
            tags.update(s["tags"])

    print("4. Osmose ...")
    try:
        osmose = fetch_osmose()
    except Exception as e:  # noqa: BLE001
        print(f"  ! Osmose gagal: {e}", file=sys.stderr)
        osmose = None

    print("5. Forum OSM ...")
    try:
        forum = fetch_forum()
    except Exception as e:  # noqa: BLE001
        print(f"  ! Forum gagal: {e}", file=sys.stderr)
        forum = None

    # --- agregasi ---------------------------------------------------------
    per_user = defaultdict(lambda: {"changes": 0, "changesets": 0})
    per_prov = defaultdict(lambda: {"changes": 0, "changesets": 0, "users": set()})
    discussions = []
    for cs in changesets:
        name = cs.get("user", "?")
        per_user[name]["changes"] += cs.get("changes_count", 0)
        per_user[name]["changesets"] += 1
        per_user[name]["uid"] = cs.get("uid")
        p = per_prov[cs["province"]]
        p["changes"] += cs.get("changes_count", 0)
        p["changesets"] += 1
        p["users"].add(name)
        if cs.get("comments_count", 0) > 0:
            discussions.append({
                "id": cs["id"], "user": name, "province": cs["province"],
                "comments": cs["comments_count"],
                "comment": (cs.get("tags") or {}).get("comment", "")[:140],
            })

    cutoff = NOW - timedelta(days=NEW_MAPPER_DAYS)
    new_mappers = []
    for uid, u in users.items():
        if u.get("account_created") and parse_time(u["account_created"]) >= cutoff:
            new_mappers.append({"name": u["name"], "account_created": u["account_created"],
                                "changesets_total": u["changesets_total"]})

    top_users = sorted(
        ({"user": k, **v} for k, v in per_user.items()),
        key=lambda r: -r["changes"],
    )[:10]
    for r in top_users:
        u = users.get(r.get("uid"), {})
        r["new_mapper"] = any(n["name"] == r["user"] for n in new_mappers)
        r["changesets_total"] = u.get("changesets_total")

    top_prov = sorted(
        ({"province": k, "changes": v["changes"], "changesets": v["changesets"],
          "users": len(v["users"])} for k, v in per_prov.items()),
        key=lambda r: -r["changes"],
    )[:10]

    editors = Counter()
    for cs in changesets:
        ed = (cs.get("tags") or {}).get("created_by", "?").split(" ")[0]
        editors[ed] += 1

    out = {
        "generated_at": iso(NOW),
        "window": {"start": iso(START), "end": iso(NOW)},
        "summary": {
            "changesets": len(changesets),
            "contributors": len(per_user),
            "changes": sum(cs.get("changes_count", 0) for cs in changesets),
        },
        "top_contributors": top_users,
        "top_tags": [{"tag": k, "count": v} for k, v in tags.most_common(15)],
        "osmose": osmose,
        "actions": {
            a: {"total": sum(c.values()), "node": c.get("node", 0),
                "way": c.get("way", 0), "relation": c.get("relation", 0)}
            for a, c in actions.items()
        },
        "top_provinces": top_prov,
        "new_mappers": {
            "definition_days": NEW_MAPPER_DAYS,
            "count": len(new_mappers),
            "list": sorted(new_mappers, key=lambda r: r["account_created"], reverse=True)[:20],
        },
        "discussions": {
            "changesets_with_comments": len(discussions),
            "total_comments": sum(d["comments"] for d in discussions),
            "list": sorted(discussions, key=lambda d: -d["comments"])[:20],
        },
        "top_editors": [{"editor": k, "changesets": v} for k, v in editors.most_common(8)],
        "forum": forum,
    }

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"Selesai -> {OUT}")


if __name__ == "__main__":
    main()
