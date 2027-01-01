from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HT_", env_file=".env")

    database_path: str = "data/ourhome.db"
    # Margaux's work shifts, one feed, and her general calendar in another.
    ics_url: str = ""
    ics_general_url: str = ""
    # Max's work calendar: only the events that reach into the household's
    # evening, plus whole days away — see WORK_EVENING_FROM in ics_sync.
    ics_work_url: str = ""
    # Comma-separated title fragments to leave out of the work calendar.
    ics_work_ignore: str = ""
    ics_sync_interval_minutes: int = 30
    user1_name: str = "User1"
    user2_name: str = "User2"
    roborock_username: str = ""
    roborock_password: str = ""
    vacuum_early_shift_time: str = "09:30"
    vacuum_late_shift_time: str = "15:30"
    vacuum_night_shift_time: str = "08:45"
    vacuum_day_off_time: str = "21:30"
    vacuum_goto_target_x: int = 25500
    vacuum_goto_target_y: int = 25500
    # Vacation mode: the radiators drop to vacation_low_c at departure and go
    # back to what they were vacation_preheat_hours before the return; the
    # vacuum cleans once vacation_vacuum_lead_hours before the return.
    vacation_low_c: float = 12.0
    vacation_preheat_hours: float = 4.0
    vacation_vacuum_lead_hours: float = 3.0
    # While away, these lights are on between these times each evening.
    vacation_lights_room: str = "Living room"
    vacation_lights_on: str = "20:00"
    vacation_lights_off: str = "23:00"
    day_off_codes: str = ".,V8,rv"
    # BTHome v2 temperature/humidity sensors, by MAC — set in .env. A room with
    # no MAC configured is simply not shown.
    sensor_living_room_mac: str = ""
    sensor_bedroom_mac: str = ""
    sensor_kitchen_mac: str = ""
    sensor_stale_after_minutes: int = 30
    # Shelly BLU TRV radiator valves, reached through a Shelly BLU Gateway
    # Gen3 on the LAN. Each valve is matched to a room by its Bluetooth MAC; a
    # room with no MAC configured has no heating control.
    shelly_gateway_host: str = ""
    trv_living_room_mac: str = ""
    trv_bedroom_mac: str = ""
    trv_kitchen_mac: str = ""
    # WiZ Wi-Fi bulbs, controlled on the LAN: comma-separated bulbs per room,
    # each "Name=IP" or a bare IP. A room with none has no light control.
    wiz_living_room_hosts: str = ""
    wiz_bedroom_hosts: str = ""
    wiz_kitchen_hosts: str = ""
    # Sensor history, kept in its own SQLite file.
    timeseries_path: str = "data/sensors.db"
    # Picnic (NL) for ordering the shopping list: one account per user, so an
    # order lands in the cart of whoever places it. Leave a user's email empty
    # if they have none. Run picnic_setup.py once per user for the SMS code.
    picnic_user1_email: str = ""
    picnic_user1_password: str = ""
    picnic_user2_email: str = ""
    picnic_user2_password: str = ""
    picnic_country_code: str = "NL"
    # Grocery spending: receipts from Picnic, AH and Lidl. Nothing before this
    # date is fetched. AH and Lidl need grocery_setup.py once per person.
    grocery_since: str = "2026-03-01"
    grocery_sync_interval_hours: int = 6
    # The Lidl Plus API turns away app versions it does not recognise; bump
    # this to a current app release if Lidl syncs start failing with 400/426.
    lidl_app_version: str = "16.45.5"
    lidl_country: str = "NL"
    lidl_language: str = "nl"
    # OpenAI maps shopping items to Picnic products; each mapping is cached.
    openai_api_key: str = ""
    openai_model: str = "gpt-6-luna"
    # Experimental voice assistant on the shopping list: a live speech-to-speech
    # model on Gemini (free tier) or OpenAI Realtime (with the key above).
    live_provider: str = "gemini"
    live_max_seconds: int = 120
    gemini_api_key: str = ""
    gemini_live_model: str = "gemini-3.1-flash-live-preview"
    # Sorts whole-day work events into days away and to-do reminders.
    gemini_work_model: str = "gemini-3.5-flash-lite"
    gemini_voice: str = "Charon"  # deep male; the butler manner is in the prompt
    openai_live_model: str = "gpt-realtime-2.1-mini"
    openai_voice: str = "marin"
    openai_transcription_model: str = "gpt-4o-mini-transcribe"  # shows what was heard
    # The kitchen speaker (ESPHome ReSpeaker Lite): its IP, and the address it
    # reaches this app at to fetch the spoken replies (the frontend's port).
    # No host, no speaker.
    speaker_host: str = ""
    speaker_reply_base_url: str = ""


settings = Settings()
