from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import re
from typing import Any
from urllib.parse import quote_plus, urljoin
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
import requests
import urllib3
from src.db import MIN_DATE

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )
}

CRIME_TOPICS = '("drug bust" OR "drugs seized" OR "drug lab" OR "hijacking" OR "carjacking" OR "stolen vehicle" OR "BOLO" OR "cash-in-transit" OR "CIT heist" OR "CIT robbery" OR "cash van") -building -property'

SOURCE_FEEDS: list[tuple[str, str]] = [
    ("x_social", f'site:x.com {CRIME_TOPICS} (SAPS OR Gauteng OR KZN OR Durban OR Johannesburg OR "Cape Town" OR Pretoria OR Abramjee OR ReactionUnitSA)'),
    ("sabc_news", f'site:sabcnews.com {CRIME_TOPICS}'),
    ("ecr_news_traffic", f'site:ecr.co.za ({CRIME_TOPICS} OR traffic OR highway OR N2 OR N3 OR M4 OR hijacking OR heist)'),
    ("north_coast_courier", f'site:northcoastcourier.co.za ({CRIME_TOPICS} OR crime OR hijacking OR arrest OR police OR Ballito OR Tongaat OR Umhlanga)'),
    ("phoenix_tabloid", f'site:phoenixtabloid.co.za ({CRIME_TOPICS} OR crime OR hijacking OR police OR Phoenix OR Durban)'),
    ("pretoria_news", f'(site:iol.co.za/pretoria-news OR "Pretoria News") {CRIME_TOPICS}'),
    ("iol_news", f'site:iol.co.za {CRIME_TOPICS}'),
    ("sa_newspapers", f'{CRIME_TOPICS} ("South Africa" OR SAPS) (site:news24.com OR site:timeslive.co.za OR site:citizen.co.za OR site:ewn.co.za OR site:sowetanlive.co.za OR site:dispatchlive.co.za OR site:heraldlive.co.za OR site:capetimes.co.za OR site:dailynews.co.za OR site:witness.co.za OR site:mg.co.za)'),
("abramjee_osint", '(Abramjee OR "Yusuf Abramjee" OR ReactionUnitSA OR "Reaction Unit") ("drug bust" OR "drugs seized" OR cocaine OR heroin OR tik OR mandrax OR hijacking OR "cash-in-transit" OR "OR Tambo")'),
    ("ports_customs_busts", '("OR Tambo" OR "King Shaka" OR "Durban Harbour" OR "Cape Town Harbour" OR "SARS customs" OR "border management") (drugs OR cocaine OR heroin OR tik OR mandrax OR seized OR bust OR contraband)'),
]

SARS_MEDIA_FEEDS: list[str] = [
    "https://www.sars.gov.za/media/media-releases/",
    "https://www.sars.gov.za/whats-new/",
]
DIRECT_TARGET_PAGES: list[tuple[str, str]] = [
("sabc_news", "https://www.sabcnews.com/sabcnews/"),
    ("north_coast_courier", "https://www.northcoastcourier.co.za/"),
    ("phoenix_tabloid", "https://phoenixtabloid.co.za/"),
    ("arrive_alive", "https://www.arrivealive.co.za/"),
("ethekwini_news", "https://www.durban.gov.za/news"),
    ("kzn_safety", "https://www.kzncomsafety.gov.za/media-statements/"),
    
]

SAPS_SEARCH_URL = "https://www.saps.gov.za/newsroom/news_search.php"
SAPS_BASE_URL = "https://www.saps.gov.za/newsroom/"

INCIDENT_KEYWORDS = (
    "hijack",
    "hijacked",
    "bolo",
    "stolen vehicle",
    "cash-in-transit",
    "cash in transit",
    "cit heist",
    "cit robbery",
    "armoured",
    "cash van",
    "drug bust",
    "drugs seized",
    "cocaine",
    "heroin",
    "mandrax",
    "methamphetamine",
    "tik",
    "crystal meth",
    "dagga",
    "narcotics",
    "street value",
"precursor",
    "smuggling",
    "trafficking",
    "customs",
    "interception",
    "seizure",
    "bust",
    "metro police",
    "jmpd",
    "tmpd",
    "empd",
    "traffic",
    "drug lab",
    "drug laboratory",
)

