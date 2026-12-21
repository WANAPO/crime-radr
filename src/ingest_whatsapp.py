import hashlib
import json
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INBOX_DIR = Path.home() / "crime_radr_inbox"
PROCESSED_DIR = INBOX_DIR / "processed"
EVIDENCE_DIR = BASE_DIR / "assets" / "evidence"
DB_PATH = BASE_DIR / "data" / "crime_radr.db"
GEOJSON_PATHS = [
    BASE_DIR / "docs" / "crime_radr_feed.geojson",
    BASE_DIR / "output" / "crime_radr_feed.geojson",
]

KZN_COORDS = {
    "folweni": (-30.0110, 30.8080),
    "mkhomazi": (-30.2036, 30.7939),
    "durban": (-29.8587, 31.0218),
    "ethekwini": (-29.8587, 31.0218),
    "umhlanga": (-29.7277, 31.0821),
    "verulam": (-29.6285, 31.0512),
    "ballito": (-29.5390, 31.2136),
    "tongaat": (-29.5736, 31.1233),
    "umlazi": (-29.9636, 30.8806),
    "pietermaritzburg": (-29.6006, 30.3794),
    "newcastle": (-27.7580, 29.9318),
    "johannesburg": (-26.2041, 28.0473),
    "pretoria": (-25.7479, 28.2293),
    "cape town": (-33.9249, 18.4241),
}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def init_whatsapp_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS whatsapp_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            source TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'whatsapp',
            incident_date TEXT NOT NULL,
            statement_date TEXT,
            court_appearance_date TEXT,
            court_name TEXT,
            province TEXT NOT NULL DEFAULT 'KwaZulu-Natal',
            primary_latitude REAL NOT NULL,
            primary_longitude REAL NOT NULL,
            primary_location_name TEXT NOT NULL,
            secondary_locations_json TEXT NOT NULL DEFAULT '[]',
            units_involved_json TEXT NOT NULL DEFAULT '[]',
            suspect_details TEXT NOT NULL DEFAULT '',
            recovered_items_json TEXT NOT NULL DEFAULT '[]',
            media_contact TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL,
            image_urls_json TEXT NOT NULL DEFAULT '[]',
            tweeted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


NON_KZN = {"johannesburg", "pretoria", "cape town"}

def _detect_coords(text: str):
    lower = text.lower()
    matched_places = []
    for place, (lat, lon) in KZN_COORDS.items():
        if re.search(rf"\b{re.escape(place)}\b", lower):
            matched_places.append((place, lat, lon))

    coord_matches = re.findall(r"(-?\d{1,2}\.\d{3,6})\s*,\s*(-?\d{1,3}\.\d{3,6})", text)
    if coord_matches:
        lat, lon = float(coord_matches[0][0]), float(coord_matches[0][1])
        sec = [
            {"name": p.title(), "latitude": plat, "longitude": plon}
            for p, plat, plon in matched_places
        ]
        return lat, lon, "Coordinate Pin", "KwaZulu-Natal", sec

    if matched_places:
        p0, lat0, lon0 = matched_places[0]
        prov = "South Africa" if p0 in NON_KZN else "KwaZulu-Natal"
        sec = [
            {"name": p.title(), "latitude": plat, "longitude": plon}
            for p, plat, plon in matched_places[1:]
        ]
        return lat0, lon0, p0.title(), prov, sec

    return -29.8587, 31.0218, "KwaZulu-Natal (General)", "KwaZulu-Natal", []


def _extract_field(pattern: str, text: str) -> str:
    m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    if not m:
        return ""
    if m.lastindex:
        return (m.group(1) or "").strip()
    return m.group(0).strip()


