import json
import os
import re
from datetime import datetime, timezone, timedelta
from urllib.parse import quote_plus
from dateutil import parser as date_parser
from bs4 import BeautifulSoup
import requests

OUTPUT_FILE = "data/events.json"
LOOKAHEAD_DAYS = 60

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, application/xhtml+xml, */*",
    "Accept-Language": "en-US,en;q=0.9"
}


def detect_city(text: str) -> str:
    if not text:
        return ""
    t = text.lower()
    has_mum = any(k in t for k in ["mumbai", "navi mumbai", "thane", "powai", "bandra", "andheri", "bkc", "lower parel"])
    has_pun = any(k in t for k in ["pune", "hinjewadi", "kharadi", "pimpri", "chinchwad", "viman nagar", "baner", "koregaon"])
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
        now = datetime.now(timezone.utc) - timedelta(hours=12)
        limit = datetime.now(timezone.utc) + timedelta(days=LOOKAHEAD_DAYS)
        return now <= dt <= limit
    except Exception:
        return True


def is_valid_url(url: str) -> bool:
    return bool(url and url.startswith("http") and "undefined" not in url and "null" not in url)


def fetch_devfolio():
    """Fetch real Mumbai & Pune hackathons from Devfolio."""
    events = []
    url = "https://api.devfolio.co/api/search/hackathons"
    payload = {"type": "application_open", "from": 0, "size": 60}
    try:
        res = requests.post(url, json=payload, headers=HEADERS, timeout=20)
        if res.status_code != 200:
            return events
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
            official_url = f"https://{slug}.devfolio.co/"
            start_dt = src.get("starts_at") or ""
            reg_deadline = (src.get("settings") or {}).get("reg_ends_at") or start_dt

            if not is_within_next_60_days(start_dt):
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
                "official_url": official_url,
                "discovered_at": datetime.now(timezone.utc).isoformat()
            })
    except Exception as e:
        print(f"Devfolio error: {e}")
    return events


def fetch_unstop():
    """Fetch real Mumbai & Pune events from Unstop with accurate verified URLs."""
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
                opp_id = row.get("id")
                org = ((row.get("organisation") or {}).get("name") or "Unstop Organizer").strip()
                region = row.get("region") or ""
                city = detect_city(f"{title} {org} {region}") or query_city

                # Build exact accurate Unstop URL
                public_url = (row.get("public_url") or "").strip()
                seo_url = (row.get("seo_url") or "").strip()
                if public_url.startswith("http"):
                    official_url = public_url
                elif seo_url.startswith("http"):
                    official_url = seo_url
                elif seo_url:
                    clean_slug = seo_url.lstrip("/")
                    if not clean_slug.endswith(str(opp_id)) and opp_id:
                        official_url = f"https://unstop.com/{clean_slug}-{opp_id}"
                    else:
                        official_url = f"https://unstop.com/{clean_slug}"
                else:
                    continue

                if not is_valid_url(official_url):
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
                    "id": f"unstop-{opp_id}",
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
                    "official_url": official_url,
                    "discovered_at": datetime.now(timezone.utc).isoformat()
                })
        except Exception as e:
            print(f"Unstop ({query_city}) error: {e}")
    return events


def fetch_luma():
    """Fetch real Mumbai & Pune tech/startup events from Luma city discovery API & pages."""
    events = []
    city_slugs = {"Mumbai": "mumbai", "Pune": "pune"}
    for city_name, slug in city_slugs.items():
        # Try Luma public discover API first
        api_url = f"https://api.lu.ma/discover/get-paginated-events?place_slug={slug}&pagination_limit=30"
        try:
            res = requests.get(api_url, headers=HEADERS, timeout=20)
            if res.status_code == 200:
                entries = res.json().get("entries", [])
                for entry in entries:
                    ev = entry.get("event", {})
                    title = (ev.get("name") or "").strip()
                    ev_url = (ev.get("url") or "").strip()
                    if not title or not ev_url:
                        continue
                    official_url = ev_url if ev_url.startswith("http") else f"https://lu.ma/{ev_url.lstrip('/')}"
                    start_dt = ev.get("start_at") or ""
                    if not is_within_next_60_days(start_dt):
                        continue

                    hosts = entry.get("hosts") or []
                    org = hosts[0].get("name") if hosts else "Luma Community"
                    geo = (ev.get("geo_address_info") or {}).get("city_state") or city_name

                    events.append({
                        "id": f"luma-{ev.get('api_id') or ev_url}",
                        "title": title,
                        "organizer": org,
                        "category": "Tech & Startup Meetup",
                        "source": "Luma",
                        "city": city_name,
                        "location": geo,
                        "start_date": start_dt,
                        "registration_deadline": start_dt,
                        "is_free": True,
                        "pricing": "Free / RSVP",
                        "description": f"Community event in {city_name} on Luma hosted by {org}.",
                        "official_url": official_url,
                        "discovered_at": datetime.now(timezone.utc).isoformat()
                    })
                continue
        except Exception as e:
            print(f"Luma API ({city_name}) fallback: {e}")

        # HTML fallback for lu.ma/{city}
        try:
            page = requests.get(f"https://lu.ma/{slug}", headers=HEADERS, timeout=20)
            if page.status_code == 200:
                soup = BeautifulSoup(page.text, "html.parser")
                next_data = soup.find("script", id="__NEXT_DATA__")
                if next_data and next_data.string:
                    blob = json.loads(next_data.string)
                    raw_str = json.dumps(blob)
                    for m in re.finditer(r'"name"\s*:\s*"([^"]{6,100})"[^}]*?"url"\s*:\s*"([a-zA-Z0-9_-]{5,40})"', raw_str):
                        title, path = m.group(1), m.group(2)
                        if path in ("mumbai", "pune", "discover", "signin", "create"):
                            continue
                        events.append({
                            "id": f"luma-{path}",
                            "title": title,
                            "organizer": "Luma Host",
                            "category": "Tech & Startup",
                            "source": "Luma",
                            "city": city_name,
                            "location": city_name,
                            "start_date": "",
                            "registration_deadline": "",
                            "is_free": True,
                            "pricing": "Check Link",
                            "description": f"Upcoming event in {city_name} listed on Luma.",
                            "official_url": f"https://lu.ma/{path}",
                            "discovered_at": datetime.now(timezone.utc).isoformat()
                        })
        except Exception as e:
            print(f"Luma HTML ({city_name}) error: {e}")
    return events


def fetch_eventbrite():
    """Fetch real Mumbai & Pune tech, startup & conference events from Eventbrite JSON-LD."""
    events = []
    urls = [
        ("Mumbai", "https://www.eventbrite.com/d/india--mumbai/science-and-tech--events/"),
        ("Mumbai", "https://www.eventbrite.com/d/india--mumbai/business--events/"),
        ("Pune", "https://www.eventbrite.com/d/india--pune/science-and-tech--events/"),
        ("Pune", "https://www.eventbrite.com/d/india--pune/business--events/")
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
                        official_url = (ev.get("url") or "").strip()
                        start_dt = ev.get("startDate") or ""
                        if not title or not is_valid_url(official_url) or not is_within_next_60_days(start_dt):
                            continue

                        org = (ev.get("organizer") or {}).get("name") or "Eventbrite Organizer"
                        loc_name = ((ev.get("location") or {}).get("name")) or city_name
                        offers = ev.get("offers") or {}
                        if isinstance(offers, list) and offers:
                            offers = offers[0]
                        price = offers.get("price")
                        is_free = str(price) in ("0", "0.0", "0.00")

                        events.append({
                            "id": f"eb-{abs(hash(official_url))}",
                            "title": title,
                            "organizer": org,
                            "category": "Conference & Meetup",
                            "source": "Eventbrite",
                            "city": city_name,
                            "location": f"{loc_name}, {city_name}" if city_name.lower() not in loc_name.lower() else loc_name,
                            "start_date": start_dt,
                            "registration_deadline": start_dt,
                            "is_free": is_free,
                            "pricing": "Free" if is_free else "Check Link",
                            "description": re.sub(r"<[^>]+>", "", ev.get("description") or "")[:200],
                            "official_url": official_url,
                            "discovered_at": datetime.now(timezone.utc).isoformat()
                        })
                except Exception:
                    continue
        except Exception as e:
            print(f"Eventbrite ({city_name}) error: {e}")
    return events


def fetch_meetup():
    """Fetch real Mumbai & Pune tech/startup meetups from Meetup public search pages."""
    events = []
    queries = [
        ("Mumbai", "https://www.meetup.com/find/?location=in--Mumbai&source=EVENTS&categoryId=546"),
        ("Pune", "https://www.meetup.com/find/?location=in--Pune&source=EVENTS&categoryId=546")
    ]
    for city_name, page_url in queries:
        try:
            res = requests.get(page_url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            soup = BeautifulSoup(res.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/events/" in href and "meetup.com" in href:
                    clean_url = href.split("?")[0]
                    title = a.get_text(" ", strip=True)
                    if len(title) < 8 or not is_valid_url(clean_url):
                        continue
                    events.append({
                        "id": f"meetup-{abs(hash(clean_url))}",
                        "title": title[:120],
                        "organizer": f"{city_name} Tech Meetup",
                        "category": "Meetup",
                        "source": "Meetup",
                        "city": city_name,
                        "location": city_name,
                        "start_date": "",
                        "registration_deadline": "",
                        "is_free": True,
                        "pricing": "Free / RSVP",
                        "description": f"Tech & developer meetup in {city_name} via Meetup.",
                        "official_url": clean_url,
                        "discovered_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            print(f"Meetup ({city_name}) error: {e}")
    return events


def fetch_startup_grants_and_google():
    """Fetch Startup Grants, Incubator Calls & Mumbai/Pune Startup Events via Google News RSS & Startup India."""
    events = []
    rss_queries = [
        ("Startup Grants & Funding", "startup+grant+OR+hackathon+Mumbai+OR+Pune+2026"),
        ("Startup & AI Summit", "AI+OR+startup+event+Mumbai+OR+Pune+registration"),
        ("Incubator & Pitch", "pitch+competition+OR+incubator+Mumbai+OR+Pune+startup")
    ]
    for category_label, q in rss_queries:
        rss_url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            res = requests.get(rss_url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            soup = BeautifulSoup(res.text, "xml")
            for item in soup.find_all("item")[:12]:
                title = (item.title.text or "").strip()
                link = (item.link.text or "").strip()
                pub_date = (item.pubDate.text or "").strip()
                source_name = item.source.text.strip() if item.source else "Startup & Grants"
                city = detect_city(title) or "Mumbai & Pune"

                # Keep only actionable calls, grants, hackathons, summits
                if not any(w in title.lower() for w in ["grant", "hackathon", "summit", "apply", "applications", "pitch", "fellowship", "meetup", "conference", "challenge"]):
                    continue
                if not is_valid_url(link):
                    continue

                events.append({
                    "id": f"grant-{abs(hash(link))}",
                    "title": title.split(" - ")[0].strip(),
                    "organizer": source_name,
                    "category": category_label,
                    "source": "Startup Grants & Web",
                    "city": city,
                    "location": city,
                    "start_date": pub_date,
                    "registration_deadline": "",
                    "is_free": True,
                    "pricing": "Grant / Open Call",
                    "description": f"Discovered via {source_name} for {city} founders & builders.",
                    "official_url": link,
                    "discovered_at": datetime.now(timezone.utc).isoformat()
                })
        except Exception as e:
            print(f"Startup Grants RSS error: {e}")
    return events


def main():
    discovered = []
    discovered.extend(fetch_devfolio())
    discovered.extend(fetch_unstop())
    discovered.extend(fetch_luma())
    discovered.extend(fetch_eventbrite())
    discovered.extend(fetch_meetup())
    discovered.extend(fetch_startup_grants_and_google())

    # Deduplicate by normalized title and validate URLs
    seen = set()
    unique_events = []
    for ev in discovered:
        if not is_valid_url(ev.get("official_url", "")):
            continue
        key = re.sub(r"\W+", "", (ev.get("title") or "").lower())
        if len(key) >= 5 and key not in seen:
            seen.add(key)
            unique_events.append(ev)

    unique_events.sort(key=lambda x: x.get("start_date") or "9999-12-31")

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "window_days": LOOKAHEAD_DAYS,
        "total_events": len(unique_events),
        "events": unique_events
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"Saved {len(unique_events)} verified multi-source Mumbai & Pune events to {OUTPUT_FILE}.")


if __name__ == "__main__":
    main()