BAD_IMAGE_TOKENS = (
    "logo",
    "banner",
    "partner",
    "icon",
    "advert",
    "avatar",
    "sprite",
    "placeholder",
    "facebook",
    "twitter",
    "whatsapp",
    "instagram",
    "youtube",
    "sabc-logo",
    "ecr-logo",
    "iol-logo",
)


def _is_valid_photo_url(url: str | None) -> bool:
    if not url:
        return False
    low = url.lower()
    if low.startswith("data:"):
        return False
    if any(tok in low for tok in BAD_IMAGE_TOKENS):
        return False
    return True


def _parse_rss_date(pub_date: str) -> str:
    try:
        dt = parsedate_to_datetime(pub_date)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return datetime.utcnow().strftime("%Y-%m-%d")


def _extract_date_from_text(text: str) -> str:
    iso_match = re.search(r"\b(202[56])[-/](\d{2})[-/](\d{2})\b", text)
    if iso_match:
        return f"{iso_match.group(1)}-{iso_match.group(2)}-{iso_match.group(3)}"

    named_match = re.search(
        r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(202[56])\b",
        text,
        re.I,
    )
    if named_match:
        try:
            dt = datetime.strptime(
                f"{named_match.group(1)} {named_match.group(2)[:3]} {named_match.group(3)}",
                "%d %b %Y",
            )
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass

    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _clean_summary(headline: str, body: str) -> str:
    cleaned_body = re.sub(r"\s+", " ", body).strip()
    if not cleaned_body:
        return headline.strip()
    # Avoid repeating the exact headline twice at the start of the summary
    norm_head = re.sub(r"[^a-z0-9]+", " ", headline.lower()).strip()
    norm_body = re.sub(r"[^a-z0-9]+", " ", cleaned_body[: len(headline) + 30].lower()).strip()
    if norm_head and norm_head in norm_body:
        parts = re.split(r"(?<=[.!?])\s+", cleaned_body)
        if len(parts) > 1:
            cleaned_body = " ".join(parts[1:])
    return cleaned_body[:240].strip() or headline.strip()


def crawl_google_rss() -> list[dict[str, Any]]:
    """Fetch X/Twitter headers and South African news/radio/newspaper headlines via Google News RSS."""
    posts: list[dict[str, Any]] = []
    seen_links: set[str] = set()

    for tag, query in SOURCE_FEEDS:
        rss_url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-ZA&gl=ZA&ceid=ZA:en"
        try:
            resp = requests.get(rss_url, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
        except Exception as exc:
            print(f"[WARN] Google RSS ({tag}) failed: {exc}")
            continue

        for item in root.findall(".//item"):
            title_el = item.find("title")
            link_el = item.find("link")
            pub_el = item.find("pubDate")
            desc_el = item.find("description")

            if title_el is None or link_el is None:
                continue

            title = (title_el.text or "").strip()
            link = (link_el.text or "").strip()
            if not link or link in seen_links:
                continue
            seen_links.add(link)

            reported_at = _parse_rss_date(pub_el.text or "") if pub_el is not None else ""
            if reported_at < MIN_DATE:
                continue

            desc_html = desc_el.text or "" if desc_el is not None else ""
            desc_text = BeautifulSoup(desc_html, "html.parser").get_text(" ", strip=True)
            short_desc = _clean_summary(title, desc_text)
            combined_text = f"{title}. {short_desc}".strip()

            source_id = f"{tag}_" + hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]
            posts.append(
                {
                    "source_id": source_id,
                    "reported_at": reported_at,
                    "text": combined_text,
                    "source_url": link,
                    "image_url": None,
                }
            )
    return posts


