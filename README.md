# Enterprise AI Platform (`enterprise-ai-assistant`)

An integrated **Enterprise AI Knowledge Assistant** and **Email AI Talent Recruitment Platform** built with **FastAPI**, **React + TypeScript + Vite + Tailwind CSS**, **PostgreSQL (`pgvector` + full-text `TSVECTOR`)**, **Redis**, and **Ollama / Gemini** AI providers.

---

## Key Capabilities

### 1. Enterprise AI Knowledge Assistant (Hybrid RAG)
- **Hybrid Retrieval (`pgvector` + BM25/FTS)**: Combines semantic vector similarity (`VECTOR_WEIGHT=0.6`) and keyword/full-text ranking (`BM25_WEIGHT=0.4`) with `SentenceSplitter` chunking (`CHUNK_SIZE=1024`, `CHUNK_OVERLAP=200`, `TOP_K=8`).
- **Streaming & Standard Q&A (`POST /query/stream`, `POST /query`, `POST /retrieve`)**: Server-Sent Events (SSE) token streaming with source citations, page labels, source links, and permission filtering.
- **`@` Mention Scoping (`GET /mentions/search`)**: Filter assistant queries dynamically to specific files, OAuth platforms, or Email AI Talent jobs and candidates (`platform:talent`, `talent_job:<id>`, `talent_cand:<id>`).
- **Automatic Local Document Sync (`data/documents/`)**:
  - Supported formats (`backend/parsers.py`): `.pdf`, `.docx`, `.xlsx`, `.txt`, `.md`, `.markdown`, `.csv`, `.json`, `.yaml`, `.yml`, `.log`, `.rst`, `.html`, `.xml`.
  - Files uploaded via `POST /documents/upload` (`auto_ingest=True`) or added/removed directly in `data/documents/` are automatically synced into `pgvector` on backend startup and via background detection on `GET /health` and `GET /documents`.
- **Unified Talent + Assistant Intelligence**: Questions asked in the main **AI Assistant** can read indexed **Email AI Talent** job descriptions, evaluation rubrics, candidate scores, and interview statuses directly alongside documents and connected workspace sources.

### 2. Switchable AI Providers (`Ollama` & `Gemini`)
- **Primary Local Provider — Ollama (`AI_PROVIDER=ollama`)**:
  - Chat model: `qwen3:8b` (`keep_alive: "30m"`, `num_ctx: 4096`, background startup warmup)
  - Embedding model: `qwen3-embedding:0.6b` (`1024`-dimensional vectors, pinned to CPU `num_gpu: 0` to keep GPU VRAM free for the chat LLM)
- **Optional Cloud Provider — Google Gemini (`AI_PROVIDER=gemini`)**:
  - Chat model: `models/gemini-2.5-flash`
  - Embedding model: `models/gemini-embedding-001` (`1024`-dim)
- **Live Sidebar Switcher (`GET /ai/provider`, `POST /ai/provider`)**: Switch between **Ollama** and **Gemini** at runtime from the sidebar without restarting the server.
- **Automatic Vector Dimension Migration (`init_db`)**: Automatically adapts `document_chunks.embedding` to `settings.EMBEDDING_DIM` (`1024`).

### 3. Enterprise OAuth 2.0 & Workspace Connectors
- PKCE-enabled OAuth 2.0 session & encrypted token storage (`cryptography` key at `data/.token_key`) with webhook/manual sync support:
  - **Gmail** (`gmail`)
  - **Google Calendar** (`google_calendar`)
  - **Microsoft Outlook** (`outlook`)
  - **Slack** (`slack`)
  - **GitHub** (`github`)
  - **Notion** (`notion`)
  - **Google Drive** (`google_drive`)

### 4. Email AI Talent (Automated Recruitment Pipeline)
- **Job & Rubric Management**: Create, edit, archive, delete, and re-evaluate recruitment jobs (`recruitment_jobs`) with weighted AI scoring rubrics.
- **Multi-Source Resume Ingestion**:
  - Sync candidate emails and resume attachments from **Gmail** (`POST /talent/jobs/{job_id}/sync-gmail`) and **Outlook** (`POST /talent/jobs/{job_id}/sync-outlook`) with `7d`, `30d`, and custom date filters.
  - Direct resume upload via UI (`POST /talent/jobs/{job_id}/upload`).
