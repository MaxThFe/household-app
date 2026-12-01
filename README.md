# OurHome

A household PWA for two people:

- **Meals and recipes**: a weekly meal plan drawing on a shared recipe book
- **Shopping**: a shared list, sorted by store section, that can fill a Picnic cart
- **Groceries**: what we spend, from Picnic orders and AH and Lidl receipts
- **Calendar**: shifts, appointments and work events synced from ICS feeds
- **Tasks**: a board that shows only what needs doing
- **Rooms**: temperature and humidity from Bluetooth sensors, with history
- **Heating**: radiator valve targets through a Shelly BLU gateway
- **Vacuum**: a weekly Roborock cleaning schedule

<p align="center">
  <img src="docs/screenshots/dash-board.JPEG" width="32%">
  <img src="docs/screenshots/meal_plan.png" width="32%">
</p>

## Stack

- **Backend**: FastAPI and SQLite
- **Frontend**: React, Vite and TypeScript

## Deployment

Every push to `main` builds backend and frontend images for `linux/amd64` and `linux/arm64` and pushes them to `ghcr.io/maxthfe/household-app`. On the server:

```bash
cp backend/.env.example backend/.env   # fill in what you use; every integration is optional
docker compose pull
docker compose up -d
```

The frontend listens on port 8080 (set `FRONTEND_PORT` in a `.env` next to `docker-compose.yml` to change it). Data lives in `backend/data`. `deploy.sh` pulls new images and restarts only when they changed, so it can run from cron.

Picnic and Roborock need a one-time login per account, which saves a token in `backend/data`:

```bash
docker compose exec backend python picnic_setup.py <user-name>
docker compose exec backend python roborock_setup.py
```

AH and Lidl receipts need a one-time browser login per person, in two steps (the script explains where to find the code):

```bash
docker compose exec backend python grocery_setup.py ah|lidl <user-name>            # prints the login URL
docker compose exec backend python grocery_setup.py ah|lidl <user-name> '<app link>'
```

### Voice assistant (experimental)

A microphone button on the shopping list takes spoken commands ("add two litres of milk, take the dill off"). It runs on OpenAI with the key set for Picnic, in one of two modes (`HT_ASSISTANT_MODE`):

- `live` (default): a speech-to-speech model (`HT_LIVE_MODEL`, OpenAI Realtime) hears the command and answers out loud. The browser streams the microphone over a WebSocket (`/api/v1/assistant/live`) and the backend relays it to the model and runs its changes to the list. Recording starts on the tap, while the connection still opens, and the sheet closes once the reply has played. Sessions are capped at `HT_LIVE_MAX_SECONDS`. Only OpenAI is implemented so far (`HT_LIVE_PROVIDER=openai`); Gemini Live can be added in `backend/app/services/live.py`.
- `pipeline`: one command at a time: transcription, a small model that makes the changes, and speech for the reply.

The browser only allows the microphone over HTTPS or on localhost.

## Local development

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload   # http://localhost:8000
cd frontend && npm install && npm run dev                       # http://localhost:5173
```

## License

[MIT](LICENSE)
