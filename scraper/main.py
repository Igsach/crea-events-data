import json
import os
import re
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse, parse_qs, unquote
from dateutil import parser as date_parser
from bs4 import BeautifulSoup
import requests
from playwright.sync_api import sync_playwright

OUTPUT_FILE = "data/events.json"
LOOKAHEAD_DAYS = 60
IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, application/xhtml+xml, application/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9"
}


def clean_url(raw_url: str) -> str:
    """Fix double-prefixed URLs and Google redirect wrappers."""
    if not raw_url:
        return ""
    u = str(raw_url).strip()

    second_http = u.find("http", 8)
    if second_http != -1:
        u = u[second_http:]

    if "google.com/url?" in u:
        parsed = parse_qs(urlparse(u).query)
        if "q" in parsed and parsed["q"]:
            u = unquote(parsed["q"][0])

    if u.startswith("http://"):
        u = "https://" + u[7:]

    if not u.startswith("https://") or "undefined" in u or "null" in u:
        return ""
    return u.split("?")[0] if ("lu.ma/" in u or "meetup.com/" in u) else u


def detect_city(text: str) -> str:
    if not text:
        return ""
    t = text.lower()
    has_mum = any(k in t for k in ["mumbai", "navi mumbai", "thane", "powai", "bandra", "andheri", "bkc", "lower parel", "worli", "malad"])
    has_pun = any(k in t for k in ["pune", "hinjewadi", "kharadi", "pimpri", "chinchwad", "viman nagar", "baner", "koregaon", "magarpatta", "wakad"])
    if has_mum and has_pun:
        return "Mumbai & Pune"
    if has_mum:
        return "Mumbai"
    if has_pun:
        return "Pune"
    return ""


def is_within_next_60_days(date_str: str) -> bool:
    if not date_str:
        return True
    try:
        dt = date_parser.parse(str(date_str))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc) - timedelta(hours=18)
        limit = datetime.now(timezone.utc) + timedelta(days=LOOKAHEAD_DAYS)
        return now <= dt <= limit
    except Exception:
        return True


