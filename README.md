# Train Seat Tracker

A small daemon that watches IRCTC seat availability (via a RapidAPI wrapper) for your trips and alerts you on Telegram when seats drop to your threshold. You manage trips by chatting with your own bot.

## Setup

```sh
pip install -r requirements.txt
cp config.example.json config.json   # fill in your keys
python main.py                        # or `pythonw main.py` on Windows to run hidden
```

- `telegram_chat_id`: your numeric chat id (message your bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates`). **Only this chat** (plus any `allowed_chat_ids`) can control the bot. Messages from anyone else are ignored.
- Windows autostart: `python deploy.py` adds a startup script.

## Bot commands

`/add_recurring` · `/add_onetime` · `/view_trips` · `/delete_trip <train>` · `/set_global <seats>` · `/set_trip <train> <seats>` · `/cancel`

## Staying inside your API quota

Each (train, date, class) is re-checked on a schedule that depends on how close the date is: every 30 min within 3 days, every 2 h within 14 days, and every 12 h beyond that. A hard cap (`max_calls_per_cycle`, default 20) limits calls per 5-minute cycle. Tune these in `config.json`.

## Reliability

- State and config files are written atomically. A corrupt file is moved aside instead of crashing the daemon.
- Errors are logged to `crash_log.txt` and the loop keeps running.

## Tests

```sh
python -m unittest test_main
```