- **Zero Resume Retention Policy**:
  - Uploaded and synced resume documents are processed transiently in memory only.
  - Only extracted candidate profiles, AI evaluation scores, stage records, and evidence are persisted in PostgreSQL (`candidates`, `candidate_evaluations`, `candidate_stages`, `candidate_activities`).
  - Original uploaded files, temporary buffers, `resume_text`, and `resume_filename` are cleared immediately after extraction; no raw resume attachments are stored or displayed in the UI or `documents` table.
- **Candidate Lifecycle & Interview Management (Step 5C)**:
  - HR approval/rejection decisions, call notes, candidate availability checks, direct Google Calendar booking (`GET /talent/calendar/events`, `POST /talent/calendar/candidates/{candidate_id}/book`, booking deep-links), and interview status tracking (`Scheduled`, `Done`, `Not Yet`).
  - Per-job AI Q&A (`POST /talent/jobs/{job_id}/chat`) and soft-delete/auto-restore support.

---

## Architecture Overview

```mermaid
flowchart LR
    UI["React + Vite Frontend (Port 5173)"] --> API["FastAPI Backend (Port 8000)"]
    API --> RAG["Hybrid Retrieval & Ingestion"]
    API --> Talent["Email AI Talent & Calendar Router"]
    API --> Auth["OAuth 2.0 & Connectors"]
    RAG --> PG["PostgreSQL + pgvector + TSVECTOR"]
    Talent --> PG
    Auth --> PG
    API --> Redis["Redis"]
    RAG --> AI["Ollama (qwen3:8b / qwen3-embedding:0.6b) or Gemini"]
    Talent --> AI
```

---

## Repository Structure

```text
enterprise-ai-assistant/
├── backend/
│   ├── main.py                 # FastAPI app, startup warmup/auto-sync, chat, documents, talent routes
│   ├── config.py               # Pydantic settings (.env), Ollama/Gemini runtime switching
│   ├── database.py             # SQLAlchemy models, pgvector schema, init_db, health checks
│   ├── ai_provider.py          # Ollama & Gemini LLM/embedding wrappers, warmup, JSON/text generation
│   ├── ingestion.py            # Local file discovery, chunking, pgvector upsert, auto-sync
│   ├── retrieval.py            # Hybrid pgvector + TSVECTOR retrieval & SSE streaming
│   ├── parsers.py              # Text extraction (PDF, DOCX, XLSX, CSV, MD, JSON, YAML, etc.)
│   ├── mentions.py             # @-mention resolution across documents, connectors, and talent
│   ├── auth.py                 # Session cookies, OAuth 2.0 PKCE flows, /auth endpoints
│   ├── talent.py               # Recruitment jobs, email/upload extraction, rubric scoring, scheduling
│   ├── talent_calendar.py      # /talent/calendar/* router for Google Calendar integration
│   └── connectors/             # base_connector + gmail, google_calendar, google_drive, outlook, slack, github, notion
├── frontend/
│   ├── src/
│   │   ├── App.tsx             # Route state (/ , /documents, /jobs/:id), OAuth notices, layout
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx   # Main AI Assistant workspace
│   │   │   ├── Documents.tsx   # Local document management & index stats
│   │   │   └── TalentPipeline.tsx # Email AI Talent workflow & interview management
│   │   ├── components/         # Sidebar (AI Provider switcher), ChatWindow, MessageBubble, DocumentUpload, CandidateStagePanel, IntegrationsModal
│   │   └── services/api.ts     # Typed Axios/fetch client & SSE stream helper
│   └── package.json
├── data/documents/             # Local knowledge base folder (auto-synced to pgvector)
├── docker-compose.yml          # PostgreSQL (pgvector:pg16) & Redis (7-alpine)
└── requirements.txt            # Python backend dependencies
```

---

## Prerequisites

- **Python** `3.11+`
- **Node.js** `18+` / `npm`
- **PostgreSQL 16 with `pgvector`** (local Docker via `docker-compose.yml` or hosted Supabase PostgreSQL)
- **Redis 7** (optional/local via `docker-compose.yml`)
- **Ollama** (recommended default AI runtime):
  ```bash
  ollama pull qwen3:8b
  ollama pull qwen3-embedding:0.6b
  ```

---

## Environment Configuration (`.env`)

