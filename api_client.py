import html
import requests
from datetime import datetime

class TrainAPIClient:
    def __init__(self, rapidapi_key, rapidapi_host):
        self.headers = {
            "X-RapidAPI-Key": rapidapi_key,
            "X-RapidAPI-Host": rapidapi_host
        }
        self.host = rapidapi_host

    def get_trains_between_stations(self, source, destination, date_str):
        """
        Fetches all trains between two stations on a given date.
        Returns a list of dicts: [{"train_number": "12127", "departure_time": "15:30"}, ...]
        """
        url = f"https://{self.host}/api/v1/trainsBetweenStations"
        querystring = {"fromStationCode": source, "toStationCode": destination, "date": date_str}
        
        try:
            response = requests.get(url, headers=self.headers, params=querystring, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            trains = []
            if "data" in data and isinstance(data["data"], list):
                for train in data["data"]:
                    trains.append({
                        "train_number": train.get("train_number") or train.get("trainNo"),
                        "departure_time": train.get("departure_time") or train.get("departureTime")
                    })
            return trains
        except (requests.exceptions.RequestException, ValueError, KeyError):
            return []

    def check_availability(self, train_number, source, destination, date_str, class_type, quota="GN"):
        """
        Fetches seat availability.
        Returns the number of available seats, or None if network/parsing error.
        """
        url = f"https://{self.host}/api/v1/checkSeatAvailability"
        querystring = {
            "trainNo": train_number,
            "fromStationCode": source,
            "toStationCode": destination,
            "date": date_str,
            "classType": class_type,
            "quota": quota
        }

        try:
            response = requests.get(url, headers=self.headers, params=querystring, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            # Parsing based on typical IRCTC third-party wrapper JSON structure
            if "data" in data and isinstance(data["data"], list) or "availability" in data.get("data", {}):
                availability_list = data["data"].get("availability", []) if isinstance(data.get("data"), dict) else data["data"]
                
                for day_data in availability_list:
                    if "status" in day_data and day_data["status"] == "AVAILABLE":
                        if "available_seats" in day_data:
                            return int(day_data["available_seats"])
                        
                        status_str = day_data.get("current_status", "")
                        if "AVAILABLE" in status_str:
                            try:
                                return int(''.join(filter(str.isdigit, status_str)))
                            except ValueError:
                                return None
            
            return None 

        except (requests.exceptions.RequestException, ValueError, KeyError):
            return None

class TelegramNotifier:
    def __init__(self, bot_token, chat_id):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api_url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        self.updates_url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
        self.commands_url = f"https://api.telegram.org/bot{self.bot_token}/setMyCommands"

    def register_commands(self):
        """Registers the interactive commands with Telegram to show up in the menu."""
        commands = [
            {"command": "add_recurring", "description": "Add a new recurring trip"},
            {"command": "add_onetime", "description": "Add a specific one-time trip"},
            {"command": "delete_trip", "description": "Delete a trip by train number"},
            {"command": "view_trips", "description": "View all active trips"},
            {"command": "set_global", "description": "Set global alert threshold"},
            {"command": "set_trip", "description": "Set threshold for a specific train"},
            {"command": "cancel", "description": "Cancel current setup"}
        ]
        try:
            requests.post(self.commands_url, json={"commands": commands}, timeout=10)
        except requests.exceptions.RequestException:
            pass

    def get_updates(self, offset=None):
        """Fetches new messages sent to the bot."""
        params = {"timeout": 5}
        if offset:
            params["offset"] = offset
        try:
            response = requests.get(self.updates_url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            if data.get("ok"):
                return data.get("result", [])
            return []
        except requests.exceptions.RequestException:
            return []

    def send_message(self, text):
        """Sends a standard text message."""
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }
        try:
            r = requests.post(self.api_url, json=payload, timeout=10)
            if r.status_code == 400:
                # Formatting rejected: resend as plain text so the alert is never lost.
                payload.pop("parse_mode", None)
                requests.post(self.api_url, json=payload, timeout=10)
        except requests.exceptions.RequestException:
            pass

    def send_alert(self, train_number, source, destination, date_str, class_type, seats):
        booking_link = f"https://www.irctc.co.in/nget/train-search"
        
        e = html.escape
        message = (
            f"🚆 <b>Train Alert!</b>\n\n"
            f"Train: {e(str(train_number))}\n"
            f"Route: {e(source)} ➡️ {e(destination)}\n"
            f"Date: {e(date_str)}\n"
            f"Class: {e(class_type)}\n"
            f"Seats Available: <b>{seats}</b>\n\n"
            f"Book now: {booking_link}"
        )
        self.send_message(message)