def _extract_images_from_soup(soup: BeautifulSoup, base_url: str) -> list[str]:
    found: list[str] = []

    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
        cand = urljoin(base_url, og_img["content"].strip())
        if _is_valid_photo_url(cand):
            found.append(cand)

    for img in soup.find_all("img"):
        raw_src = (
            img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("data-original")
            or img.get("src")
            or ""
        ).strip()
        if not raw_src:
            continue
        cand = urljoin(base_url, raw_src)
        if not _is_valid_photo_url(cand):
            continue
        if cand not in found:
            found.append(cand)
        if len(found) >= 3:
            break

    return found


def _resolve_publisher_url(article_url: str) -> str:
    """Follow Google News / redirect wrappers to the real publisher article URL."""
    if not article_url:
        return ""
    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=12, allow_redirects=True, verify=False)
        final_url = (resp.url or article_url).strip()
        if "news.google.com" in final_url:
            m = re.search(r'data-n-au="([^"]+)"', resp.text) or re.search(r'<a[^>]+href="(https?://(?!news\.google)[^"]+)"', resp.text)
            if m:
                return m.group(1).strip()
        return final_url
    except Exception:
        return article_url


def _fetch_article_body_and_images(article_url: str) -> tuple[str, list[str]]:
    """Resolve publisher URL, then fetch article paragraphs and up to 3 photo URLs."""
    target_url = _resolve_publisher_url(article_url)
    try:
        resp = requests.get(target_url, headers=HEADERS, timeout=15, verify=False)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        images = _extract_images_from_soup(soup, resp.url or target_url)
        paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p") if len(p.get_text(strip=True)) > 35]
        body = " ".join(paragraphs[:6])
        return body, images
    except Exception:
        return "", []


def crawl_media_outlets(max_per_page: int = 8) -> list[dict[str, Any]]:
    """Scrape SABC News, North Coast Courier, Phoenix Tabloid & Arrive Alive with images."""
    posts: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for source_tag, page_url in DIRECT_TARGET_PAGES:
        try:
            resp = requests.get(page_url, headers=HEADERS, timeout=18, verify=False)
            resp.raise_for_status()
        except Exception as exc:
            print(f"[WARN] Direct crawl ({source_tag}) failed on {page_url}: {exc}")
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        candidates: list[tuple[str, str, str | None]] = []

        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if not href or href.startswith("#") or href.startswith("mailto:") or href.startswith("tel:"):
                continue

            try:
                    full_url = urljoin(page_url, href)
            except ValueError:
                    continue
                    if full_url in seen_urls:
                        continue

            headline = anchor.get_text(" ", strip=True)
            context_text = anchor.parent.get_text(" ", strip=True) if anchor.parent else headline
            haystack = f"{headline} {context_text}".lower()

            if len(headline) < 14 or not any(kw in haystack for kw in INCIDENT_KEYWORDS):
                continue

            seen_urls.add(full_url)

            thumb = None
            img_tag = anchor.find("img", src=True) or (anchor.parent.find("img", src=True) if anchor.parent else None)
            if img_tag:
                cand_thumb = urljoin(full_url, img_tag["src"].strip())
                if _is_valid_photo_url(cand_thumb):
                    thumb = cand_thumb

            candidates.append((headline, full_url, thumb))

        for headline, full_url, thumb in candidates[:max_per_page]:
            body, page_imgs = _fetch_article_body_and_images(full_url)
            reported_at = _extract_date_from_text(f"{headline} {body}")
            if reported_at < MIN_DATE:
                continue

            gallery = list(page_imgs)
            if thumb and thumb not in gallery:
                gallery.insert(0, thumb)

            short_summary = _clean_summary(headline, body)
            combined_text = f"{headline}. {short_summary}".strip()
            source_id = f"{source_tag}_" + hashlib.sha256(full_url.encode("utf-8")).hexdigest()[:16]
            posts.append(
                {
                    "source_id": source_id,
                    "reported_at": reported_at,
                    "text": combined_text,
                    "source_url": full_url,
                    "image_url": gallery[0] if gallery else None,
                    "gallery": gallery[:3],
                }
            )

    return posts


