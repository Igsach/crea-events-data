import json
import os
import re
from datetime import datetime, timezone
import requests

OUTPUT_FILE = "data/events.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
}

def detect_city(text: str) -> str:
    t = (text or "").lower()
    has_mum = any(k in t for k in ["mumbai", "navi mumbai", "thane", "powai", "bandra", "andheri", "kalyan", "dombivli"])
    has_pun = any(k in t for k in ["pune", "hinjewadi", "kharadi", "baner", "viman nagar", "pimpri"])
    if has_mum and has_pun:
        return "Mumbai & Pune"
    if has_mum:
        return "Mumbai"
    if has_pun:
        return "Pune"
    return ""

def fetch_devfolio():
    """Fetch real Mumbai & Pune hackathons from Devfolio public search API."""
    events = []
    try:
        url = "https://api.devfolio.co/api/search/hackathons"
        payload = {"type": "application_open", "from": 0, "size": 50}
        res = requests.post(url, json=payload, headers=HEADERS, timeout=20)
        if res.status_code != 200:
            return events

        hits = res.json().get("hits", {}).get("hits", [])
        for item in hits:
            src = item.get("_source", {})
            title = src.get("name", "").strip()
            city_raw = src.get("city", "") or src.get("location", "")
            desc = src.get("tagline", "") or src.get("description", "")
            city = detect_city(f"{title} {city_raw} {desc}")
            if not city:
                continue

            slug = src.get("slug", "")
            official_url = f"https://{slug}.devfolio.co/" if slug else "https://devfolio.co/hackathons"

            events.append({
                "id": f"devfolio-{slug or title[:20]}",
                "title": title,
                "organizer": src.get("organization_name") or "Devfolio Community",
                "category": "Hackathon",
                "source": "Devfolio",
                "city": city,
                "location": city_raw or city,
                "start_date": src.get("starts_at", ""),
                "registration_deadline": src.get("settings", {}).get("reg_ends_at", "") or src.get("starts_at", ""),
                "is_free": True,
                "pricing": "Free",
                "description": re.sub(r"<[^>]+>", "", desc)[:220],
                "official_url": official_url,
                "discovered_at": datetime.now(timezone.utc).isoformat()
            })
    except Exception as e:
        print(f"Devfolio fetch warning: {e}")
    return events

def fetch_unstop():
    """Fetch real Mumbai & Pune competitions, hackathons & workshops from Unstop public API."""
    events = []
    for city_query in ["Mumbai", "Pune"]:
        try:
            url = f"https://unstop.com/api/public/opportunity/search-result?opportunity=all&per_page=30&searchTerm={city_query}&oppstatus=open"
            res = requests.get(url, headers=HEADERS, timeout=20)
            if res.status_code != 200:
                continue

            rows = res.json().get("data", {}).get("data", [])
            for row in rows:
                title = (row.get("title") or "").strip()
                org = (row.get("organisation", {}) or {}).get("name") or "Unstop Organizer"
                region = row.get("region") or ""
                loc_str = f"{title} {region} {city_query}"
                city = detect_city(loc_str) or city_query

                seo_url = row.get("seo_url") or ""
                official_url = f"https://unstop.com/{seo_url.lstrip('/')}" if seo_url else "https://unstop.com"

                filters = row.get("filters") or []
                is_free = True
                for f in filters:
                    if "paid" in str(f).lower():
                        is_free = False

                events.append({
                    "id": f"unstop-{row.get('id')}",
                    "title": title,
                    "organizer": org,
                    "category": (row.get("type") or "Event").title(),
                    "source": "Unstop",
                    "city": city,
                    "location": f"{city} ({region})" if region else city,
                    "start_date": row.get("start_date") or "",
                    "registration_deadline": row.get("end_date") or row.get("regnRequirements", {}).get("end_regn_dt") or "",
                    "is_free": is_free,
                    "pricing": "Free" if is_free else "Paid",
                    "description": f"{row.get('type', 'Opportunity').title()} hosted by {org} in {city}.",
                    "official_url": official_url,
                    "discovered_at": datetime.now(timezone.utc).isoformat()
                })
        except Exception as e:
            print(f"Unstop ({city_query}) fetch warning: {e}")
    return events

def main():
    print("Starting real Mumbai & Pune event discovery...")
    discovered = []
    discovered.extend(fetch_devfolio())
    discovered.extend(fetch_unstop())

    # Deduplicate by normalized title
    seen = set()
    unique_events = []
    for ev in discovered:
        key = re.sub(r"\W+", "", ev["title"].lower())
        if key and key not in seen:
            seen.add(key)
            unique_events.append(ev)

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_events": len(unique_events),
        "events": unique_events
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"Saved {len(unique_events)} real Mumbai & Pune events to {OUTPUT_FILE}.")

if __name__ == "__main__":
    main()
