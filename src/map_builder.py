from datetime import datetime, timezone
import html
import json
from pathlib import Path
import folium
import requests
from src.db import fetch_all_incidents, init_db

OUTPUT_HTML = Path("output/index.html")
PROVINCES_GEOJSON_PATH = Path("data/sa_provinces.geojson")
PROVINCES_GEOJSON_URL = (
    "https://raw.githubusercontent.com/codeforgermany/click_that_hood/main/public/data/south-africa.geojson"
)

DRUG_CAR_SVG = """
<svg width="26" height="22" viewBox="0 0 36 28" fill="none" xmlns="http://www.w3.org/2000/svg">
  <!-- Tiny car silhouette -->
  <path d="M5 17L8 10.5C8.5 9.5 9.5 9 10.6 9H18.4C19.5 9 20.5 9.5 21 10.5L24 17H26.5C27.9 17 29 18.1 29 19.5V22H26.8C26.4 20.3 24.9 19 23.1 19C21.3 19 19.8 20.3 19.4 22H12.6C12.2 20.3 10.7 19 8.9 19C7.1 19 5.6 20.3 5.2 22H3V19.5C3 18.1 3.9 17 5 17Z" fill="#ffffff" stroke="#111827" stroke-width="1.3"/>
  <circle cx="8.9" cy="22" r="2.2" fill="#dc2626" stroke="#111827" stroke-width="1.2"/>
  <circle cx="23.1" cy="22" r="2.2" fill="#dc2626" stroke="#111827" stroke-width="1.2"/>
  <!-- Drug capsule badge -->
  <g transform="translate(19, 1) rotate(28)">
    <rect x="0" y="0" width="14" height="7.5" rx="3.75" fill="#ffffff" stroke="#111827" stroke-width="1.2"/>
    <path d="M7 0.6H10.25C12.1 0.6 13.4 2 13.4 3.75C13.4 5.5 12.1 6.9 10.25 6.9H7V0.6Z" fill="#a855f7"/>
  </g>
</svg>
"""

TINY_UBERCARD_SVG = """
<svg width="24" height="22" viewBox="0 0 32 26" fill="none" xmlns="http://www.w3.org/2000/svg">
  <!-- Compact / tiny city car ("Ubercar") -->
  <path d="M7.5 16.5L10.2 8.5C10.6 7.4 11.6 6.8 12.8 6.8H19.2C20.4 6.8 21.4 7.4 21.8 8.5L24.5 16.5H26.2C27.5 16.5 28.5 17.5 28.5 18.8V20.5H26.4C26 18.8 24.5 17.6 22.8 17.6C21.1 17.6 19.6 18.8 19.2 20.5H12.8C12.4 18.8 10.9 17.6 9.2 17.6C7.5 17.6 6 18.8 5.6 20.5H3.5V18.8C3.5 17.5 4.5 16.5 5.8 16.5H7.5Z" fill="#ffffff" stroke="#111827" stroke-width="1.3"/>
  <path d="M11.2 15.5L12.8 9.2H19.2L20.8 15.5H11.2Z" fill="#3f3f46"/>
  <circle cx="9.2" cy="20.5" r="2.2" fill="#f59e0b" stroke="#111827" stroke-width="1.2"/>
  <circle cx="22.8" cy="20.5" r="2.2" fill="#f59e0b" stroke="#111827" stroke-width="1.2"/>
</svg>
"""

