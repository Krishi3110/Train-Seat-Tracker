import json
import os
from datetime import datetime, timedelta, date
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo # For older pythons, though user confirmed 3.9+

IST = ZoneInfo("Asia/Kolkata")

def get_ist_today():
    return datetime.now(IST).date()

def load_json(filepath):
    """Loads a JSON file. A missing or corrupt file yields {} instead of crashing the daemon."""
    if not os.path.exists(filepath):
        return {}
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        bad = filepath + ".corrupt"
        try:
            os.replace(filepath, bad)
        except OSError:
            pass
        return {}

def save_json(filepath, data):
    """Atomically saves JSON: write a temp file then rename, so a crash mid-write can't corrupt it."""
    tmp = filepath + ".tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, filepath)

def migrate_config_quota(config_path):
    """Automatically retrofits existing trips with the GN quota if missing."""
    config = load_json(config_path)
    if not config:
        return
        
    changed = False
    for t_type in ["recurring_trips", "one_time_trips"]:
        for trip in config.get(t_type, []):
            if "quota" not in trip:
                trip["quota"] = "GN"
                changed = True
                
    if changed:
        save_json(config_path, config)

def clean_expired_trips(config_path):
    """Removes one_time_trips that have already passed."""
    config = load_json(config_path)
    if not config or "one_time_trips" not in config:
        return

    today = get_ist_today()
    valid_trips = []
    
    for trip in config["one_time_trips"]:
        try:
            trip_date = datetime.strptime(trip["exact_date"], "%Y-%m-%d").date()
            if trip_date >= today:
                valid_trips.append(trip)
        except (ValueError, KeyError, TypeError):
            pass  # drop malformed entries

    if len(valid_trips) != len(config["one_time_trips"]):
        config["one_time_trips"] = valid_trips
        save_json(config_path, config)

def get_target_dates(days_of_week, window_days=60):
    """
    Returns a list of datetime.date objects for the given days_of_week 
    within the next `window_days`.
    """
    day_name_to_num = {
        "Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3,
        "Friday": 4, "Saturday": 5, "Sunday": 6
    }
    
    target_weekdays = [day_name_to_num[day] for day in days_of_week if day in day_name_to_num]
    
    today = get_ist_today()
    target_dates = []
    
    for i in range(window_days):
        current_day = today + timedelta(days=i)
        if current_day.weekday() in target_weekdays:
            target_dates.append(current_day)
            
    return target_dates
