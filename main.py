import os
import time
import re
import traceback
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

from utils import load_json, save_json, clean_expired_trips, get_target_dates, migrate_config_quota
from api_client import TrainAPIClient, TelegramNotifier

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
STATE_PATH = os.path.join(os.path.dirname(__file__), "state.json")
CRASH_LOG_PATH = os.path.join(os.path.dirname(__file__), "crash_log.txt")
IST = ZoneInfo("Asia/Kolkata")

def parse_time(time_str):
    return datetime.strptime(time_str, "%H:%M").time()

def is_within_window(time_str, window):
    if not time_str or not window:
        return True
    try:
        t = parse_time(time_str)
        start = parse_time(window.get("start", "00:00"))
        end = parse_time(window.get("end", "23:59"))
        return start <= t <= end
    except ValueError:
        return True

def handle_chat_step(notifier, text, session, config):
    """Progresses the state machine for adding trips with strict validation."""
    step = session.get("step")
    draft = session.get("draft", {})
    trip_type = session.get("type")
    
    if step == "WAITING_TRAIN":
        if not (len(text) == 5 and text.isdigit()):
            notifier.send_message("❌ Invalid format. Please enter a 5-digit train number:")
            return False
        draft["train_number"] = text
        session["step"] = "WAITING_SRC"
        notifier.send_message("Got it. Enter the source station code (e.g., CSMT):")
        
    elif step == "WAITING_SRC":
        if not (2 <= len(text) <= 4 and text.isalpha()):
            notifier.send_message("❌ Invalid format. Station codes must be 2-4 letters (e.g., CSMT):")
            return False
        draft["source"] = text.upper()
        session["step"] = "WAITING_DEST"
        notifier.send_message("Enter the destination station code (e.g., PUNE):")
        
    elif step == "WAITING_DEST":
        if not (2 <= len(text) <= 4 and text.isalpha()):
            notifier.send_message("❌ Invalid format. Station codes must be 2-4 letters:")
            return False
        draft["destination"] = text.upper()
        if trip_type == "recurring_trips":
            session["step"] = "WAITING_DAYS"
            notifier.send_message("Enter the days of the week, comma-separated (e.g., Friday,Sunday):")
        else:
            session["step"] = "WAITING_DATE"
            notifier.send_message("Enter the exact date (DD-MM-YYYY):")
            
    elif step == "WAITING_DAYS":
        valid_days = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}
        days = [d.strip().capitalize() for d in text.split(",")]
        if not all(d in valid_days for d in days):
            notifier.send_message("❌ Invalid days. Please enter valid days of the week, comma-separated:")
            return False
        draft["days_of_week"] = days
        session["step"] = "WAITING_TIME"
        notifier.send_message("Enter time window (e.g. 15:00-19:00) or type ALL:")
        
    elif step == "WAITING_DATE":
        try:
            trip_date = datetime.strptime(text, "%d-%m-%Y").replace(tzinfo=IST).date()
            if trip_date < datetime.now(IST).date():
                notifier.send_message("❌ Date cannot be in the past. Enter a future date (DD-MM-YYYY):")
                return False
            draft["exact_date"] = trip_date.strftime("%Y-%m-%d")
            session["step"] = "WAITING_TIME"
            notifier.send_message("Enter time window (e.g. 15:00-19:00) or type ALL:")
        except ValueError:
            notifier.send_message("❌ Invalid format. Please use DD-MM-YYYY:")
            return False
        
    elif step == "WAITING_TIME":
        if text.upper() == "ALL":
            draft["time_window"] = None
        else:
            if not re.match(r"^\d{2}:\d{2}-\d{2}:\d{2}$", text):
                notifier.send_message("❌ Invalid format. Use HH:MM-HH:MM or type ALL:")
                return False
            parts = text.split("-")
            draft["time_window"] = {"start": parts[0].strip(), "end": parts[1].strip()}
            
        session["step"] = "WAITING_CLASSES"
        notifier.send_message("Enter classes, comma-separated (e.g. 3A,SL,2A):")
        
    elif step == "WAITING_CLASSES":
        classes = [c.strip().upper() for c in text.split(",")]
        if not all(1 <= len(c) <= 3 and c.isalnum() for c in classes):
            notifier.send_message("❌ Invalid classes format. Try again (e.g. 3A,SL):")
            return False
        draft["classes"] = classes
        
        session["step"] = "WAITING_QUOTA"
        notifier.send_message("Enter Quota code (e.g., GN for General, TQ for Tatkal, PT for Premium Tatkal). Type GN for default:")

    elif step == "WAITING_QUOTA":
        quota = text.upper().strip()
        if quota not in ["GN", "TQ", "PT", "LD", "PQ", "SS", "DP", "HP", "PH"]:
            notifier.send_message("❌ Invalid Quota. Please try again (e.g., GN, TQ, PT):")
            return False
        draft["quota"] = quota
        
        # Finalize
        config.setdefault(trip_type, []).append(draft)
        notifier.send_message(f"✅ Trip for train {draft.get('train_number')} successfully added to {trip_type.replace('_', ' ')}!")
        save_json(CONFIG_PATH, config)
        return True # Indicates completion
        
    session["draft"] = draft
    return False

