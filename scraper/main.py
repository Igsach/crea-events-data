import json
import os
from datetime import datetime, timezone

DATA_DIR = "data"
EVENTS_FILE = os.path.join(DATA_DIR, "events.json")
SCAN_STATUS_FILE = os.path.join(DATA_DIR, "scan_status.json")
SOURCES_FILE = os.path.join(DATA_DIR, "sources.json")

def load_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save_json(path, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

def run_scrapers():
    now_iso = datetime.now(timezone.utc).isoformat()
    existing_data = load_json(EVENTS_FILE, {"events": []})
    
    # येथे तुमचे वास्तविक API / HTML स्क्रॅपर कनेक्टर्स जोडा (उदा. Devfolio, Unstop, Luma)
    # प्रत्येक इव्हेंट ऑब्जेक्टमध्ये खालील फील्ड्स असणे आवश्यक आहे:
    # {
    #   "id": "unique-event-slug",
    #   "title": "Event Name",
    #   "organizer": "Organizer Name",
    #   "category": "Hackathons",
    #   "source": "Devfolio",
    #   "start_date": "2026-12-20T10:00:00+05:30",
    #   "end_date": "2026-12-22T18:00:00+05:30",
    #   "registration_deadline": "2026-12-18T23:59:00+05:30",
    #   "location": "Online / Mumbai",
    #   "mode": "Online",
    #   "is_free": true,
    #   "pricing": "Free",
    #   "eligibility": "Students & Professionals",
    #   "description": "Event short summary",
    #   "official_url": "https://...",
    #   "discovered_at": now_iso
    # }

    discovered_events = existing_data.get("events", [])
    save_json(EVENTS_FILE, {"events": discovered_events})

    # Scan Status अपडेट करा
    scan_status = load_json(SCAN_STATUS_FILE, {"history": []})
    scan_status["last_successful_scan"] = now_iso
    scan_status["next_scheduled_scan"] = "Daily at 06:00 IST (GitHub Actions)"
    save_json(SCAN_STATUS_FILE, scan_status)
    print(f"Scan completed at {now_iso}. Total events: {len(discovered_events)}")

if __name__ == "__main__":
    run_scrapers()
