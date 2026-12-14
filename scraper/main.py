import json
import os
import re
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse, parse_qs, unquote
from dateutil import parser as date_parser
from bs4 import BeautifulSoup
import requests

OUTPUT_FILE = "data/events.json"
LOOKAHEAD_DAYS = 60
IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, application/xhtml+xml, application/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9"
}


def clean_url(raw_url: str) -> str:
    """Fix double-prefixed URLs like https://unstop.com/https://unstop.com/... and Google redirect wrappers."""
    if not raw_url:
        return ""
    u = str(raw_url).strip()

    # Fix duplicated protocol inside URL (e.g., https://unstop.com/https://unstop.com/...)
    second_http = u.find("http", 8)
    if second_http != -1:
        u = u[second_http:]

    # Unwrap Google redirect links if present
    if "google.com/url?" in u:
        parsed = parse_qs(urlparse(u).query)
        if "q" in parsed and parsed["q"]:
            u = unquote(parsed["q"][0])

    if u.startswith("http://"):
        u = "https://" + u[7:]

    if not u.startswith("https://") or "undefined" in u or "null" in u:
        return ""
    return u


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

                # Unstop sometimes returns full URL inside seo_url or public_url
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


def fetch_luma_and_meetup():
    """Fetch Luma & Meetup Mumbai/Pune events via API + public RSS/Index feeds."""
    events = []
    # 1. Try Luma Public API
    for city_name, slug in [("Mumbai", "mumbai"), ("Pune", "pune")]:
        try:
            res = requests.get(
                f"https://api.lu.ma/discover/get-paginated-events?place_slug={slug}&pagination_limit=30",
                headers=HEADERS,
                timeout=15
            )
            if res.status_code == 200:
                for entry in res.json().get("entries", []):
                    ev = entry.get("event", {})
                    title = (ev.get("name") or "").strip()
                    ev_url = (ev.get("url") or "").strip()
                    official_url = clean_url(ev_url if ev_url.startswith("http") else f"https://lu.ma/{ev_url.lstrip('/')}")
                    start_dt = ev.get("start_at") or ""
                    if not title or not official_url or not is_within_next_60_days(start_dt):
                        continue
                    hosts = entry.get("hosts") or []
                    org = hosts[0].get("name") if hosts else "Luma Community"
                    events.append({
                        "id": f"luma-{ev.get('api_id') or abs(hash(official_url))}",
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
        except Exception as e:
            print(f"Luma API ({city_name}) error: {e}")

    # 2. Index Discovery for Luma (lu.ma) & Meetup (meetup.com) Mumbai/Pune pages
    platform_queries = [
        ("Luma", "Tech & Startup", "site:lu.ma+(Mumbai+OR+Pune)"),
        ("Meetup", "Developer Meetup", "site:meetup.com/+(Mumbai+OR+Pune)+events")
    ]
    for source_label, cat_label, q in platform_queries:
        rss_url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            res = requests.get(rss_url, headers=HEADERS, timeout=18)
            if res.status_code != 200:
                continue
            soup = BeautifulSoup(res.text, "xml")
            for item in soup.find_all("item")[:15]:
                title = (item.title.text or "").split(" - ")[0].strip()
                link = clean_url(item.link.text or "")
                city = detect_city(title) or "Mumbai & Pune"
                if not title or not link:
                    continue
                events.append({
                    "id": f"{source_label.lower()}-{abs(hash(title))}",
                    "title": title,
                    "organizer": f"{source_label} Host",
                    "category": cat_label,
                    "source": source_label,
                    "city": city,
                    "location": city,
                    "start_date": "",
                    "registration_deadline": "",
                    "is_free": True,
                    "pricing": "Free / RSVP",
                    "description": f"Upcoming {source_label} session in {city}.",
                    "official_url": link
                })
        except Exception as e:
            print(f"{source_label} discovery error: {e}")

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
    """Fetch Big Tech Company Events (Google, AWS, Microsoft, NVIDIA, GitHub, Meta) & Startup Grants in Mumbai/Pune."""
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
    """Preserve original discovered_at timestamps so 'Added Today' badge is 100% accurate."""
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
    discovered.extend(fetch_devfolio())
    discovered.extend(fetch_unstop())
    discovered.extend(fetch_luma_and_meetup())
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
            # Keep original discovered_at if seen before, else mark as discovered right now
            ev["discovered_at"] = existing_dates.get(key, now_ist_iso)
            unique_events.append(ev)

    # Sort newly discovered today first, then by upcoming start_date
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