def format_view_trips(config):
    msg = "📋 <b>Your Active Tracking List</b>\n\n"
    recur = config.get("recurring_trips", [])
    if recur:
        msg += "<b>Recurring Trips:</b>\n"
        for t in recur:
            time_window = t.get('time_window')
            tw_str = f"{time_window['start']}-{time_window['end']}" if time_window else "ALL"
            msg += f"• 🚆 {t.get('train_number')} | {t.get('source')} ➡️ {t.get('destination')}\n"
            msg += f"  📅 {', '.join(t.get('days_of_week', []))}\n"
            msg += f"  🕒 {tw_str}\n"
            msg += f"  💺 {', '.join(t.get('classes', []))} | Quota: {t.get('quota', 'GN')}\n"
    
    onetime = config.get("one_time_trips", [])
    if onetime:
        msg += "\n<b>One-Time Trips:</b>\n"
        for t in onetime:
            try:
                disp_date = datetime.strptime(t.get('exact_date'), "%Y-%m-%d").strftime("%d-%m-%Y")
            except (ValueError, TypeError):
                disp_date = t.get('exact_date')
            time_window = t.get('time_window')
            tw_str = f"{time_window['start']}-{time_window['end']}" if time_window else "ALL"
            msg += f"• 🚆 {t.get('train_number')} | {t.get('source')} ➡️ {t.get('destination')}\n"
            msg += f"  📅 {disp_date}\n"
            msg += f"  🕒 {tw_str}\n"
            msg += f"  💺 {', '.join(t.get('classes', []))} | Quota: {t.get('quota', 'GN')}\n"
            
    if not recur and not onetime:
        msg += "You have no active trips. Use /add_recurring or /add_onetime to start tracking."
        
    return msg

def is_authorized(chat_id, config):
    """Only the owner's chat (telegram_chat_id) plus optional allowed_chat_ids may control the bot."""
    gs = config.get("global_settings", {})
    allowed = {str(gs.get("telegram_chat_id", ""))} | {str(c) for c in gs.get("allowed_chat_ids", [])}
    return chat_id in allowed and chat_id != ""