def _fetch_saps_detail(detail_url: str) -> tuple[str, list[str]]:
    """Fetch concise SAPS media statement body and photo URLs."""
    try:
        resp = requests.get(detail_url, headers=HEADERS, timeout=15, verify=False)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        images: list[str] = []
        skip_saps = ("crest", "badge", "footer", "header", "nav", "menu", "button", "flag", "gov", "search", "print", "email")
        for img in soup.find_all("img", src=True):
            src = img["src"].strip()
            full_img = urljoin(detail_url, src)
            low = full_img.lower()
            if not any(ext in low for ext in (".jpg", ".jpeg", ".png", ".webp")):
                continue
            if any(tok in low for tok in skip_saps):
                continue
            if _is_valid_photo_url(full_img) and full_img not in images:
                images.append(full_img)
            if len(images) >= 3:
                break

        paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p") if len(p.get_text(strip=True)) > 40]
        body = " ".join(paragraphs[:4])
        return body, images
    except Exception:
        return "", []


def crawl_saps_statements(max_items: int = 30) -> list[dict[str, Any]]:
    """Scrape recent official SAPS Media Statements >= 2025-07-06."""
    posts: list[dict[str, Any]] = []
    try:
        resp = requests.get(SAPS_SEARCH_URL, headers=HEADERS, timeout=20, verify=False)
        resp.raise_for_status()
    except Exception as exc:
        print(f"[WARN] SAPS statements fetch failed: {exc}")
        return posts

    soup = BeautifulSoup(resp.text, "html.parser")
    candidates = []

    for link in soup.find_all("a", href=True):
        href = link["href"]
        if "selnewsdetail.php" not in href:
            continue

        headline = link.get_text(" ", strip=True)
        if not headline:
            continue

        parent_text = link.parent.get_text(" ", strip=True) if link.parent else ""
        date_match = re.search(r"(\d{4})[/\-](\d{2})[/\-](\d{2})", parent_text)
        reported_at = (
            f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}"
            if date_match
            else datetime.utcnow().strftime("%Y-%m-%d")
        )
        if reported_at < MIN_DATE:
            continue

        full_url = href if href.startswith("http") else f"{SAPS_BASE_URL}{href.lstrip('/')}"
        candidates.append((headline, reported_at, full_url))

    for headline, reported_at, full_url in candidates[:max_items]:
        body, imgs = _fetch_saps_detail(full_url)
        short_summary = _clean_summary(headline, body)
        combined_text = f"{headline}. {short_summary}".strip()
        source_id = "saps_" + hashlib.sha256(full_url.encode("utf-8")).hexdigest()[:16]
        posts.append(
            {
                "source_id": source_id,
                "reported_at": reported_at,
                "text": combined_text,
                "source_url": full_url,
                "image_url": imgs[0] if imgs else None,
                "gallery": imgs[:3],
            }
        )

    return posts