CIT_CASH_TRUCK_SVG = """
<svg width="30" height="24" viewBox="0 0 40 28" fill="none" xmlns="http://www.w3.org/2000/svg">
  <!-- Armoured CIT / money truck body -->
  <rect x="11" y="7" width="16" height="13" rx="1.8" fill="#ffffff" stroke="#111827" stroke-width="1.3"/>
  <path d="M27 11H32.5L35.5 15V20H27V11Z" fill="#e4e4e7" stroke="#111827" stroke-width="1.3"/>
  <rect x="28.8" y="12.5" width="4.2" height="3.2" rx="0.6" fill="#3f3f46"/>
  <!-- Cash pouring out from rear -->
  <rect x="2" y="8" width="6.5" height="3.6" rx="0.7" transform="rotate(-18 2 8)" fill="#22c55e" stroke="#111827" stroke-width="1"/>
  <rect x="1" y="13.2" width="6.5" height="3.6" rx="0.7" transform="rotate(14 1 13.2)" fill="#4ade80" stroke="#111827" stroke-width="1"/>
  <rect x="4.5" y="17.5" width="6" height="3.4" rx="0.7" transform="rotate(-10 4.5 17.5)" fill="#16a34a" stroke="#111827" stroke-width="1"/>
  <!-- Wheels -->
  <circle cx="15.5" cy="21" r="2.5" fill="#ef4444" stroke="#111827" stroke-width="1.2"/>
  <circle cx="31.5" cy="21" r="2.5" fill="#ef4444" stroke="#111827" stroke-width="1.2"/>
</svg>
"""

CATEGORY_META = {
    "drug_bust": {
        "label": "Major Drug Busts & Labs",
        "color": "#a855f7",
        "badge_bg": "#dc2626",
        "svg": DRUG_CAR_SVG,
    },
    "hijacking": {
        "label": "Hijackings & Stolen Vehicles",
        "color": "#f59e0b",
        "badge_bg": "#b91c1c",
        "svg": TINY_UBERCARD_SVG,
    },
    "cit_robbery": {
        "label": "CIT Heists & Money Trucks",
        "color": "#ef4444",
        "badge_bg": "#991b1b",
        "svg": CIT_CASH_TRUCK_SVG,
    },
}