def process_telegram_commands(notifier, config, state):
    last_update_id = state.get("last_update_id")
    offset = last_update_id + 1 if last_update_id else None
    
    updates = notifier.get_updates(offset=offset)
    if not updates:
        return config, state
        
    config_changed = False
    max_update_id = last_update_id or 0
    sessions = state.setdefault("chat_sessions", {})
    current_time = time.time()
    
    # Cleanup timed-out sessions (5 minutes = 300s)
    to_delete = []
    for cid, sess in sessions.items():
        if current_time - sess.get("timestamp", 0) > 300:
            notifier.send_message("Session timed out. Start over.")
            to_delete.append(cid)
    for cid in to_delete:
        del sessions[cid]
    
    for update in updates:
        update_id = update.get("update_id")
        if update_id > max_update_id:
            max_update_id = update_id
            
        message = update.get("message", {})
        chat_id = str(message.get("chat", {}).get("id", ""))
        text = message.get("text", "").strip()
        
        if not text or not chat_id:
            continue

        if not is_authorized(chat_id, config):
            continue  # ignore strangers: anyone can find a bot by username
            
        # Global override to cancel session
        if text.lower() == "/cancel":
            if chat_id in sessions:
                del sessions[chat_id]
                notifier.send_message("🚫 Setup cancelled.")
            else:
                notifier.send_message("No active setup to cancel.")
            continue

        # Check if user is in an active session
        if chat_id in sessions and not text.startswith("/"):
            sessions[chat_id]["timestamp"] = current_time
            completed = handle_chat_step(notifier, text, sessions[chat_id], config)
            if completed:
                del sessions[chat_id]
                config_changed = True
            continue

        # Handle Commands
        if text.startswith("/add_recurring") or text.startswith("/add_onetime"):
            trip_type = "recurring_trips" if text.startswith("/add_recurring") else "one_time_trips"
            sessions[chat_id] = {
                "step": "WAITING_TRAIN",
                "type": trip_type,
                "timestamp": current_time,
                "draft": {}
            }
            notifier.send_message("Let's add a trip. Enter the 5-digit train number:")
            
        elif text.startswith("/delete_trip"):
            parts = text.split()
            if len(parts) == 2:
                t_num = parts[1]
                found = False
                for t_type in ["recurring_trips", "one_time_trips"]:
                    original_len = len(config.get(t_type, []))
                    config[t_type] = [t for t in config.get(t_type, []) if t.get("train_number") != t_num]
                    if len(config[t_type]) < original_len:
                        found = True
                        config_changed = True
                if found:
                    notifier.send_message(f"✅ Deleted trips for train {t_num}.")
                else:
                    notifier.send_message("❌ Train not found.")
            else:
                notifier.send_message("❌ Usage: <code>/delete_trip &lt;train_number&gt;</code>")
                
        elif text.startswith("/view_trips"):
            notifier.send_message(format_view_trips(config))
                
        elif text.startswith("/set_global"):
            parts = text.split()
            if len(parts) == 2 and parts[1].isdigit():
                val = int(parts[1])
                config.setdefault("global_settings", {})["default_alert_threshold"] = val
                config_changed = True
                notifier.send_message(f"✅ Global alert threshold set to <b>{val}</b> seats.")
            else:
                notifier.send_message("❌ Usage: <code>/set_global &lt;number&gt;</code>")
                
        elif text.startswith("/set_trip"):
            parts = text.split()
            if len(parts) == 3 and parts[2].isdigit():
                train_num = parts[1]
                val = int(parts[2])
                found = False
                for t_type in ["recurring_trips", "one_time_trips"]:
                    for trip in config.get(t_type, []):
                        if trip.get("train_number") == train_num:
                            trip["alert_threshold"] = val
                            found = True
                            config_changed = True
                if found:
                    notifier.send_message(f"✅ Alert threshold for train {train_num} set to <b>{val}</b> seats.")
                else:
                    notifier.send_message(f"❌ Train {train_num} not found.")
            else:
                notifier.send_message("❌ Usage: <code>/set_trip &lt;train_number&gt; &lt;number&gt;</code>")
                
    if config_changed:
        save_json(CONFIG_PATH, config)
        
    state["last_update_id"] = max_update_id
    save_json(STATE_PATH, state)
    
    return config, state

def check_interval_s(date_str, config):
    """Near dates change fast, far dates slowly. Keeps RapidAPI usage within free-tier quotas."""
    gs = config.get("global_settings", {})
    try:
        days_away = (datetime.strptime(date_str, "%Y-%m-%d").date() - datetime.now(IST).date()).days
    except ValueError:
        days_away = 30
    if days_away <= 3:
        return gs.get("near_check_minutes", 30) * 60
    if days_away <= 14:
        return gs.get("mid_check_minutes", 120) * 60
    return gs.get("far_check_minutes", 720) * 60

