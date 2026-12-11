from __future__ import annotations

import base64
import json
import mimetypes
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import folium
from branca.element import Element

SA_BOUNDS = [[-35.1, 16.2], [-22.0, 33.1]]

CATEGORY_META = {
    "drug_bust": {
        "label": "Major Drug Busts & Labs",
        "short": "Drug Busts",
        "color": "#ff2a55",
        "icon": "fa-pills",
    },
    "hijacking": {
        "label": "Hijackings & Stolen Vehicles",
        "short": "Car Thefts / Hijackings",
        "color": "#ffb000",
        "icon": "fa-car",
    },
    "cit": {
        "label": "CIT Heists & Money Trucks",
        "short": "CIT Heists",
        "color": "#a855f7",
        "icon": "fa-shield-halved",
    },
}


def _encode_image_data_uri(image_path: str | Path) -> str | None:
    path = Path(image_path)
    if not path.is_file():
        return None
    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type:
        mime_type = "image/jpeg"
    return f"data:{mime_type};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _find_provinces_geojson() -> Path | None:
    for candidate in (
        Path("data/sa_provinces.geojson"),
        Path("data/provinces.geojson"),
        Path("assets/sa_provinces.geojson"),
        Path("assets/provinces.geojson"),
    ):
        if candidate.is_file():
            return candidate
    for p in Path(".").rglob("*.geojson"):
        return p
    return None


