---
title: Procucev Speech to Text
emoji: 🎙️
sdk: docker
app_port: 7860
---

# Procucev Speech-to-Text

Real-time multilingual (Hindi + English code-mixed) Speech-to-Text API and dashboard. Stream microphone audio over WebSocket, get live partial/final transcripts, and save them to PostgreSQL with full CRUD history.

[![Python](https://img.shields.io/badge/Python-3.11-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-green)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-blue)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-blue)](https://docs.docker.com/compose/)

## Overview

Procucev is a full-stack Speech-to-Text web application designed for Hindi–English code-mixed speech (commonly called Hinglish). It consists of:

* **Backend:** FastAPI + Uvicorn (Python 3.11), SQLAlchemy 2.x async ORM, Alembic migrations, PostgreSQL.
* **STT Engines:** faster-whisper (self-hosted, CPU-friendly, int8) by default; Gemini Live API as an optional cloud fallback selected by `STT_ENGINE`.
* **Frontend:** Plain HTML/CSS/vanilla JavaScript served by FastAPI — no build step, no Node required.
* **Real-time:** WebSocket (`/ws/transcribe`) streams microphone chunks, returns partial/final transcripts with language tags, and auto-saves on Stop.
* **History:** REST CRUD API (`/api/transcriptions`) with pagination, full-text search, sorting, and a responsive dashboard UI.

## Architecture

```mermaid
flowchart TD
    User[User Browser] -->|MediaRecorder audio chunks| WS[/ws/transcribe WebSocket]
    WS --> Audio[Audio Service: decode → 16 kHz mono PCM]
    Audio --> STT{STT Engine}
    STT -->|default| Whisper[(faster-whisper<br/>small / int8 / CPU)]
    STT -->|STT_ENGINE=gemini| Gemini[(Gemini Live API)]
    Whisper --> VAD[VAD filter + language detection]
    Gemini --> VAD
    VAD --> Translit[Transliteration: Devanagari ↔ Hinglish]
    Translit --> WS
    WS -->|partial / final / saved JSON| User
    WS -->|save transcript| DB[(PostgreSQL<br/>transcriptions + segments)]
    UI[REST API /api/transcriptions] --> DB
    UI -->|CRUD pages| User

    subgraph Frontend [app/static]
    Record[Record Page]
    History[History Page]
    end

    Record -.-> WS
    History -.-> UI
```

### Data flow for one spoken sentence

1. Browser captures microphone audio via `MediaRecorder` and sends ~1.5s chunks over WebSocket (`app/static/app.js` → `app/api/ws.py`).
2. `WebSocketRateLimiter` checks per-IP connection and message limits (`app/core/rate_limit.py`).
3. Audio bytes are decoded and resampled to 16 kHz mono float32 PCM (`app/services/audio.py`).
4. The STT engine transcribes the PCM audio (`app/stt/factory.py` → `app/stt/whisper_engine.py` or `app/stt/gemini_engine.py`).
5. Devanagari Hindi is optionally converted to Romanized Hinglish, and languages are inferred (`app/services/transliteration.py`).
6. On "Stop," the full transcript and timed segments are saved to PostgreSQL (`app/services/transcription_service.py` → `app/models/transcription.py`).
7. The dashboard fetches history via `GET /api/transcriptions` with search, pagination, and sorting.

## Features

* Real-time microphone transcription with live partial/final display.
* Automatic Hindi + English language detection (no hard-coded language).
* UI toggle: Devanagari (हिंदी) or Romanized (Hinglish) output script.
* VAD (voice activity detection) so silence doesn't produce garbage text.
* Auto-save transcript to database on Stop.
* REST CRUD: create, list (paginated, searchable, sortable), read, update, delete.
* Manual "New transcription" entry without recording.
* Copy, download as `.txt`, view timed segments, delete with confirmation.
* Loading/empty states, toast notifications, auto-reconnect on WebSocket drop.
* Swagger API docs at `/docs`.
* Docker + Docker Compose for one-command local run.
* Render-compatible `render.yaml` for managed Postgres deployment.

## Project Structure

```
procucev/
├── app/
│   ├── main.py                 # FastAPI app, lifespan, CORS, static mount
│   ├── api/
│   │   ├── health.py           # GET /health
│   │   ├── transcriptions.py   # CRUD REST endpoints
│   │   └── ws.py               # WebSocket /ws/transcribe
│   ├── core/
│   │   ├── config.py           # Pydantic settings from .env
│   │   ├── database.py         # Async SQLAlchemy engine + session
│   │   ├── logging.py
│   │   └── rate_limit.py       # WebSocket rate limiter
│   ├── models/
│   │   └── transcription.py    # Transcription + TranscriptionSegment ORM
│   ├── schemas/
│   │   └── transcription.py    # Pydantic request/response schemas
│   ├── services/
│   │   ├── transcription_service.py  # CRUD business logic
│   │   ├── audio.py            # Decode/resample to 16 kHz mono PCM
│   │   └── transliteration.py  # Hindi/Hinglish + language inference
│   ├── stt/
│   │   ├── base.py             # Abstract BaseSTTEngine
│   │   ├── factory.py          # Engine singleton (whisper | gemini)
│   │   ├── whisper_engine.py   # faster-whisper implementation
│   │   └── gemini_engine.py    # Gemini Live implementation
│   └── static/
│       ├── index.html          # Record + History pages
│       ├── app.js              # Vanilla JS frontend
│       └── styles.css
├── alembic/
│   ├── env.py
│   ├── versions/0001_initial_transcriptions.py
│   └── script.py.mako
├── tests/
│   ├── conftest.py
│   ├── test_transcriptions_api.py
│   ├── test_transliteration.py
│   └── test_ws_transcribe.py
├── .env.example
├── .gitignore
├── docker-compose.yml
├── Dockerfile
├── pytest.ini
├── render.yaml
├── requirements.txt
└── README.md
```

## Setup Instructions

### Prerequisites

* Python 3.11+ (local development)
* PostgreSQL 16 (local or Docker)
* Docker & Docker Compose (for containerized local run)
* Microphone access (HTTPS required in production browsers)

### Option A: Local (without Docker)

1. **Clone and enter the directory**

```bash
cd procucev
```

2. **Create a virtual environment**

```bash
python -m venv venv
# Windows
venv\Scripts\Activate.ps1
# macOS / Linux
source venv/bin/activate
```

3. **Install dependencies**

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

4. **Configure environment**

Copy `.env.example` to `.env` and edit values:

```bash
copy .env.example .env        # Windows
cp .env.example .env          # macOS / Linux
```

Important settings in `.env`:

| Variable | Example | Description |
|----------|---------|-------------|
| `APP_ENV` | `development` | `development`, `production`, or `test` |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5432/stt_db` | Async PostgreSQL URL |
| `SYNC_DATABASE_URL` | `postgresql+psycopg2://postgres:postgres@localhost:5432/stt_db` | Sync URL for Alembic |
| `STT_ENGINE` | `whisper` | `whisper` or `gemini` |
| `WHISPER_MODEL` | `small` | Whisper model size (`tiny`, `base`, `small`, `medium`, `large-v3`) |
| `WHISPER_DEVICE` | `cpu` | `cpu` or `cuda` |
| `WHISPER_COMPUTE_TYPE` | `int8` | `int8`, `float16`, etc. |
| `WHISPER_MODEL_CACHE` | `./models_cache` | Directory for downloaded Whisper weights |
| `GEMINI_API_KEY` | `` | Required only if `STT_ENGINE=gemini` |
| `CORS_ORIGINS` | `http://localhost:8000` | Comma-separated allowed origins |

`.env` is gitignored — never commit real credentials.

5. **Run migrations**

```bash
alembic upgrade head
```

6. **Start the server**

```bash
uvicorn app.main:app --reload
```

7. **Open the app**

* Dashboard: `http://localhost:8000`
* API docs: `http://localhost:8000/docs`
* Health check: `http://localhost:8000/health`

### Option B: Docker Compose (recommended)

```bash
docker compose up --build
```

This starts PostgreSQL and the app, runs `alembic upgrade head`, and launches Uvicorn.

* Dashboard: `http://localhost:8000`
* API docs: `http://localhost:8000/docs`

Stop with:

```bash
docker compose down
```

Whisper model weights are cached in the `whisper_models` Docker volume so they persist across restarts.

## Environment Variables Reference

| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| `APP_NAME` | `Procucev Speech-to-Text` | No | App title |
| `APP_ENV` | `development` | No | `development` \| `production` \| `test` |
| `LOG_LEVEL` | `INFO` | No | Logging level |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | No | Allowed CORS origins |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5432/stt_db` | Yes | Async Postgres URL (asyncpg) |
| `SYNC_DATABASE_URL` | `postgresql+psycopg2://postgres:postgres@localhost:5432/stt_db` | No | Sync Postgres URL for Alembic |
| `STT_ENGINE` | `whisper` | No | `whisper` or `gemini` |
| `WHISPER_MODEL` | `small` | No | Whisper model size |
| `WHISPER_COMPUTE_TYPE` | `int8` | No | Whisper compute type |
| `WHISPER_DEVICE` | `cpu` | No | `cpu` or `cuda` |
| `WHISPER_MODEL_CACHE` | `./models_cache` | No | Whisper model download directory |
| `WHISPER_VAD_FILTER` | `true` | No | Enable voice activity detection |
| `GEMINI_API_KEY` | `` | Conditional | Required when `STT_ENGINE=gemini` |
| `GEMINI_LIVE_MODEL` | `gemini-2.0-flash-live-001` | No | Gemini Live model name |
| `WS_MAX_CHUNK_BYTES` | `524288` | No | Max WebSocket audio chunk size |
| `WS_MAX_SESSION_BYTES` | `52428800` | No | Max WebSocket session buffer |
| `WS_MAX_MESSAGES_PER_MINUTE` | `120` | No | WebSocket message rate limit |
| `WS_MAX_CONNECTIONS_PER_IP` | `5` | No | Max concurrent WS connections per IP |
| `API_MAX_TEXT_LENGTH` | `100000` | No | Max transcription text length |

## Code-Mixed Hindi + English Handling

Procucev is designed for code-mixed speech (Hindi and English in the same sentence).

1. **Automatic language detection:** faster-whisper runs with `language=None`, so it auto-detects the spoken language per segment instead of hard-coding one.
2. **Language inference:** `app/services/transliteration.py` inspects the transcript for Devanagari Unicode (`\u0900-\u097F`) to tag `hi`, and Latin word patterns to tag `en`. Both tags are stored in `detected_languages`.
3. **Script toggle:** The UI lets the user choose Devanagari or Romanized (Hinglish) output. Devanagari spans are transliterated to Hinglish via IAST intermediate form; English words are preserved as-is.
4. **VAD:** `vad_filter` with `min_silence_duration_ms=400` prevents silence from being transcribed as garbage text.

## Known Limitations

* **PostgreSQL required.** SQLite is explicitly rejected in `app/core/config.py`.
* **In-memory rate limiting.** `WebSocketRateLimiter` is per-process; behind multiple workers you would need Redis-backed limiting.
* **Whisper model downloads on first start.** The first transcription downloads model weights, adding cold-start latency.
* **CPU-only by default.** `WHISPER_DEVICE=cpu` and `int8` prioritize compatibility over raw speed/accuracy. Use `cuda` with a GPU for faster inference.
* **No authentication.** Anyone who can reach the API can create, read, update, or delete transcriptions. Add JWT/API-key auth before exposing publicly.
* **Raw audio is not persisted.** Only transcript text and timed segments are saved; original audio bytes are discarded after decoding.
* **Tests require live Postgres.** `pytest` connects to `localhost:5432`/`5433` and will fail without a running database.
* **HTTPS required for microphone.** Browsers block `getUserMedia` on insecure origins (except `localhost`). Production deployments must use HTTPS/WSS.

## API Reference

Base path: `/api/transcriptions`

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/transcriptions` | Create a transcription (manual or from recording) |
| `GET` | `/api/transcriptions` | List transcriptions (pagination, `?q=`, sort) |
| `GET` | `/api/transcriptions/{id}` | Get a single transcription with segments |
| `PUT` | `/api/transcriptions/{id}` | Update title, text, or detected languages |
| `DELETE` | `/api/transcriptions/{id}` | Delete a transcription (cascade deletes segments) |
| `GET` | `/health` | Health check (database + STT engine status) |

Interactive docs: `http://localhost:8000/docs` (auto-generated Swagger UI).

Example create payload:

```json
{
  "title": "Team standup",
  "text": "Namaste team, today we review the pipeline.",
  "detected_languages": ["hi", "en"],
  "engine": "whisper:small",
  "duration_seconds": 14.2,
  "segments": [
    { "start": 0.0, "end": 4.5, "text": "Namaste team", "language": "hi" },
    { "start": 4.5, "end": 14.2, "text": "today we review the pipeline", "language": "en" }
  ]
}
```

WebSocket: `ws://localhost:8000/ws/transcribe?script=devanagari&audio_format=auto`

Client sends binary audio chunks; server replies with JSON messages of type `ready`, `partial`, `final`, `saved`, `stopped`, or `error`.

## Screenshots / Demo Placeholders

*Record page (live transcription):*  
![Record page placeholder](docs/screenshots/record-page.png)

*History page (CRUD list):*  
![History page placeholder](docs/screenshots/history-page.png)

> Add screenshots under `docs/screenshots/` or replace with a demo GIF/link.

## Deployment

### Render

1. Create a PostgreSQL database on Render (managed, free tier available).
2. Create a Web Service connected to this GitHub repository.
3. Use `render.yaml` (already in repo) or set these environment variables in the Render dashboard:

| Variable | Value |
|----------|-------|
| `APP_ENV` | `production` |
| `DATABASE_URL` | from Render database connection string |
| `STT_ENGINE` | `gemini` (if `GEMINI_API_KEY` set) else `whisper` |
| `WHISPER_MODEL` | `base` |
| `WHISPER_DEVICE` | `cpu` |
| `WHISPER_COMPUTE_TYPE` | `int8` |
| `WHISPER_VAD_FILTER` | `true` |
| `GEMINI_API_KEY` | your Gemini API key (Render secret) |
| `CORS_ORIGINS` | `*` or your deployed domain |

4. Render runs `docker compose up` equivalent via the `runtime: docker` specification in `render.yaml`.
5. Confirm the deployed URL uses `https` (required for microphone access).

### Railway

1. Add a PostgreSQL plugin.
2. Deploy from this repository.
3. Set the same environment variables as above in the Railway dashboard.
4. Railway provides a public HTTPS URL automatically.

### Local Production (Docker)

```bash
docker compose up -d --build
```

Then verify:

```bash
curl -f http://localhost:8000/health
```

### Deploy on Hugging Face Spaces + Neon

This repo is ready to run as a **Docker Space** with a **Neon** PostgreSQL database.

1. **Create the Space:** on Hugging Face, create a new Space → choose **Docker** as the SDK. The YAML front matter at the top of this README (`sdk: docker`, `app_port: 7860`) tells the Space to build the `Dockerfile` and expose port `7860`.
2. **Create a Neon database** (or reuse an existing project) and copy its connection strings:
   - **Pooled** connection → app/asyncpg URL, ends with `?ssl=require`:
     `postgresql+asyncpg://USER:PASSWORD@ep-xxx-pooler.REGION.aws.neon.tech/DBNAME?ssl=require`
   - **Direct/unpooled** connection → Alembic/psycopg2 URL, ends with `?sslmode=require`:
     `postgresql+psycopg2://USER:PASSWORD@ep-xxx.REGION.aws.neon.tech/DBNAME?sslmode=require`
3. **Add Space variables/secrets** (Settings → Variables and secrets):
   | Name | Value |
   |------|-------|
   | `DATABASE_URL` | pooled Neon URL (`ssl=require`) — **secret** |
   | `SYNC_DATABASE_URL` | direct Neon URL (`sslmode=require`) — **secret** |
   | `WHISPER_MODEL` | `base` (already baked into the image) |
   | `WHISPER_MODEL_CACHE` | `/home/user/models_cache` |
   | `CORS_ORIGINS` | `https://your-space-name.hf.space` |
   | `GEMINI_API_KEY` | optional; enables the Gemini engine |
4. **Deploy.** The container starts as a non-root user (uid 1000), runs `alembic upgrade head` to create the tables, then starts Uvicorn on `PORT` (default `7860`). The Whisper `base` model is downloaded during the build, so no model download happens at runtime.
5. **Open the Space's HTTPS URL** — HTTPS is required for browser microphone access.

The app reads `DATABASE_URL`, `SYNC_DATABASE_URL`, `CORS_ORIGINS`, and `WHISPER_MODEL` from environment variables, and normalizes Neon SSL parameters (`ssl=require` for asyncpg, `sslmode=require` for psycopg2) automatically.

## Testing

```bash
pytest
```

Requires a running PostgreSQL instance on `localhost:5432` (or `5433` per `.env`). 7 tests cover CRUD, health, validation, transliteration, audio decoding, and WebSocket flow with a mocked STT engine.

## Git & Contributing

The repository history follows the feature-branch + PR workflow requested by the hiring team:

1. `feat/db-models` — SQLAlchemy models + Alembic migration
2. `feat/crud-api` — REST CRUD endpoints + Pydantic schemas
3. `feat/ws-transcription` — WebSocket STT + engines
4. `feat/dashboard-ui` — Record + History frontend
5. `feat/docker-deploy` — Dockerfile, compose, render.yaml
6. `test/pytest-suite` — pytest suite (current branch)

Each feature branch was merged into `main` via pull request. Commit style: `feat:`, `fix:`, `docs:`.

`.gitignore` excludes `venv/`, `.env`, `models_cache/`, `__pycache__/`, and other artifacts. Secrets never enter the repository.

## Live URL

Deployed demo: `https://procucev-stt.onrender.com` _(placeholder — update after deployment)_

---

Built with FastAPI, faster-whisper, PostgreSQL, and vanilla JavaScript.