def _copy_inbox_images(stem: str) -> list[str]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    saved = []
    if not INBOX_DIR.exists():
        return saved

    candidates = [
        p for p in sorted(INBOX_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS and (
            p.stem.lower().startswith(stem.lower()) or stem.lower().startswith(p.stem.lower())
        )
    ]
    for img_path in candidates[:4]:
        dest_name = f"wa_{stem}_{img_path.name.replace(' ', '_')}"
        dest_path = EVIDENCE_DIR / dest_name
        shutil.copy2(img_path, dest_path)
        saved.append(f"assets/evidence/{dest_name}")
    return saved


def parse_txt_bulletin(txt_path: Path) -> dict:
    raw = txt_path.read_text(encoding="utf-8", errors="replace").strip()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    title = lines[0][:180] if lines else txt_path.stem.replace("_", " ").title()

    lat, lon, loc_name, province, secondary_locs = _detect_coords(raw)
    if "kzn" in raw.lower() or "kwazulu" in raw.lower():
        province = "KwaZulu-Natal"

    date_match = re.search(r"\b(202\d-\d{2}-\d{2})\b", raw)
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    incident_date = date_match.group(1) if date_match else today_str

    court_name = _extract_field(r"(?:court|magistrate'?s court)[:\s\-]+([^\n]+)", raw)
    media_contact = _extract_field(r"(?:contact|colonel|lt col|capt|captain)[:\s\-]*([^\n]+)", raw)

    units = []
    for unit_term in ["Provincial Reaction Team", "K9 Unit", "Metro Police", "Private Security", "Hawks", "SAPS", "SARS"]:
        if re.search(rf"\b{re.escape(unit_term)}\b", raw, re.IGNORECASE):
            units.append(unit_term)

    image_urls = _copy_inbox_images(txt_path.stem)
    fingerprint = hashlib.sha256(f"{title}|{incident_date}|{raw[:500]}".encode("utf-8")).hexdigest()[:24]

    return {
        "fingerprint": fingerprint,
        "title": title,
        "source": "WhatsApp Media Statement (Inbox)",
        "source_type": "whatsapp",
        "incident_date": incident_date,
        "statement_date": today_str,
        "court_appearance_date": "",
        "court_name": court_name,
        "province": province,
        "primary_latitude": lat,
        "primary_longitude": lon,
        "primary_location_name": loc_name,
        "secondary_locations": secondary_locs,
        "units_involved": units,
        "suspect_details": _extract_field(r"((?:suspects?|aged\s+\d+|\d+-year-old)[^.\n]*)", raw) or _extract_field(r"^Suspects?:\s*([^\n]+)", raw),
        "recovered_items": [],
        "media_contact": media_contact,
        "summary": raw[:1200] if raw else title,
        "image_urls": image_urls,
        "tweeted": 0,
    }


def upsert_whatsapp_incident(conn: sqlite3.Connection, item: dict) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO whatsapp_incidents (
            fingerprint, title, source, source_type, incident_date, statement_date,
            court_appearance_date, court_name, province, primary_latitude,
            primary_longitude, primary_location_name, secondary_locations_json,
            units_involved_json, suspect_details, recovered_items_json,
            media_contact, summary, image_urls_json, tweeted, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(fingerprint) DO UPDATE SET
            title = excluded.title,
            summary = excluded.summary,
            image_urls_json = CASE
                WHEN excluded.image_urls_json != '[]' THEN excluded.image_urls_json
                ELSE whatsapp_incidents.image_urls_json
            END
        """,
        (
            item["fingerprint"],
            item["title"],
            item["source"],
            item.get("source_type", "whatsapp"),
            item["incident_date"],
            item.get("statement_date", item["incident_date"]),
            item.get("court_appearance_date", ""),
            item.get("court_name", ""),
            item.get("province", "KwaZulu-Natal"),
            float(item["primary_latitude"]),
            float(item["primary_longitude"]),
            item.get("primary_location_name", "Unspecified"),
            json.dumps(item.get("secondary_locations", [])),
            json.dumps(item.get("units_involved", [])),
            item.get("suspect_details", ""),
            json.dumps(item.get("recovered_items", [])),
            item.get("media_contact", ""),
            item["summary"],
            json.dumps(item.get("image_urls", [])),
            int(item.get("tweeted", 0)),
            now_iso,
        ),
    )
    conn.commit()


def export_geojson(conn: sqlite3.Connection) -> dict:
    cur = conn.execute(
        """
        SELECT id, title, source, source_type, incident_date, province,
               primary_latitude, primary_longitude, primary_location_name,
               secondary_locations_json, units_involved_json, suspect_details,
               recovered_items_json, summary, image_urls_json, tweeted
        FROM whatsapp_incidents
        ORDER BY incident_date DESC, id DESC
        """
    )
    cols = [d[0] for d in cur.description]
    features = []
    for row in cur.fetchall():
        rec = dict(zip(cols, row))
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [rec["primary_longitude"], rec["primary_latitude"]],
                },
                "properties": {
                    "id": rec["id"],
                    "title": rec["title"],
                    "source": rec["source"],
                    "source_type": rec["source_type"],
                    "incident_date": rec["incident_date"],
                    "province": rec["province"],
                    "location": rec["primary_location_name"],
                    "secondary_locations": json.loads(rec["secondary_locations_json"] or "[]"),
                    "units": json.loads(rec["units_involved_json"] or "[]"),
                    "suspects": rec["suspect_details"],
                    "recovered": json.loads(rec["recovered_items_json"] or "[]"),
                    "summary": rec["summary"],
                    "images": json.loads(rec["image_urls_json"] or "[]"),
                    "tweeted": rec["tweeted"],
                },
            }
        )

    payload = {"type": "FeatureCollection", "features": features}
    for out_path in GEOJSON_PATHS:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def process_whatsapp_inbox() -> int:
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    processed_count = 0
    with sqlite3.connect(DB_PATH) as conn:
        init_whatsapp_table(conn)

        for entry in sorted(INBOX_DIR.iterdir()):
            if not entry.is_file():
                continue
            ext = entry.suffix.lower()
            if ext == ".txt":
                item = parse_txt_bulletin(entry)
                upsert_whatsapp_incident(conn, item)
                shutil.move(str(entry), str(PROCESSED_DIR / entry.name))
                processed_count += 1
            elif ext == ".json":
                payload = json.loads(entry.read_text(encoding="utf-8"))
                items = payload if isinstance(payload, list) else [payload]
                for raw_item in items:
                    fp = raw_item.get("fingerprint") or hashlib.sha256(
                        json.dumps(raw_item, sort_keys=True).encode("utf-8")
                    ).hexdigest()[:24]
                    item = {
                        "fingerprint": fp,
                        "title": raw_item["title"],
                        "source": raw_item.get("source", "WhatsApp Media Statement"),
                        "source_type": "whatsapp",
                        "incident_date": raw_item.get("incident_date", datetime.now(timezone.utc).strftime("%Y-%m-%d")),
                        "statement_date": raw_item.get("statement_date", ""),
                        "court_appearance_date": raw_item.get("court_appearance_date", ""),
                        "court_name": raw_item.get("court_name", ""),
                        "province": raw_item.get("province", "KwaZulu-Natal"),
                        "primary_latitude": raw_item.get("primary_latitude", -29.8587),
                        "primary_longitude": raw_item.get("primary_longitude", 31.0218),
                        "primary_location_name": raw_item.get("primary_location_name", "KwaZulu-Natal"),
                        "secondary_locations": raw_item.get("secondary_locations", []),
                        "units_involved": raw_item.get("units_involved", []),
                        "suspect_details": raw_item.get("suspect_details", ""),
                        "recovered_items": raw_item.get("recovered_items", []),
                        "media_contact": raw_item.get("media_contact", ""),
                        "summary": raw_item.get("summary", raw_item["title"]),
                        "image_urls": raw_item.get("image_urls", []),
                        "tweeted": int(raw_item.get("tweeted", 0)),
                    }
                    upsert_whatsapp_incident(conn, item)
                    processed_count += 1
                shutil.move(str(entry), str(PROCESSED_DIR / entry.name))

        geojson = export_geojson(conn)
        print(f"[OK] Processed {processed_count} inbox item(s) | GeoJSON features: {len(geojson['features'])}")

    return processed_count


if __name__ == "__main__":
    process_whatsapp_inbox()