def crawl_sars_releases(max_items: int = 20) -> list[dict[str, Any]]:
    """Scrape SARS media releases and enforcement/customs updates >= MIN_DATE."""
    posts: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    candidates: list[tuple[str, str]] = []

    for feed_url in SARS_MEDIA_FEEDS:
        try:
            resp = requests.get(feed_url, headers=HEADERS, timeout=18, verify=False)
            resp.raise_for_status()
        except Exception as exc:
            print(f"[WARN] SARS feed ({feed_url}) failed: {exc}")
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        for a_tag in soup.find_all("a", href=True):
            full_url = urljoin(feed_url, a_tag["href"].strip())
            low_url = full_url.lower()
            if full_url in seen_urls or "sars.gov.za" not in low_url:
                continue
            if not ("/media-release/" in low_url or "/latest-news/" in low_url):
                continue
            if low_url.rstrip("/").endswith(("/media-release", "/media-releases")):
                continue

            seen_urls.add(full_url)
            title = a_tag.get_text(" ", strip=True)
            candidates.append((title, full_url))

    for title, full_url in candidates[:max_items]:
        body, imgs = _fetch_article_body_and_images(full_url)
        combined_hay = f"{title} {body}".lower()
        if not any(kw in combined_hay for kw in INCIDENT_KEYWORDS):
            continue

        reported_at = _extract_date_from_text(f"{title} {body}")
        if reported_at < MIN_DATE:
            continue

        short_summary = _clean_summary(title, body)
        source_id = "sars_" + hashlib.sha256(full_url.encode("utf-8")).hexdigest()[:16]
        posts.append(
            {
                "source_id": source_id,
                "reported_at": reported_at,
                "text": f"{title}. {short_summary}".strip(),
                "source_url": full_url,
                "image_url": imgs[0] if imgs else None,
                "gallery": imgs[:3],
            }
        )

    return posts
def crawl_bing_rss(max_per_feed: int = 15):
    feeds = [
        "https://www.bing.com/news/search?q=South+Africa+drug+bust+OR+drugs+seized+OR+drug+lab&cc=ZA&format=rss",
        "https://www.bing.com/news/search?q=South+Africa+hijacking+OR+hijacked+OR+stolen+vehicle&cc=ZA&format=rss",
        "https://www.bing.com/news/search?q=South+Africa+cash+in+transit+OR+CIT+heist+OR+robbery&cc=ZA&format=rss",
        "https://news.google.com/rss/search?q=site:saps.gov.za+(drugs+OR+hijacking+OR+cash-in-transit)+when:7d&hl=en-ZA&gl=ZA&ceid=ZA:en",
        "https://news.google.com/rss/search?q=(%22News24%22+OR+%22IOL%22+OR+%22TimesLIVE%22+OR+%22SABC%22+OR+%22EWN%22)+(hijacking+OR+%22drug+bust%22+OR+%22cash-in-transit%22)+South+Africa+when:7d&hl=en-ZA&gl=ZA&ceid=ZA:en",
    ]
    posts = []
    seen = set()
    for url in feeds:
        try:
            resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "xml")
            for item in soup.find_all("item")[:max_per_feed]:
                title = (item.find("title").get_text(" ", strip=True) if item.find("title") else "").strip()
                link = (item.find("link").get_text(" ", strip=True) if item.find("link") else "").strip()
                desc = (item.find("description").get_text(" ", strip=True) if item.find("description") else "").strip()
                pub = (item.find("pubDate").get_text(" ", strip=True) if item.find("pubDate") else "").strip()
                if not link or link in seen or not title:
                    continue
                hay = f"{title} {desc}".lower()
                if not any(kw in hay for kw in INCIDENT_KEYWORDS):
                    continue
                seen.add(link)
                posts.append({
                    "title": title,
                    "url": link,
                    "summary": BeautifulSoup(desc, "html.parser").get_text(" ", strip=True),
                    "published_at": pub,
                    "source": "Search RSS (Bing/Google)",
                })
        except Exception:
            continue
    return posts


if __name__ == "__main__":
    rss_hits = crawl_google_rss()
    print(f"[OK] Google RSS feeds returned {len(rss_hits)} candidate posts.")
    media_hits = crawl_media_outlets(max_per_page=5)
    print(f"[OK] Direct media outlets returned {len(media_hits)} candidate posts.")
    saps_hits = crawl_saps_statements(max_items=10)
    print(f"[OK] SAPS Media Statements returned {len(saps_hits)} candidate posts.")
    bing_hits = crawl_bing_rss()
    sars_hits = crawl_sars_releases(max_items=15)
    print(f"[OK] SARS Media Releases returned {len(sars_hits)} candidate posts.")
    print(f"[OK] Search RSS (Bing/Google extra) returned {len(bing_hits)} candidate posts.")