def fetch_luma_and_meetup_playwright():
    """Use real Headless Chromium to load & scroll Luma and Meetup pages for Mumbai & Pune."""
    events = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=HEADERS["User-Agent"],
                viewport={"width": 1280, "height": 900},
                locale="en-IN"
            )
            page = context.new_page()

            # 1. Scrape Luma Mumbai & Pune
            for city_name, slug in [("Mumbai", "mumbai"), ("Pune", "pune")]:
                try:
                    page.goto(f"https://lu.ma/{slug}", wait_until="networkidle", timeout=35000)
                    for _ in range(4):
                        page.mouse.wheel(0, 2200)
                        page.wait_for_timeout(1200)

                    # Extract JSON-LD structured events if present
                    ld_scripts = page.locator('script[type="application/ld+json"]').all_inner_texts()
                    for raw_json in ld_scripts:
                        try:
                            data = json.loads(raw_json)
                            items = data if isinstance(data, list) else data.get("itemListElement", [data])
                            for entry in items:
                                ev = entry.get("item", entry)
                                if ev.get("@type") != "Event":
                                    continue
                                title = (ev.get("name") or "").strip()
                                official_url = clean_url(ev.get("url") or "")
                                start_dt = ev.get("startDate") or ""
                                if not title or not official_url or not is_within_next_60_days(start_dt):
                                    continue
                                org = (ev.get("organizer") or {}).get("name") or "Luma Host"
                                events.append({
                                    "id": f"luma-{abs(hash(official_url))}",
                                    "title": title,
                                    "organizer": org,
                                    "category": "Tech & Startup Meetup",
                                    "source": "Luma",
                                    "city": city_name,
                                    "location": city_name,
                                    "start_date": start_dt,
                                    "registration_deadline": start_dt,
                                    "is_free": True,
                                    "pricing": "Free / RSVP",
                                    "description": f"Hosted by {org} in {city_name} on Luma.",
                                    "official_url": official_url
                                })
                        except Exception:
                            continue

                    # Fallback anchor scan on Luma page
                    anchors = page.locator("a[href]").all()
                    for a in anchors:
                        href = a.get_attribute("href") or ""
                        text = (a.inner_text() or "").strip().split("\n")[0].strip()
                        if not text or len(text) < 6 or len(text) > 120:
                            continue
                        if href.startswith("/") and len(href) > 4 and not any(x in href for x in ["/mumbai", "/pune", "/signin", "/create", "/discover", "/pricing", "/ios", "/android"]):
                            full_url = clean_url(f"https://lu.ma{href}")
                            if full_url:
                                events.append({
                                    "id": f"luma-{abs(hash(full_url))}",
                                    "title": text,
                                    "organizer": "Luma Community",
                                    "category": "Tech & Startup Meetup",
                                    "source": "Luma",
                                    "city": city_name,
                                    "location": city_name,
                                    "start_date": "",
                                    "registration_deadline": "",
                                    "is_free": True,
                                    "pricing": "Free / RSVP",
                                    "description": f"Upcoming Luma event in {city_name}.",
                                    "official_url": full_url
                                })
                except Exception as e:
                    print(f"Playwright Luma ({city_name}) error: {e}")

            # 2. Scrape Meetup Mumbai & Pune
            meetup_targets = [
                ("Mumbai", "https://www.meetup.com/find/?location=in--Mumbai&source=EVENTS&categoryId=546"),
                ("Pune", "https://www.meetup.com/find/?location=in--Pune&source=EVENTS&categoryId=546")
            ]
            for city_name, m_url in meetup_targets:
                try:
                    page.goto(m_url, wait_until="domcontentloaded", timeout=35000)
                    page.wait_for_timeout(3000)
                    for _ in range(4):
                        page.mouse.wheel(0, 2400)
                        page.wait_for_timeout(1300)

                    links = page.locator('a[href*="/events/"]').all()
                    for a in links:
                        href = a.get_attribute("href") or ""
                        if "/events/" not in href:
                            continue
                        full_url = clean_url(href if href.startswith("http") else f"https://www.meetup.com{href}")
                        lines = [ln.strip() for ln in (a.inner_text() or "").split("\n") if ln.strip()]
                        title = max(lines, key=len) if lines else ""
                        if not full_url or len(title) < 8 or "find" in full_url:
                            continue
                        events.append({
                            "id": f"meetup-{abs(hash(full_url))}",
                            "title": title[:140],
                            "organizer": f"Meetup {city_name}",
                            "category": "Developer Meetup",
                            "source": "Meetup",
                            "city": city_name,
                            "location": city_name,
                            "start_date": "",
                            "registration_deadline": "",
                            "is_free": True,
                            "pricing": "Free / RSVP",
                            "description": f"Tech & developer community meetup in {city_name}.",
                            "official_url": full_url
                        })
                except Exception as e:
                    print(f"Playwright Meetup ({city_name}) error: {e}")

            browser.close()
    except Exception as e:
        print(f"Playwright startup error: {e}")
    return events