Create a `.env` file in the repository root (never commit secrets):

```env
# AI PROVIDER (ollama | gemini)
AI_PROVIDER=ollama

# OLLAMA
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_CHAT_MODEL=qwen3:8b
OLLAMA_EMBED_MODEL=qwen3-embedding:0.6b

# GEMINI (optional fallback / UI toggle)
GOOGLE_API_KEY=your_google_api_key_here
GEMINI_MODEL=models/gemini-2.5-flash
GEMINI_EMBEDDING_MODEL=models/gemini-embedding-001

# VECTOR & HYBRID RETRIEVAL
EMBEDDING_DIM=1024
VECTOR_WEIGHT=0.6
BM25_WEIGHT=0.4

# DATABASE & CACHE
DATABASE_URL=postgresql+pg8000://enterprise_user:enterprise_pass@localhost:5432/enterprise_ai
REDIS_URL=redis://localhost:6379/0

# APP URLS
FRONTEND_URL=http://127.0.0.1:5173
BACKEND_URL=http://localhost:8000

# OPTIONAL OAUTH CREDENTIALS
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_CALENDAR_CLIENT_ID=
GOOGLE_CALENDAR_CLIENT_SECRET=
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_TENANT_ID=common
SLACK_CLIENT_ID=
SLACK_CLIENT_SECRET=
GITHUB_CLIENT_ID=
GITHUB_CLIENT_SECRET=
NOTION_CLIENT_ID=
NOTION_CLIENT_SECRET=
```

---

## Running Locally

### 1. Start PostgreSQL & Redis (Docker)
If you are using local Docker databases instead of a hosted database:
```bash
docker compose up -d
```

### 2. Start Ollama
Ensure the Ollama service is running at `http://localhost:11434`:
```bash
ollama list
```

### 3. Install & Run Backend
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Launch FastAPI (avoid --reload on Windows if App Control restricts child processes)
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```
API docs are available at `http://localhost:8000/docs`.

### 4. Install & Run Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://127.0.0.1:5173`.

---

## Main API Endpoints

- **System & AI Provider**: `GET /`, `GET /health`, `GET /ai/provider`, `POST /ai/provider`
- **Documents & Knowledge Base**: `GET /documents`, `POST /documents/upload`, `POST /ingest`, `GET /mentions/search`, `POST /query`, `POST /query/stream`, `POST /retrieve`
- **OAuth & Connectors**: `GET /auth/me`, `GET /auth/oauth/{provider}/start`, `GET /auth/oauth/{provider}/callback`, `DELETE /auth/oauth/{provider}`, `POST /connectors/{provider}/sync`, `POST /webhooks/{provider}`
- **Email AI Talent**:
  - Jobs: `GET /talent/jobs`, `POST /talent/jobs`, `PUT /talent/jobs/{job_id}`, `POST /talent/jobs/{job_id}/archive`, `DELETE /talent/jobs/{job_id}`, `POST /talent/jobs/{job_id}/chat`
  - Candidates & Ingestion: `GET /talent/jobs/{job_id}/candidates`, `POST /talent/jobs/{job_id}/sync-gmail`, `POST /talent/jobs/{job_id}/sync-outlook`, `POST /talent/jobs/{job_id}/upload`, `POST /talent/jobs/{job_id}/reevaluate`, `DELETE /talent/candidates/{candidate_id}`, `POST /talent/candidates/{candidate_id}/restore`
  - Stage & Interviews: `POST /talent/candidates/{candidate_id}/decision`, `POST /talent/candidates/{candidate_id}/call`, `POST /talent/candidates/{candidate_id}/check-availability`, `POST /talent/candidates/{candidate_id}/schedule-interview`, `POST /talent/candidates/{candidate_id}/interview-status`
- **Google Calendar (`/talent/calendar`)**: `GET /talent/calendar/events`, `GET /talent/calendar/candidates/{candidate_id}/booking-link`, `POST /talent/calendar/candidates/{candidate_id}/availability`, `POST /talent/calendar/candidates/{candidate_id}/book`

---

## Verification Checks

```powershell
# Backend syntax check
.\venv\Scripts\python.exe -m py_compile backend/main.py backend/ingestion.py backend/retrieval.py backend/talent.py backend/ai_provider.py

# Frontend lint & production build
npm --prefix frontend run lint
npm --prefix frontend run build
```