def build_map(
    incidents: list[dict],
    output_path: str | Path = "output/saps_bust_map.html",
) -> Path:
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    fmap = folium.Map(
        location=[-28.6, 24.7],
        zoom_start=6,
        tiles=None,
        control_scale=False,
        zoom_control=True,
        dragging=True,
        scrollWheelZoom=True,
        doubleClickZoom=True,
        touchZoom=True,
        boxZoom=True,
        keyboard=True,
        zoomSnap=0.25,
        zoomDelta=0.5,
        min_zoom=5,
        max_zoom=16,
    )
    fmap.fit_bounds(SA_BOUNDS)

    geojson_file = _find_provinces_geojson()
    if geojson_file is not None:
        provinces_data = json.loads(geojson_file.read_text(encoding="utf-8"))
        folium.GeoJson(
            provinces_data,
            name="SA Provinces",
            interactive=False,
            style_function=lambda _: {
                "fillColor": "#121822",
                "color": "#38465c",
                "weight": 1.3,
                "fillOpacity": 0.92,
            },
        ).add_to(fmap)

    layer_groups = {
        "drug_bust": folium.FeatureGroup(name="drug_bust", show=True),
        "hijacking": folium.FeatureGroup(name="hijacking", show=True),
        "cit": folium.FeatureGroup(name="cit", show=True),
    }
    counts = {"drug_bust": 0, "hijacking": 0, "cit": 0}
    coord_seen: dict[tuple[float, float], int] = {}

    import math

    from datetime import datetime

    _MONTHS = {
        "jan": "01", "feb": "02", "mar": "03", "apr": "04",
        "may": "05", "jun": "06", "jul": "07", "aug": "08",
        "sep": "09", "oct": "10", "nov": "11", "dec": "12",
    }

    def _normalize_iso_date(val: str) -> str:
        from datetime import datetime
        _months = {
            "jan": "01", "feb": "02", "mar": "03", "apr": "04",
            "may": "05", "jun": "06", "jul": "07", "aug": "08",
            "sep": "09", "oct": "10", "nov": "11", "dec": "12",
        }
        s = (val or "").strip()
        if not s:
            return ""
        if len(s) >= 10 and s[:4].isdigit() and s[4] == "-" and s[5:7].isdigit() and s[7] == "-" and s[8:10].isdigit():
            return s[:10]
        for fmt in ("%a, %d %b %Y", "%d %b %Y", "%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z"):
            try:
                return datetime.strptime(s[:29], fmt).strftime("%Y-%m-%d")
            except Exception:
                pass
        cleaned = s.replace(",", " ").replace(":", " ").split()
        for idx, tok in enumerate(cleaned):
            if tok.isdigit() and 1 <= int(tok) <= 31 and idx + 1 < len(cleaned):
                mon = _months.get(cleaned[idx + 1].lower().strip(".")[:3])
                if mon:
                    yr = cleaned[idx + 2] if idx + 2 < len(cleaned) and len(cleaned[idx + 2]) == 4 and cleaned[idx + 2].isdigit() else "2026"
                    return f"{yr}-{mon}-{int(tok):02d}"
        return ""

    def _is_valid_date_since_july_2025(row: dict) -> bool:
        raw = (
            row.get("reported_at")
            or row.get("date")
            or row.get("published_at")
            or row.get("created_at")
            or ""
        )
        iso = _normalize_iso_date(str(raw))
        return bool(iso and iso >= "2025-07-06")

    def _classify_strict(row: dict) -> str | None:
        raw_cat = str(row.get("category") or "").lower().strip()
        title_l = str(row.get("title") or "").lower()
        desc_l = str(row.get("summary") or row.get("description") or "").lower()
        blob = f"{raw_cat} {title_l} {desc_l}"

        # Exclude property/building hijackings unless a vehicle/BOLO is clearly involved
        vehicle_tokens = (
            "carjack", "hijack", "stolen vehicle", "stolen car", "vehicle theft",
            "motor vehicle", "bakkie", "suv", "sedan", "polo", "hilux", "fortuner",
            "golf", "ranger", "bolo", "be on the lookout", "vehicle"
        )
        building_only = ("hijacked building", "hijacked property", "building hijack", "hijacked flat", "hijacked house")
        has_vehicle = any(t in blob for t in vehicle_tokens)
        is_building_hijack = any(b in blob for b in building_only) and not has_vehicle

        if is_building_hijack:
            return None

        if "cit" in raw_cat or "cash-in-transit" in blob or "cash in transit" in blob or "money truck" in blob:
            return "cit"

        if "hijack" in raw_cat or "car_theft" in raw_cat or "vehicle" in raw_cat or "bolo" in blob or "carjack" in blob or "stolen vehicle" in blob or "stolen car" in blob:
            return "hijacking"

        if "drug" in raw_cat or any(d in blob for d in ("cocaine", "dagga", "meth", "crystal meth", "tik", "mandrax", "heroin", "ecstasy", "drug lab", "hydroponic", "narcotic", "drug bust")):
            return "drug_bust"

        return None

    for item in incidents:
        if not _is_valid_date_since_july_2025(item):
            continue
        cat = _classify_strict(item)
        if cat is None:
            continue

        lat, lon = item.get("latitude"), item.get("longitude")
        if lat is None or lon is None:
            continue

        counts[cat] += 1
        meta = CATEGORY_META[cat]
        key = (round(float(lat), 3), round(float(lon), 3))
        idx = coord_seen.get(key, 0)
        coord_seen[key] = idx + 1
        if idx == 0:
            plot_lat, plot_lon = float(lat), float(lon)
        else:
            angle = idx * 2.39996
            radius = 0.0025 * math.sqrt(idx)
            plot_lat = float(lat) + radius * math.cos(angle)
            plot_lon = float(lon) + radius * math.sin(angle)

        title = escape(str(item.get("title") or item.get("location") or "Incident"))
        location = escape(str(item.get("location") or "South Africa"))
        date_str = escape(str(item.get("date") or item.get("published_at") or "")[:10])
        province = escape(str(item.get("province") or ""))
        summary = escape(str(item.get("summary") or item.get("description") or "")[:240])
        source_url = escape(str(item.get("source_url") or "#"))
        suspects = escape(str(item.get("suspects") or "N/A"))
        value_str = escape(str(item.get("estimated_value_display") or "N/A"))

        imgs = []
        for img_path in (item.get("local_images") or [])[:2]:
            uri = _encode_image_data_uri(img_path)
            if uri:
                imgs.append(f'<img src="{uri}" class="dossier-img" alt="Evidence" />')
        gallery = f'<div class="dossier-gallery">{"".join(imgs)}</div>' if imgs else ""

        popup_html = (
            f'<div class="dossier-card" style="border-top:3px solid {meta["color"]};">'
            f'<div class="dossier-meta">'
            f'<span class="dossier-badge" style="color:{meta["color"]};border-color:{meta["color"]};">{escape(meta["label"].upper())}</span>'
            f'<span class="dossier-date">{date_str} &bull; {province}</span></div>'
            f'<div class="dossier-title">{title}</div>{gallery}'
            f'<div class="dossier-stats"><div><span>LOCATION:</span> {location}</div>'
            f'<div><span>SUSPECTS:</span> {suspects}</div><div><span>VALUE:</span> {value_str}</div></div>'
            f'<p class="dossier-summary">{summary}</p>'
            f'<a href="{source_url}" target="_blank" rel="noopener" class="dossier-link">OPEN SOURCE INTEL &rarr;</a></div>'
        )
        pin_html = (
            f'<div class="tactical-pin" style="border-color:{meta["color"]};box-shadow:0 0 8px {meta["color"]}88;">'
            f'<i class="fa-solid {meta["icon"]}" style="color:{meta["color"]};"></i></div>'
        )
        folium.Marker(
            location=[plot_lat, plot_lon],
            icon=folium.DivIcon(html=pin_html, icon_size=(22, 22), icon_anchor=(11, 11)),
            popup=folium.Popup(popup_html, max_width=310),
        ).add_to(layer_groups[cat])

    for fg in layer_groups.values():
        fg.add_to(fmap)

    built_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    map_var = fmap.get_name()
    fg_drug = layer_groups["drug_bust"].get_name()
    fg_car = layer_groups["hijacking"].get_name()
    fg_cit = layer_groups["cit"].get_name()

    hud_html = f"""
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css" />
    <style>
      html, body, .folium-map {{ width:100%; height:100%; margin:0; padding:0; background:#080b10 !important; overflow:hidden; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,monospace; }}
      .leaflet-container {{ background:#080b10 !important; }}
      .leaflet-control-attribution, .leaflet-control-layers, .leaflet-control-zoom {{ display:none !important; }}
      #crime-radr-banner {{ position:fixed; top:12px; left:12px; z-index:1000; width:min(410px,calc(100vw - 24px)); background:rgba(11,15,23,0.94); border:1px solid #263244; border-left:4px solid #ff2a55; padding:12px 14px; color:#f1f5f9; box-shadow:0 8px 24px rgba(0,0,0,0.65); box-sizing:border-box; }}
      #crime-radr-banner h1 {{ margin:0; font-size:clamp(22px,5.5vw,30px); font-weight:900; letter-spacing:0.08em; line-height:1.05; color:#ffffff; text-transform:uppercase; }}
      .radr-oneliner {{ margin:6px 0 10px 0; font-size:clamp(11px,2.9vw,12.5px); font-weight:600; color:#cbd5e1; line-height:1.35; }}
      .c-drug {{ color:#ff2a55; font-weight:800; }}
      .c-car {{ color:#ffb000; font-weight:800; }}
      .c-cit {{ color:#a855f7; font-weight:800; }}
      .c-since {{ color:#94a3b8; font-weight:500; }}
      .radr-checks {{ display:flex; flex-wrap:wrap; gap:8px 14px; padding-top:8px; border-top:1px solid #1e293b; }}
      .radr-check-item {{ display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:600; color:#e2e8f0; cursor:pointer; }}
      .radr-check-item input {{ accent-color:#3b82f6; width:14px; height:14px; margin:0; cursor:pointer; }}
      .radr-footer-meta {{ margin-top:8px; font-size:10px; color:#64748b; }}
      .tactical-pin {{ width:22px; height:22px; background:#0b0f17; border:1.5px solid #ff2a55; display:flex; align-items:center; justify-content:center; font-size:11px; }}
      .leaflet-popup-content-wrapper {{ background:#0b0f17 !important; color:#f8fafc !important; border:1px solid #334155 !important; border-radius:0px !important; padding:0 !important; max-width:min(310px,86vw) !important; }}
      .leaflet-popup-content {{ margin:0 !important; width:auto !important; }}
      .leaflet-popup-tip {{ background:#0b0f17 !important; }}
      .dossier-card {{ padding:12px; font-size:12px; line-height:1.4; word-wrap:break-word; }}
      .dossier-meta {{ display:flex; justify-content:space-between; gap:8px; margin-bottom:6px; font-size:10px; }}
      .dossier-badge {{ border:1px solid; padding:2px 5px; font-weight:800; }}
      .dossier-date {{ color:#94a3b8; }}
      .dossier-title {{ font-weight:800; font-size:13px; margin-bottom:8px; color:#ffffff; }}
      .dossier-gallery {{ display:flex; gap:6px; margin-bottom:8px; }}
      .dossier-img {{ width:48%; height:74px; object-fit:cover; border:1px solid #334155; }}
      .dossier-stats {{ background:#111827; padding:6px 8px; margin-bottom:8px; font-size:11px; }}
      .dossier-stats span {{ color:#ef4444; font-weight:700; }}
      .dossier-summary {{ margin:0 0 8px 0; color:#cbd5e1; font-size:11.5px; }}
      .dossier-link {{ color:#38bdf8; font-weight:700; text-decoration:none; font-size:11px; }}
      #radr-credits {{ position:fixed; bottom:10px; left:50%; transform:translateX(-50%); z-index:1000; background:rgba(11,15,23,0.9); border:1px solid #263244; padding:5px 12px; font-size:11px; color:#cbd5e1; white-space:nowrap; }}
      #radr-credits a {{ color:#f8fafc; text-decoration:none; font-weight:700; }}
      @media (max-width:600px) {{ #crime-radr-banner {{ top:8px; left:8px; width:calc(100vw - 16px); padding:10px 12px; }} }}
    </style>
    <div id="crime-radr-banner">
      <h1>CRIME RADR</h1>
      <div class="radr-oneliner">
        <span class="c-drug">{counts['drug_bust']} Drug Busts</span> &bull;
        <span class="c-car">{counts['hijacking']} Car Thefts</span> &bull;
        <span class="c-cit">{counts['cit']} CIT Heists</span>
        <span class="c-since">from 6 July 2025</span>
      </div>
      <div class="radr-checks">
        <label class="radr-check-item"><input type="checkbox" checked onchange="toggleCrimeLayer('{fg_drug}', this.checked)" /><span>Major Drug Busts &amp; Labs</span></label>
        <label class="radr-check-item"><input type="checkbox" checked onchange="toggleCrimeLayer('{fg_car}', this.checked)" /><span>Hijackings &amp; Stolen Vehicles</span></label>
        <label class="radr-check-item"><input type="checkbox" checked onchange="toggleCrimeLayer('{fg_cit}', this.checked)" /><span>CIT Heists &amp; Money Trucks</span></label>
      </div>
      <div class="radr-footer-meta">Static SA Grid &bull; Last build: {built_utc}</div>
    </div>
    <div id="radr-credits">
      <a href="https://x.com/PotwanaNeo" target="_blank" rel="noopener">@PotwanaNeo</a> &bull;
      <a href="https://github.com/wanapo" target="_blank" rel="noopener">@wanapo</a>
    </div>
    <script>
      function toggleCrimeLayer(layerVar, visible) {{
        var m = window["{map_var}"], l = window[layerVar];
        if (m && l) {{ visible ? m.addLayer(l) : m.removeLayer(l); }}
      }}
      function lockSouthAfricaBounds() {{
        var m = window["{map_var}"];
        if (!m) return;
        m.invalidateSize();
        var mobile = window.innerWidth <= 768;
        m.fitBounds([[-35.1, 16.2], [-22.0, 33.1]], {{
          paddingTopLeft: mobile ? [12, 130] : [260, 20],
          paddingBottomRight: mobile ? [12, 36] : [20, 20],
          animate: false
        }});
      }}
      window.addEventListener("load", lockSouthAfricaBounds);
      window.addEventListener("resize", lockSouthAfricaBounds);
    </script>
    """

    fmap.get_root().html.add_child(Element(hud_html))
    fmap.save(str(out_file))
    return out_file




def generate_map(output_path: str | Path = "output/saps_bust_map.html") -> Path:
    from src.db import fetch_all_incidents
    return build_map(fetch_all_incidents(), output_path=output_path)
