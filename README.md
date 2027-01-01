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

Pushes to `main` that pass CI are built and deployed on the server by `deploy.sh`.

```bash
cp backend/.env.example backend/.env   # every integration is optional
./deploy.sh
```

Frontend on port 8080 (`FRONTEND_PORT` to change), data in `backend/data`.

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

The assistant, Bannister, gets its tools from MCP servers running inside the backend (for now only the shopping list, `app/services/mcp_shopping.py`). Every server's tools are offered to the model as one list, and each server adds its own notes to the prompt.

A kitchen speaker (an ESPHome ReSpeaker Lite) can be used instead of the phone: set `HT_SPEAKER_HOST` to its IP and `HT_SPEAKER_REPLY_BASE_URL` to where it reaches this app (e.g. `http://<server-ip>:8080`). The backend stays connected to it; after its wake word, the speaker streams its microphone to the same assistant and plays the reply, one question and one answer at a time.

## Local development

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload   # http://localhost:8000
cd frontend && npm install && npm run dev                       # http://localhost:5173
```

## License

[MIT](LICENSE)