def ensure_sa_provinces_geojson() -> dict | None:
    """Download and locally cache South Africa's provincial boundaries GeoJSON."""
    if PROVINCES_GEOJSON_PATH.exists():
        try:
            with open(PROVINCES_GEOJSON_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    try:
        resp = requests.get(PROVINCES_GEOJSON_URL, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        PROVINCES_GEOJSON_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PROVINCES_GEOJSON_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data
    except Exception as exc:
        print(f"[WARN] Could not fetch SA province boundaries GeoJSON: {exc}")
        return None


def build_popup_html(incident: dict) -> str:
    meta = CATEGORY_META[incident["category"]]
    details = dict(incident.get("details", {}))

    gallery = details.pop("gallery", [])
    if not gallery and incident.get("image_url"):
        gallery = [incident["image_url"]]

    detail_rows = ""
    for k, v in details.items():
        label = html.escape(k.replace("_", " ").upper())
        val_str = str(v).strip() or "N/A"
        val = html.escape(val_str)
        detail_rows += (
            f"<div style=\"margin:2px 0;\">"
            f"<strong style=\"color:#dc2626; font-weight:800;\">{label}:</strong> "
            f"<span style=\"color:#ffffff; font-weight:700;\">{val}</span>"
            f"</div>"
        )

    svg_fallback = (
        '<div style="width:100%; height:112px; background:#090b0e; border:1px solid #1e2633; '
        'display:flex; flex-direction:column; align-items:center; justify-content:center; '
        'color:#9ca3af; font-size:10px; font-weight:800; letter-spacing:0.08em; text-transform:uppercase;">'
        '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#dc2626" stroke-width="2" style="margin-bottom:5px;" aria-hidden="true">'
        '<rect x="3" y="4" width="18" height="16"/><circle cx="12" cy="12" r="3"/><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/>'
        '</svg>'
        '<span>NO PHOTO INTEL // LOG ENTRY</span>'
        '</div>'
    )

    if gallery and any(url for url in gallery[:2]):
        img_tags = "".join(
            '<div class="cr-intel-media" style="margin:0 0 6px 0; border:1px solid #1e2633; background:#090b0e; overflow:hidden;">'
            '<img src="' + html.escape(url) + '" alt="Incident photo" loading="lazy" '
            'style="width:100%; max-height:150px; object-fit:cover; display:block;" '
            'onerror="this.parentElement.style.display=\'none\';">'
            '</div>'
            for url in gallery[:2]
            if url
        )
        img_block = f'<div style="margin:6px 0;">{img_tags}</div>'
    else:
        img_block = f'<div style="margin:6px 0;">{svg_fallback}</div>'

    return f"""
    <div class="cr-intel-card" data-reported-at="{html.escape(incident['reported_at'])}" style="font-family:'Space Grotesk',system-ui,-apple-system,sans-serif; width:290px; color:#ffffff; background:#11161d; border:1px solid #dc2626; padding:10px;"
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; padding-bottom:6px; border-bottom:1px solid #1e2633;">
            <span class="cr-intel-tag" style="display:inline-block; background:{meta['badge_bg']}; color:#ffffff; font-size:10px; font-weight:800; padding:2px 7px; text-transform:uppercase; letter-spacing:0.06em;">
                {html.escape(meta['label'])}
            </span>
            <span style="font-size:10px; color:#9ca3af; font-weight:700;">
                {html.escape(incident['reported_at'])} &bull; {html.escape(incident.get('province', 'N/A'))}
            </span>
        </div>
        <h4 style="margin:7px 0 6px 0; font-size:13px; font-weight:800; color:#ffffff; line-height:1.25; text-transform:uppercase;">
            {html.escape(incident['title'])}
        </h4>
        {img_block}
        <div class="cr-intel-details" style="font-size:11px; background:#090b0e; border:1px solid #1e2633; padding:6px 8px; margin:6px 0; color:#ffffff;">
            {detail_rows}
        </div>
        <p style="font-size:11px; line-height:1.4; color:#9ca3af; font-weight:600; margin:6px 0;">
            {html.escape(incident['summary'])}
        </p>
        <div style="padding-top:6px; border-top:1px solid #1e2633; display:flex; justify-content:space-between; align-items:center;">
            <a href="{html.escape(incident['source_url'])}" target="_blank" rel="noopener noreferrer"
               style="display:inline-block; font-size:11px; color:#dc2626; text-decoration:none; font-weight:800; letter-spacing:0.04em;">
                OPEN SOURCE INTEL &rarr;
            </a>
        </div>
    </div>
    """


    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ui_html = f"""
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700;800&display=swap" rel="stylesheet">
    <style>
        :root {{
            --bg-obsidian: #090b0e;
            --surface-card: #11161d;
            --crimson-red: #dc2626;
            --text-white: #ffffff;
            --text-grey: #9ca3af;
            --border-subtle: #1e2633;
        }}
        *, *::before, *::after {{
            border-radius: 0 !important;
        }}
        .leaflet-tile-pane {{
            filter: grayscale(100%) brightness(1.05) contrast(1.14);
        }}
        .leaflet-container {{
            background: var(--bg-obsidian) !important;
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            font-weight: 700;
        }}
        .leaflet-bar,
        .leaflet-bar a,
        .leaflet-control-zoom-in,
        .leaflet-control-zoom-out,
        .leaflet-control-layers {{
            background-color: var(--surface-card) !important;
            color: var(--text-white) !important;
            border: 1px solid var(--border-subtle) !important;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.65) !important;
        }}
        .leaflet-bar a:hover {{
            background-color: var(--crimson-red) !important;
            color: var(--text-white) !important;
        }}
        .leaflet-popup-content-wrapper,
        .leaflet-popup-tip {{
            background: var(--surface-card) !important;
            color: var(--text-white) !important;
            border: 1px solid var(--crimson-red) !important;
            box-shadow: 0 10px 28px rgba(0, 0, 0, 0.8) !important;
        }}
        .leaflet-popup-content {{
            margin: 8px 10px !important;
        }}
        .cr-hud {{
            position: fixed;
            top: 14px;
            left: 54px;
            z-index: 9999;
            background: rgba(17, 22, 29, 0.96);
            color: var(--text-white);
            padding: 14px 16px;
            border: 1px solid var(--crimson-red);
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.7);
            max-width: 390px;
        }}
        .cr-title {{
            font-size: 28px;
            font-weight: 800;
            letter-spacing: -0.02em;
            line-height: 1.02;
            color: var(--crimson-red);
            text-transform: uppercase;
        }}
        .cr-subtitle {{
            font-size: 12px;
            color: var(--text-white);
            font-weight: 700;
            margin-top: 6px;
            line-height: 1.3;
        }}
        .cr-stats {{
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            margin-top: 10px;
            padding-top: 9px;
            border-top: 1px solid var(--border-subtle);
            font-size: 12px;
            font-weight: 700;
            color: var(--text-white);
        }}
        .cr-filter-btn {{
            margin-top: 10px;
            width: 100%;
            background: var(--bg-obsidian);
            color: var(--text-white);
            border: 1px solid var(--crimson-red);
            padding: 7px 10px;
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            font-size: 11px;
            font-weight: 800;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            cursor: pointer;
        }}
        .cr-filter-btn.active,
        .cr-filter-btn:hover {{
            background: var(--crimson-red);
            color: var(--text-white);
        }}
        .cr-bottom-bar {{
            position: fixed;
            bottom: 14px;
            left: 50%;
            transform: translateX(-50%);
            z-index: 9999;
            display: inline-flex;
            align-items: center;
            gap: 16px;
            background: rgba(17, 22, 29, 0.96);
            color: var(--text-white);
            padding: 8px 16px;
            border: 1px solid var(--border-subtle);
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            font-size: 12px;
            font-weight: 800;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.7);
        }}
        .cr-link {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            color: var(--text-white);
            font-weight: 800;
            text-decoration: none;
        }}
        .cr-link:hover {{
            color: var(--crimson-red);
        }}
        .cr-divider {{
            color: var(--text-grey);
            font-weight: 800;
        }}
        @media (max-width: 767px) {{
            .leaflet-top.leaflet-left {{ top: 6px; left: 6px; }}
            .leaflet-top.leaflet-right {{ top: auto; bottom: 54px; right: 6px; }}
            .leaflet-bottom.leaflet-left {{ bottom: 48px; left: 6px; }}
            .leaflet-control-layers {{
                max-width: 195px !important;
                font-size: 11px !important;
                padding: 4px 6px !important;
            }}
            .cr-hud {{
                top: 6px !important;
                left: 46px !important;
                right: 6px !important;
                max-width: none !important;
                padding: 8px 10px !important;
            }}
            .cr-title {{ font-size: 20px !important; }}
            .cr-subtitle {{ font-size: 11px !important; margin-top: 2px !important; }}
            .cr-stats {{ gap: 8px !important; margin-top: 6px !important; padding-top: 6px !important; font-size: 11px !important; }}
            .cr-bottom-bar {{ bottom: 8px !important; gap: 10px !important; padding: 5px 10px !important; font-size: 11px !important; white-space: nowrap !important; }}
        }}
    </style>
    <div class="cr-hud">
        <div class="cr-title">CRIME RADR</div>
        <div class="cr-subtitle">
            South Africa &bull; Tactical Incident Tracker (Since 6 July 2025)
        </div>
        <div class="cr-stats">
            <span><strong style="color:#dc2626; font-weight:800;">{counts['drug_bust']}</strong> Drug Busts</span>
            <span><strong style="color:#dc2626; font-weight:800;">{counts['hijacking']}</strong> Hijackings</span>
            <span><strong style="color:#dc2626; font-weight:800;">{counts['cit_robbery']}</strong> CIT Heists</span>
        </div>
        <div style="margin-top: 8px;">
            <label for="cr-time-window" style="display:block; font-size:10px; font-weight:800; color:#9ca3af; letter-spacing:0.06em; margin-bottom:4px; text-transform:uppercase;">
                TIME WINDOW
            </label>
            <select id="cr-time-window" onchange="crApplyFilters()"
                    style="width:100%; background:#090b0e; color:#ffffff; border:1px solid #1e2633; padding:6px 8px; font-family:'Space Grotesk',system-ui,sans-serif; font-size:11px; font-weight:800; text-transform:uppercase; cursor:pointer;">
                <option value="2025-07-01">ALL (FROM 1 JULY 2025)</option>
                <option value="week">THIS WEEK (7 DAYS)</option>
                <option value="month">THIS MONTH</option>
                <option value="2026-07-05">FROM 5 JULY 2026</option>
            </select>
        </div>
        <button type="button" id="cr-visual-toggle" class="cr-filter-btn" onclick="crToggleVisualIntel()">
            SHOW VISUAL INTEL ONLY
        </button>
        <div style="font-size: 10px; color: #9ca3af; font-weight: 700; margin-top: 8px;">
            Auto-refreshed every 6h &bull; Last build: {updated_str}
        </div>
    </div>
    <script>
     (function() {{
         var visualOnly = false;

         function getCutoff(mode) {{
             var now = new Date();
             var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
             if (mode === "week") {{
                 var d = new Date(today);
                 d.setDate(today.getDate() - 7);
                 return d;
             }}
             if (mode === "month") {{
                 return new Date(now.getFullYear(), now.getMonth(), 1);
             }}
             if (mode === "2026-07-05") {{
                 return new Date("2026-07-05T00:00:00");
             }}
             return new Date("2025-07-01T00:00:00");
         }}

         window.crApplyFilters = function() {{
             var sel = document.getElementById("cr-time-window");
             var mode = sel ? sel.value : "2025-07-01";
             var cutoff = getCutoff(mode);

             document.querySelectorAll(".leaflet-marker-icon").forEach(function(icon) {{
                 var popupHtml = (icon._popup && icon._popup.getContent) ? icon._popup.getContent() : "";
                 var hasPhoto = popupHtml.indexOf("cr-intel-media") !== -1;
                 var match = popupHtml.match(/data-reported-at="([0-9]{4}-[0-9]{2}-[0-9]{2})"/);
                 var incDate = match ? new Date(match[1] + "T00:00:00") : null;

                 var matchesTime = true;
                 if (cutoff && incDate) {{
                     matchesTime = incDate >= cutoff;
                 }}
                 var matchesVisual = !visualOnly || hasPhoto;

                 icon.style.display = (matchesTime && matchesVisual) ? "" : "none";
             }});
         }};

         window.crToggleVisualIntel = function() {{
             visualOnly = !visualOnly;
             var btn = document.getElementById("cr-visual-toggle");
             if (btn) {{
                 btn.classList.toggle("active", visualOnly);
                 btn.textContent = visualOnly ? "VISUAL INTEL ONLY: ON (SHOW ALL)" : "SHOW VISUAL INTEL ONLY";
             }}
             crApplyFilters();
         }};

         window.addEventListener("load", function() {{
             crApplyFilters();
         }});
     }})();
 </script>
    <div class="cr-bottom-bar">
        <a class="cr-link" href="https://x.com/PotwanaNeo" target="_blank" rel="noopener noreferrer" title="X / Twitter">
            <span>@PotwanaNeo</span>
        </a>
        <span class="cr-divider">&bull;</span>
        <a class="cr-link" href="https://github.com/wanapo" target="_blank" rel="noopener noreferrer" title="GitHub">
            <span>@wanapo</span>
        </a>
    </div>
    """
def generate_map() -> Path:
    init_db()
    incidents = fetch_all_incidents()

    counts = {
        "drug_bust": sum(1 for i in incidents if i.get("category") == "drug_bust"),
        "hijacking": sum(1 for i in incidents if i.get("category") == "hijacking"),
        "cit_robbery": sum(1 for i in incidents if i.get("category") == "cit_robbery"),
    }

    m = folium.Map(
        location=[-29.0, 24.5],
        zoom_start=6,
        tiles="OpenStreetMap",
        control_scale=True,
    )

    provinces_geojson = ensure_sa_provinces_geojson()
    if provinces_geojson:
        folium.GeoJson(
            provinces_geojson,
            name="SA Provinces",
            style_function=lambda _: {
                "color": "#4b5563",
                "weight": 1.2,
                "fillOpacity": 0.04,
            },
        ).add_to(m)

    category_layers = {
        key: folium.FeatureGroup(name=meta["label"], show=True)
        for key, meta in CATEGORY_META.items()
    }
    for layer in category_layers.values():
        layer.add_to(m)

    for inc in incidents:
        cat = inc.get("category")
        if cat not in CATEGORY_META:
            continue
        meta = CATEGORY_META[cat]
        icon = folium.DivIcon(
            html=(
                f'<div style="display:inline-flex;align-items:center;justify-content:center;'
                f'background:#11161d;border:1px solid {meta["color"]};padding:2px;">'
                f'{meta["svg"]}</div>'
            ),
            icon_size=(34, 28),
            icon_anchor=(17, 14),
        )
        popup = folium.Popup(build_popup_html(inc), max_width=320)
        folium.Marker(
            location=[float(inc["latitude"]), float(inc["longitude"])],
            icon=icon,
            popup=popup,
            tooltip=f"{inc.get('title', '')} ({inc.get('reported_at', '')})",
        ).add_to(category_layers[cat])

    folium.LayerControl(collapsed=False).add_to(m)

    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ui_html = f"""
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700;800&display=swap" rel="stylesheet">
    <style>
        :root {{
            --bg-obsidian: #090b0e;
            --surface-card: #11161d;
            --crimson-red: #dc2626;
            --text-white: #ffffff;
            --text-grey: #9ca3af;
            --border-subtle: #1e2633;
        }}
        *, *::before, *::after {{
        }}
        .leaflet-tile-pane {{
            filter: grayscale(100%) brightness(1.05) contrast(1.14);
        }}
        .leaflet-container {{
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            font-weight: 700;
        }}
        .leaflet-bar,
        .leaflet-bar a,
        .leaflet-control-zoom-in,
        .leaflet-control-zoom-out,
        .leaflet-control-layers {{
        }}
        .leaflet-bar a:hover {{
        }}
        .leaflet-popup-content-wrapper,
        .leaflet-popup-tip {{
        }}
        .leaflet-popup-content {{
        }}
        .cr-hud {{
            position: fixed;
            top: 14px;
            left: 54px;
            z-index: 9999;
            background: rgba(17, 22, 29, 0.96);
            color: var(--text-white);
            padding: 14px 16px;
            border: 1px solid var(--crimson-red);
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.7);
            max-width: 390px;
        }}
        .cr-title {{
            font-size: 28px;
            font-weight: 800;
            letter-spacing: -0.02em;
            line-height: 1.02;
            color: var(--crimson-red);
            text-transform: uppercase;
        }}
        .cr-subtitle {{
            font-size: 12px;
            color: var(--text-white);
            font-weight: 700;
            margin-top: 6px;
            line-height: 1.3;
        }}
        .cr-stats {{
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            margin-top: 10px;
            padding-top: 9px;
            border-top: 1px solid var(--border-subtle);
            font-size: 12px;
            font-weight: 700;
            color: var(--text-white);
        }}
        .cr-filter-btn {{
            margin-top: 10px;
            width: 100%;
            background: var(--bg-obsidian);
            color: var(--text-white);
            border: 1px solid var(--crimson-red);
            padding: 7px 10px;
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            font-size: 11px;
            font-weight: 800;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            cursor: pointer;
        }}
        .cr-filter-btn.active,
        .cr-filter-btn:hover {{
            background: var(--crimson-red);
            color: var(--text-white);
        }}
        .cr-bottom-bar {{
            position: fixed;
            bottom: 14px;
            left: 50%;
            transform: translateX(-50%);
            z-index: 9999;
            display: inline-flex;
            align-items: center;
            gap: 16px;
            background: rgba(17, 22, 29, 0.96);
            color: var(--text-white);
            padding: 8px 16px;
            border: 1px solid var(--border-subtle);
            font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
            font-size: 12px;
            font-weight: 800;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.7);
        }}
        .cr-link {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            color: var(--text-white);
            font-weight: 800;
            text-decoration: none;
        }}
        .cr-link:hover {{
            color: var(--crimson-red);
        }}
        .cr-divider {{
            color: var(--text-grey);
            font-weight: 800;
        }}
        @media (max-width: 767px) {{
            .leaflet-top.leaflet-left {{ top: 6px; left: 6px; }}
            .leaflet-top.leaflet-right {{ top: auto; bottom: 54px; right: 6px; }}
            .leaflet-bottom.leaflet-left {{ bottom: 48px; left: 6px; }}
            .leaflet-control-layers {{
            }}
            .cr-hud {{
            }}
        }}
    </style>
    <div class="cr-hud">
        <div class="cr-title">CRIME RADR</div>
        <div class="cr-subtitle">
            South Africa &bull; Tactical Incident Tracker (Since 1 July 2025)
        </div>
        <div class="cr-stats">
            <span><strong style="color:#dc2626; font-weight:800;">{counts['drug_bust']}</strong> Drug Busts</span>
            <span><strong style="color:#dc2626; font-weight:800;">{counts['hijacking']}</strong> Hijackings</span>
            <span><strong style="color:#dc2626; font-weight:800;">{counts['cit_robbery']}</strong> CIT Heists</span>
        </div>
        <div style="margin-top: 8px;">
            <label for="cr-time-window" style="display:block; font-size:10px; font-weight:800; color:#9ca3af; letter-spacing:0.06em; margin-bottom:4px; text-transform:uppercase;">
                TIME WINDOW
            </label>
            <select id="cr-time-window" onchange="crApplyFilters()"
                    style="width:100%; background:#090b0e; color:#ffffff; border:1px solid #1e2633; padding:6px 8px; font-family:'Space Grotesk',system-ui,sans-serif; font-size:11px; font-weight:800; text-transform:uppercase; cursor:pointer;">
                <option value="2025-07-01">ALL (FROM 1 JULY 2025)</option>
                <option value="week">THIS WEEK (7 DAYS)</option>
                <option value="month">THIS MONTH</option>
                <option value="2026-07-05">FROM 5 JULY 2026</option>
            </select>
        </div>
        <button type="button" id="cr-visual-toggle" class="cr-filter-btn" onclick="crToggleVisualIntel()">
            SHOW VISUAL INTEL ONLY
        </button>
        <div style="font-size: 10px; color: #9ca3af; font-weight: 700; margin-top: 8px;">
            Auto-refreshed every 6h &bull; Last build: {updated_str}
        </div>
    </div>
    <script>
        (function() {{
            var visualOnly = false;

            function getCutoff(mode) {{
                var now = new Date();
                var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
                if (mode === "week") {{
                    var d = new Date(today);
                    d.setDate(today.getDate() - 7);
                    return d;
                }}
                if (mode === "month") {{
                    return new Date(now.getFullYear(), now.getMonth(), 1);
                }}
                if (mode === "2026-07-05") {{
                    return new Date("2026-07-05T00:00:00");
                }}
                return new Date("2025-07-01T00:00:00");
            }}

            window.crApplyFilters = function() {{
                var sel = document.getElementById("cr-time-window");
                var mode = sel ? sel.value : "2025-07-01";
                var cutoff = getCutoff(mode);

                document.querySelectorAll(".leaflet-marker-icon").forEach(function(icon) {{
                    var popupHtml = (icon._popup && icon._popup.getContent) ? icon._popup.getContent() : "";
                    var hasPhoto = popupHtml.indexOf("cr-intel-media") !== -1;
                    var match = popupHtml.match(/data-reported-at="([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})"/);
                    var incDate = match ? new Date(match[1] + "T00:00:00") : null;

                    var matchesTime = true;
                    if (cutoff && incDate) {{
                        matchesTime = incDate >= cutoff;
                    }}

                    icon.style.display = (matchesTime && matchesVisual) ? "" : "none";
                }});
            }};

            window.crToggleVisualIntel = function() {{
                var btn = document.getElementById("cr-visual-toggle");
                if (btn) {{
                    btn.classList.toggle("active", visualOnly);
                    btn.textContent = visualOnly ? "VISUAL INTEL ONLY: ON (SHOW ALL)" : "SHOW VISUAL INTEL ONLY";
                }}
                crApplyFilters();
            }};

            window.addEventListener("load", function() {{
                crApplyFilters();
            }});
        }})();
    </script>
    <div class="cr-bottom-bar">
        <a class="cr-link" href="https://x.com/PotwanaNeo" target="_blank" rel="noopener noreferrer" title="X / Twitter">
            <span>@PotwanaNeo</span>
        </a>
        <span class="cr-divider">&bull;</span>
        <a class="cr-link" href="https://github.com/wanapo" target="_blank" rel="noopener noreferrer" title="GitHub">
            <span>@wanapo</span>
        </a>
    </div>
    """
    m.get_root().html.add_child(folium.Element(ui_html))

    OUTPUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    m.save(str(OUTPUT_HTML))
    return OUTPUT_HTML