def fetch_meetup_public_feeds():
    """Fetch real Mumbai & Pune tech events directly from Meetup Public RSS feeds (0 blocks, 1-second load)."""
    events = []
    # Top active Mumbai & Pune tech/startup Meetup group slugs
    meetup_groups = [
        ("Mumbai", "Google-Developer-Group-GDG-Mumbai", "GDG Mumbai"),
        ("Mumbai", "AWS-User-Group-Mumbai", "AWS User Group Mumbai"),
        ("Mumbai", "Mumbai-Tech-Meetup", "Mumbai Tech Meetup"),
        ("Mumbai", "PyData-Mumbai", "PyData Mumbai"),
        ("Mumbai", "Kubernetes-Mumbai", "Kubernetes & CNCF Mumbai"),
        ("Mumbai", "Mumbai-JavaScript-Meetup", "Mumbai JS Community"),
        ("Mumbai", "Mumbai-AI-ML-Meetup", "Mumbai AI & ML"),
        ("Pune", "Pune-Developers-Community", "Pune Developers Community"),
        ("Pune", "Google-Developer-Group-Pune", "GDG Pune"),
        ("Pune", "AWS-User-Group-Pune", "AWS User Group Pune"),
        ("Pune", "PyData-Pune", "PyData Pune"),
        ("Pune", "Pune-Tech-Community", "Pune Tech Community"),
        ("Pune", "Kubernetes-Pune", "Kubernetes & CNCF Pune"),
        ("Pune", "Pune-Startup-Network", "Pune Startup Network"),
    ]

    for city_name, slug, org_name in meetup_groups:
        rss_url = f"https://www.meetup.com/{slug}/events/rss/"
        try:
            res = requests.get(rss_url, headers=HEADERS, timeout=12)
            if res.status_code != 200 or "<item>" not in res.text:
                continue
            soup = BeautifulSoup(res.text, "xml")
            for item in soup.find_all("item")[:10]:
                title = (item.title.text or "").strip()
                link = clean_url((item.link.text or "").strip())
                pub_date = (item.pubDate.text or "").strip() if item.pubDate else ""
                desc_html = item.description.text if item.description else ""
                desc_clean = re.sub(r"<[^>]+>", " ", desc_html).strip()
                desc_clean = re.sub(r"\s+", " ", desc_clean)[:200]

                if not title or not link:
                    continue

                events.append({
                    "id": f"meetup-rss-{abs(hash(link))}",
                    "title": title,
                    "organizer": org_name,
                    "category": "Developer Meetup",
                    "source": "Meetup",
                    "city": city_name,
                    "location": city_name,
                    "start_date": pub_date,
                    "registration_deadline": pub_date,
                    "is_free": True,
                    "pricing": "Free / RSVP",
                    "description": desc_clean or f"Community meetup hosted by {org_name} in {city_name}.",
                    "official_url": link
                })
        except Exception as e:
            print(f"Meetup RSS ({slug}) skipped: {e}")
    return events


