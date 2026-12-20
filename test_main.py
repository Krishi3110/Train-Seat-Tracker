"""Offline tests: no network, fake API + Telegram clients."""
import os, tempfile, time, unittest
import main

class FakeNotifier:
    def __init__(self, updates=None): self.sent, self.alerts, self.updates = [], [], updates or []
    def send_message(self, t): self.sent.append(t)
    def send_alert(self, *a): self.alerts.append(a)
    def get_updates(self, offset=None): u, self.updates = self.updates, []; return u

class FakeAPI:
    def __init__(self, seats=5): self.calls, self.seats = 0, seats
    def check_availability(self, *a, **k): self.calls += 1; return self.seats
    def get_trains_between_stations(self, *a): return []

def msg(chat, text, uid=1): return {"update_id": uid, "message": {"chat": {"id": chat}, "text": text}}

class Tests(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        main.CONFIG_PATH, main.STATE_PATH = os.path.join(d, "c.json"), os.path.join(d, "s.json")
        self.cfg = {"global_settings": {"telegram_chat_id": "111", "max_calls_per_cycle": 3}, "recurring_trips": [], "one_time_trips": []}

    def test_strangers_are_ignored(self):
        n = FakeNotifier([msg(999, "/set_global 1")])
        cfg, _ = main.process_telegram_commands(n, self.cfg, {})
        self.assertNotIn("default_alert_threshold", cfg["global_settings"])
        self.assertEqual(n.sent, [])

    def test_owner_can_configure(self):
        n = FakeNotifier([msg(111, "/set_global 7")])
        cfg, _ = main.process_telegram_commands(n, self.cfg, {})
        self.assertEqual(cfg["global_settings"]["default_alert_threshold"], 7)

    def test_call_budget_and_cadence(self):
        self.cfg["recurring_trips"] = [{"train_number": "12127", "source": "CSMT", "destination": "PUNE",
            "days_of_week": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], "classes": ["3A", "SL"]}]
        api, n, state = FakeAPI(), FakeNotifier(), {}
        main.check_trains_logic(api, n, self.cfg, state, time.time())
        self.assertEqual(api.calls, 3)  # capped
        main.check_trains_logic(api, n, self.cfg, state, time.time())
        self.assertEqual(api.calls, 6)  # next cycle continues with unchecked dates, not the same ones
        self.assertEqual(len(n.alerts), 6)

if __name__ == "__main__":
    unittest.main()
