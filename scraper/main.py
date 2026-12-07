import json
import os
import re
from datetime import datetime, timezone, timedelta
from dateutil import parser as date_parser
import requests

OUTPUT_FILE = "data/events.json"
LOOKAHEAD_DAYS = 60  # Fetch events happening within the next 60 days

# ... existing code ...
    if has_pun:
        return "Pune"
    return ""

def is_within_next_60_days(date_str: str) -> bool:
    """Ensure the event is upcoming and within the next 60 days so there is time to register."""
    if not date_str:
        return True  # Keep if date is TBA
    try:
        dt = date_parser.parse(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc) - timedelta(hours=12)
        limit = datetime.now(timezone.utc) + timedelta(days=LOOKAHEAD_DAYS)
        return now <= dt <= limit
    except Exception:
        return True

def fetch_devfolio():
    """Fetch real Mumbai & Pune hackathons from Devfolio public search API."""
# ... existing code ...
            slug = src.get("slug", "")
            official_url = f"https://{slug}.devfolio.co/" if slug else "https://devfolio.co/hackathons"
            start_dt = src.get("starts_at", "")
            reg_deadline = src.get("settings", {}).get("reg_ends_at", "") or start_dt

            if not is_within_next_60_days(start_dt):
                continue

            events.append({
                "id": f"devfolio-{slug or title[:20]}",
                "title": title,
                "organizer": src.get("organization_name") or "Devfolio Community",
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
# ... existing code ...
                filters = row.get("filters") or []
                is_free = True
                for f in filters:
                    if "paid" in str(f).lower():
                        is_free = False

                start_dt = row.get("start_date") or ""
                reg_deadline = row.get("end_date") or row.get("regnRequirements", {}).get("end_regn_dt") or ""

                if not is_within_next_60_days(start_dt):
                    continue

                events.append({
                    "id": f"unstop-{row.get('id')}",
                    "title": title,
                    "organizer": org,
                    "category": (row.get("type") or "Event").title(),
                    "source": "Unstop",
                    "city": city,
                    "location": f"{city} ({region})" if region else city,
                    "start_date": start_dt,
                    "registration_deadline": reg_deadline,
                    "is_free": is_free,
                    "pricing": "Free" if is_free else "Paid",
                    "description": f"{row.get('type', 'Opportunity').title()} hosted by {org} in {city}.",
                    "official_url": official_url,
                    "discovered_at": datetime.now(timezone.utc).isoformat()
                })
        except Exception as e:
# ... existing code ...
    # Deduplicate by normalized title and sort soonest first
    seen = set()
    unique_events = []
    for ev in discovered:
        key = re.sub(r"\W+", "", ev["title"].lower())
        if key and key not in seen:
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

    print(f"Saved {len(unique_events)} real Mumbai & Pune events (next {LOOKAHEAD_DAYS} days) to {OUTPUT_FILE}.")

if __name__ == "__main__":
    main()