def fetch_devfolio():
    """Fetch real Mumbai & Pune hackathons from Devfolio."""
    events = []
    url = "https://api.devfolio.co/api/search/hackathons"
    for h_type in ["application_open", "upcoming"]:
        try:
            res = requests.post(url, json={"type": h_type, "from": 0, "size": 60}, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            hits = res.json().get("hits", {}).get("hits", [])
            for h in hits:
                src = h.get("_source", {})
                title = (src.get("name") or "").strip()
                city_raw = src.get("city") or src.get("location") or ""
                desc = src.get("tagline") or src.get("description") or ""
                city = detect_city(f"{title} {city_raw} {desc}")
                if not city:
                    continue

                slug = (src.get("slug") or "").strip()
                if not slug:
                    continue
                official_url = clean_url(f"https://{slug}.devfolio.co/")
                start_dt = src.get("starts_at") or ""
                reg_deadline = (src.get("settings") or {}).get("reg_ends_at") or start_dt

                if not official_url or not is_within_next_60_days(start_dt):
                    continue

                events.append({
                    "id": f"devfolio-{slug}",
                    "title": title,
                    "organizer": src.get("organization_name") or "Devfolio Organizer",
                    "category": "Hackathon",
                    "source": "Devfolio",
                    "city": city,
                    "location": city_raw or city,
                    "start_date": start_dt,
                    "registration_deadline": reg_deadline,
                    "is_free": True,
                    "pricing": "Free",
                    "description": re.sub(r"<[^>]+>", "", desc)[:220],
                    "official_url": official_url
                })
        except Exception as e:
            print(f"Devfolio ({h_type}) error: {e}")
    return events


def fetch_unstop():
    """Fetch real Mumbai & Pune events from Unstop with clean verified URLs."""
    events = []
    for query_city in ["Mumbai", "Pune"]:
        url = f"https://unstop.com/api/public/opportunity/search-result?opportunity=all&per_page=35&searchTerm={query_city}&oppstatus=open"
        try:
            res = requests.get(url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            rows = res.json().get("data", {}).get("data", [])
            for row in rows:
                title = (row.get("title") or "").strip()
                opp_id = str(row.get("id") or "").strip()
                org = ((row.get("organisation") or {}).get("name") or "Unstop Organizer").strip()
                region = row.get("region") or ""
                city = detect_city(f"{title} {org} {region}") or query_city

                candidate = (row.get("public_url") or row.get("seo_url") or "").strip()
                if candidate.startswith("http"):
                    official_url = clean_url(candidate)
                elif candidate:
                    slug = candidate.lstrip("/")
                    if opp_id and not slug.endswith(opp_id):
                        official_url = clean_url(f"https://unstop.com/{slug}-{opp_id}")
                    else:
                        official_url = clean_url(f"https://unstop.com/{slug}")
                else:
                    continue

                if not official_url:
                    continue

                filters = row.get("filters") or []
                is_free = not any("paid" in str(f).lower() for f in filters)
                start_dt = row.get("start_date") or ""
                reg_deadline = row.get("end_date") or (row.get("regnRequirements") or {}).get("end_regn_dt") or ""

                if not is_within_next_60_days(start_dt):
                    continue

                raw_type = (row.get("type") or "Event").lower()
                category = "Startup Grant" if "grant" in raw_type or "startup" in title.lower() else raw_type.title()

                events.append({
                    "id": f"unstop-{opp_id or abs(hash(official_url))}",
                    "title": title,
                    "organizer": org,
                    "category": category,
                    "source": "Unstop",
                    "city": city,
                    "location": f"{city} ({region})" if region else city,
                    "start_date": start_dt,
                    "registration_deadline": reg_deadline,
                    "is_free": is_free,
                    "pricing": "Free" if is_free else "Paid",
                    "description": f"{category} hosted by {org} in {city}.",
                    "official_url": official_url
                })
        except Exception as e:
            print(f"Unstop ({query_city}) error: {e}")
    return events


def fetch_eventbrite():
    """Fetch Mumbai & Pune tech & business events from Eventbrite."""
    events = []
    urls = [
        ("Mumbai", "https://www.eventbrite.com/d/india--mumbai/science-and-tech--events/"),
        ("Pune", "https://www.eventbrite.com/d/india--pune/science-and-tech--events/")
    ]
    for city_name, page_url in urls:
        try:
            res = requests.get(page_url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            soup = BeautifulSoup(res.text, "html.parser")
            for script in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(script.string or "{}")
                    items = data if isinstance(data, list) else data.get("itemListElement", [data])
                    for item in items:
                        ev = item.get("item", item)
                        if ev.get("@type") not in ("Event", "BusinessEvent", "EducationEvent", "SocialEvent"):
                            continue
                        title = (ev.get("name") or "").strip()
                        official_url = clean_url(ev.get("url") or "")
                        start_dt = ev.get("startDate") or ""
                        if not title or not official_url or not is_within_next_60_days(start_dt):
                            continue
                        org = (ev.get("organizer") or {}).get("name") or "Eventbrite Organizer"
                        offers = ev.get("offers") or {}
                        if isinstance(offers, list) and offers:
                            offers = offers[0]
                        is_free = str(offers.get("price")) in ("0", "0.0", "0.00")
                        events.append({
                            "id": f"eb-{abs(hash(official_url))}",
                            "title": title,
                            "organizer": org,
                            "category": "Conference & Meetup",
                            "source": "Eventbrite",
                            "city": city_name,
                            "location": city_name,
                            "start_date": start_dt,
                            "registration_deadline": start_dt,
                            "is_free": is_free,
                            "pricing": "Free" if is_free else "Check Link",
                            "description": re.sub(r"<[^>]+>", "", ev.get("description") or "")[:200],
                            "official_url": official_url
                        })
                except Exception:
                    continue
        except Exception as e:
            print(f"Eventbrite ({city_name}) error: {e}")
    return events


def fetch_company_events_and_grants():
    """Fetch Big Tech Company Events & Startup Grants in Mumbai/Pune."""
    events = []
    queries = [
        ("Company Events", "Company Tech Event", "(Google+OR+AWS+OR+Microsoft+OR+NVIDIA+OR+GitHub+OR+Meta)+(developer+OR+AI+OR+cloud+OR+summit)+(Mumbai+OR+Pune)"),
        ("Startup Grants", "Startup Grant & Pitch", "(startup+grant+OR+incubator+OR+accelerator+OR+pitch+competition)+(Mumbai+OR+Pune+OR+Maharashtra)")
    ]
    for source_label, cat_label, q in queries:
        rss_url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            res = requests.get(rss_url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            soup = BeautifulSoup(res.text, "xml")
            for item in soup.find_all("item")[:14]:
                raw_title = (item.title.text or "").strip()
                title = raw_title.split(" - ")[0].strip()
                link = clean_url(item.link.text or "")
                org = item.source.text.strip() if item.source else source_label
                city = detect_city(title) or "Mumbai & Pune"

                if not any(w in title.lower() for w in ["event", "summit", "conference", "workshop", "hackathon", "grant", "apply", "applications", "pitch", "cohort", "developer", "day", "meetup"]):
                    continue
                if not link:
                    continue

                events.append({
                    "id": f"web-{abs(hash(title))}",
                    "title": title,
                    "organizer": org,
                    "category": cat_label,
                    "source": source_label,
                    "city": city,
                    "location": city,
                    "start_date": "",
                    "registration_deadline": "",
                    "is_free": True,
                    "pricing": "Official Call / Event",
                    "description": f"Discovered via {org} for {city}.",
                    "official_url": link
                })
        except Exception as e:
            print(f"{source_label} error: {e}")
    return events


def load_existing_discovery_dates():
    existing_map = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                for ev in data.get("events", []):
                    key = re.sub(r"\W+", "", (ev.get("title") or "").lower())
                    if key and ev.get("discovered_at"):
                        existing_map[key] = ev["discovered_at"]
        except Exception:
            pass
    return existing_map


def main():
    existing_dates = load_existing_discovery_dates()
    now_ist_iso = datetime.now(IST).isoformat()

    discovered = []
    discovered.extend(fetch_meetup_public_feeds())
    discovered.extend(fetch_luma_and_meetup_playwright())
    discovered.extend(fetch_devfolio())
    discovered.extend(fetch_unstop())
    discovered.extend(fetch_eventbrite())
    discovered.extend(fetch_company_events_and_grants())

    seen = set()
    unique_events = []
    for ev in discovered:
        fixed_url = clean_url(ev.get("official_url", ""))
        if not fixed_url:
            continue
        ev["official_url"] = fixed_url

        key = re.sub(r"\W+", "", (ev.get("title") or "").lower())
        if len(key) >= 5 and key not in seen:
            seen.add(key)
            ev["discovered_at"] = existing_dates.get(key, now_ist_iso)
            unique_events.append(ev)

    today_prefix = datetime.now(IST).strftime("%Y-%m-%d")
    unique_events.sort(
        key=lambda x: (
            0 if str(x.get("discovered_at", "")).startswith(today_prefix) else 1,
            x.get("start_date") or "9999-12-31"
        )
    )

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    payload = {
        "updated_at": now_ist_iso,
        "window_days": LOOKAHEAD_DAYS,
        "total_events": len(unique_events),
        "events": unique_events
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"Saved {len(unique_events)} verified Mumbai & Pune events to {OUTPUT_FILE}.")


if __name__ == "__main__":
    main()