def check_trains_logic(api_client, notifier, config, state, current_time):
    # Hard cap on API calls per cycle so a long trip list can't drain the quota.
    budget = {"remaining": config.get("global_settings", {}).get("max_calls_per_cycle", 20)}
    # Forget bookkeeping for dates that have passed so state.json doesn't grow forever.
    today = datetime.now(IST).strftime("%Y-%m-%d")
    lc = state.get("last_checked", {})
    for k in [k for k in lc if k.split("_")[1:2] and k.split("_")[1] < today]:
        del lc[k]
    default_threshold = config.get("global_settings", {}).get("default_alert_threshold", 30)
    
    tasks = []
    for trip in config.get("recurring_trips", []):
        for d in get_target_dates(trip.get("days_of_week", [])):
            tasks.append((trip, d.strftime("%Y-%m-%d")))
            
    for trip in config.get("one_time_trips", []):
        if trip.get("exact_date"):
            tasks.append((trip, trip.get("exact_date")))
            
    for trip, date_str in tasks:
        source = trip.get("source")
        destination = trip.get("destination")
        classes = trip.get("classes", [])
        time_window = trip.get("time_window")
        specific_train = trip.get("train_number")
        trip_threshold = trip.get("alert_threshold", default_threshold)
        c_quota = trip.get("quota", "GN")
        
        trains_to_check = []
        if specific_train:
            trains_to_check.append(specific_train)
        else:
            for t_info in api_client.get_trains_between_stations(source, destination, date_str):
                t_num = t_info.get("train_number")
                d_time = t_info.get("departure_time")
                if t_num and is_within_window(d_time, time_window):
                    trains_to_check.append(t_num)
                    
        interval = check_interval_s(date_str, config)
        for t_num in trains_to_check:
            for c_type in classes:
                state_key = f"{t_num}_{date_str}_{c_type}"
                if current_time - state.get(state_key, 0) < 43200:
                    continue  # alerted recently
                last_checked = state.setdefault("last_checked", {})
                if current_time - last_checked.get(state_key, 0) < interval:
                    continue  # checked recently enough for how far away this date is
                if budget["remaining"] <= 0:
                    return
                budget["remaining"] -= 1

                seats = api_client.check_availability(t_num, source, destination, date_str, c_type, quota=c_quota)
                last_checked[state_key] = current_time

                if seats is not None and seats <= trip_threshold:
                    notifier.send_alert(t_num, source, destination, date_str, c_type, seats)
                    state[state_key] = current_time
        save_json(STATE_PATH, state)

def log_crash():
    with open(CRASH_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S')}] ERROR:\n")
        f.write(traceback.format_exc() + "\n\n")

def main():
    try:
        # Retrofit existing trips with the required Quota parameter to ensure API backwards compatibility
        migrate_config_quota(CONFIG_PATH)
        
        last_api_check = 0
        commands_registered = False
        
        while True:
            config = load_json(CONFIG_PATH)
            if not config:
                time.sleep(5)
                continue
                
            global_settings = config.get("global_settings", {})
            api_key = global_settings.get("rapidapi_key")
            api_host = global_settings.get("rapidapi_host")
            bot_token = global_settings.get("telegram_bot_token")
            chat_id = global_settings.get("telegram_chat_id")
            
            if not all([api_key, api_host, bot_token, chat_id]):
                time.sleep(5)
                continue
                
            api_client = TrainAPIClient(api_key, api_host)
            notifier = TelegramNotifier(bot_token, chat_id)
            
            if not commands_registered:
                notifier.register_commands()
                commands_registered = True
                
            try:
                state = load_json(STATE_PATH)

                # 1. Process Telegram commands (long-polls up to 5s)
                config, state = process_telegram_commands(notifier, config, state)

                # 2. Check trains every 5 minutes; per-date cadence and the call budget decide what's queried
                current_time = time.time()
                if current_time - last_api_check >= 300:
                    clean_expired_trips(CONFIG_PATH)
                    config = load_json(CONFIG_PATH)
                    check_trains_logic(api_client, notifier, config, state, current_time)
                    last_api_check = current_time
            except Exception:
                # One bad response or file must not kill the daemon: log, back off, keep going.
                log_crash()
                time.sleep(30)

            time.sleep(1)

    except Exception:
        log_crash()

if __name__ == "__main__":
    main()
