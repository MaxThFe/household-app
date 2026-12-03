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

Every push to `main` runs the backend tests and the frontend build on GitHub Actions. When they pass, CI moves the `deploy` branch to that commit. On the server, `deploy.sh` runs from cron every minute: when `deploy` has moved, it builds both images locally from that commit and restarts the containers. Images are never pushed to a registry.

```bash
cp backend/.env.example backend/.env   # fill in what you use; every integration is optional
./deploy.sh                            # or, for a local build of the working tree: docker compose up -d --build
```

The frontend listens on port 8080 (set `FRONTEND_PORT` in a `.env` next to `docker-compose.yml` to change it). Data lives in `backend/data`.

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

A microphone button on the shopping list takes spoken commands ("add two litres of milk, take the dill off"), answered out loud by a live speech-to-speech model: Gemini Live by default (`HT_GEMINI_API_KEY`, `HT_GEMINI_LIVE_MODEL`), or OpenAI Realtime with `HT_LIVE_PROVIDER=openai` and the key set for Picnic. The browser streams the microphone over a WebSocket (`/api/v1/assistant/live`); the backend relays it to the model and runs its changes to the list. Recording starts on the tap, while the connection still opens, and the sheet closes once the reply has played. Sessions are capped at `HT_LIVE_MAX_SECONDS`.

The browser only allows the microphone over HTTPS or on localhost.

## Local development

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload   # http://localhost:8000
cd frontend && npm install && npm run dev                       # http://localhost:5173
```

## License

[MIT](LICENSE)
