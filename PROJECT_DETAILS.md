# OpenPrep — Project documentation

This document describes the **Smart Student Management System / OpenPrep** web app: what it is for, how it works, how data flows, and how to run and test it locally.

For a one-screen quick start, see [README.md](README.md).

---

## Table of contents

1. [What this project is](#what-this-project-is)
2. [Purpose and who it serves](#purpose-and-who-it-serves)
3. [High-level architecture](#high-level-architecture)
4. [Tech stack](#tech-stack)
5. [How the application works](#how-the-application-works)
6. [Data storage and files](#data-storage-and-files)
7. [Profiles and IDs](#profiles-and-ids)
8. [Readiness and scoring](#readiness-and-scoring)
9. [Learning checklist and external resources](#learning-checklist-and-external-resources)
10. [Quick join vs New profile](#quick-join-vs-new-profile)
11. [AI coach and resume polish](#ai-coach-and-resume-polish)
12. [File uploads](#file-uploads)
13. [Routes (URL reference)](#routes-url-reference)
14. [Environment variables](#environment-variables)
15. [Where and how to run](#where-and-how-to-run)
16. [Automated tests](#automated-tests)
17. [Demo data](#demo-data)
18. [Security and deployment notes](#security-and-deployment-notes)
19. [Project folder structure](#project-folder-structure)

---

## What this project is

**OpenPrep** is a **local-first Flask web application** that helps students manage placement preparation in one place. It is branded in the UI as **OpenPrep** (“checklist, resume, and coach — one private workspace”).

It is **not** a replacement for LeetCode, takeUforward, or other practice sites. Instead, it:

- Stores **your** profiles and progress locally (JSON + optional file uploads).
- Links out to **real** external practice and reading URLs (curriculum-driven).
- Tracks a **checklist** of which items you completed (per profile).
- Combines **skill marks** (self/rubric-style subject scores) with **checklist completion** into a **readiness** score.
- Offers **AI-assisted** coaching and resume polish when you configure an LLM API key.

---

## Purpose and who it serves

| Audience | Use |
|----------|-----|
| Students (CSE / IT / related) | Track prep tracks (product / service / competitive / non-technical), log progress, attach files, use checklist + dashboards. |
| Mentors / self-hosters | Run locally or on a small server; export CSV; use directory and reports. |

Typical workflow:

1. **Quick join** or **New profile** → get an **OpenPrep ID** (`OP` + six digits).
2. **Pin** a workspace (session bookmark) to jump back quickly.
3. Open **Track checklist** → follow external links → mark items done for that profile.
4. Use **AI coach** / **Resume** (optional) with API keys.
5. **Export CSV** for offline review.

---

## High-level architecture

```text
Browser  →  Flask (`app.py`)  →  Jinja2 templates (`templates/`)
                    ↓
            JSON files (`data/*.json`)
            Upload folder (`uploads/`)
            Optional: Groq or OpenAI HTTP APIs (coach / resume)
```

- **Server-rendered pages**: HTML built from templates; minimal JavaScript in `static/app.js` (copy buttons, uploads, checklist hints).
- **No database server**: all persistent app state for students lives in `data/students.json`. Curriculum and company blurbs live in `data/curriculum.json` and `data/companies.json`.

---

## Tech stack

| Layer | Technology |
|-------|------------|
| Runtime | Python 3.10+ recommended |
| Web framework | Flask 3.x |
| Config | `python-dotenv` (optional `.env` beside `app.py`) |
| Frontend | HTML, CSS (`static/styles.css`), small amount of vanilla JS |

Dependencies are listed in `requirements.txt` (currently Flask and python-dotenv).

---

## How the application works

### Request lifecycle

1. Flask receives HTTP request.
2. `load_students()` reads `data/students.json`, migrates each record (missing keys, canonical IDs), and may rewrite the file if IDs were normalized.
3. Routes load or update student dicts, curriculum, etc., then `render_template(...)` or `redirect(...)`.
4. **Flash messages** show one-time feedback after redirects (success/error).

### Session (“pinned workspace”)

- Session key stores the **active profile id** (`OP######` or legacy alias).
- **Home** (`/`) redirects to that profile’s workspace if a valid pinned id exists.
- **Quick join** / **New profile** (on success) pin the new profile and redirect to **My workspace** (`/students/<id>`).

### Student lifecycle

- **Create**: Quick join (`/join`) or New profile (`/students/new`).
- **Read**: Profile detail, reports, learning pages.
- **Update**: Edit profile, progress log, uploads, checklist toggles, AI fields, resume polish text.
- **Delete**: Profile delete (from workspace) removes JSON row and attempts to delete linked upload files.

---

## Data storage and files

| Path | Role |
|------|------|
| `data/students.json` | All student profiles: identity, marks, notes, `completed_resources` slugs, attachments metadata, AI snapshots, etc. |
| `data/curriculum.json` | External hubs, weekly modules + task URLs, roadmap topics, non-technical signal links. Drives checklist slugs and learning UI. |
| `data/companies.json` | Company “tracks” and strategy cards shown on learning / profiles sidebars. |
| `uploads/` | Binary files from profile uploads; filenames are UUID-based and stored on each attachment row. |

If `students.json` is missing, it is created as `[]` on first access.

---

## Profiles and IDs

- **Canonical id**: `OP` followed by **exactly six digits** (e.g. `OP482917`).
- **Legacy ids**: Older ids are kept in `legacy_ids` so old bookmarks still resolve; GET routes may **302** to the canonical URL.
- **Roll / external id**: Optional `roll_no` for display and search; separate from the OpenPrep `OP` id.

---

## Readiness and scoring

Each profile has **marks** for six subjects (defaults often start at neutral **50** for new profiles):

- DSA, Aptitude, CS Fundamentals, Web Development, Projects, Communication

The app computes track-specific **skill readiness** (product vs service vs competitive vs non-technical) from those marks.

**Resource progress** counts how many checklist slugs in `data/curriculum.json` appear in `completed_resources`.

**Blended readiness** mixes skill readiness with checklist completion when the catalog has items (see `enrich_student` / `resource_progress_detail` in `app.py`).

The profile page shows rings/bars for checklist, week tasks, and interview signals.

---

## Learning checklist and external resources

- **`/learn`** — Checklist index: weekly modules + interview signals with links to resource pages.
- **`/learn/m/<module_slug>`** — One module’s tasks (external open + link to per-task checklist page).
- **`/learn/r/<slug>`** — One checklist item: external button + form to toggle done for a chosen profile.
- **`/learning`** — “External resources” hub: cards for LeetCode, takeUforward, etc., plus weekly plan grid.

Checklist completion is stored per student as a list of **string slugs** (e.g. `week-1-dsa-foundations-task-1`, `signal-resume-building`). Toggling is idempotent (same POST flips on/off).

Curriculum URLs are maintained in `data/curriculum.json` (not hard-coded in templates).

---

## Quick join vs New profile

Both flows now share the same **baseline record** (marks, attendance, empty optional fields) and the same **after-save behavior**: save → **pin session** → redirect to **My workspace** with the same welcome-style message.

| Flow | URL | Form |
|------|-----|------|
| Quick join | `/join` | Short: name, optional email/phone, track, interests. |
| New profile | `/students/new` | Longer: roll, target role, notes, same track list. |

Cross-links exist between the two forms.

---

## AI coach and resume polish

Optional features that call **Groq** (preferred) or **OpenAI** over HTTPS:

- **AI coach** (`/students/<id>/ai-coach`): generates a prep plan paragraph; can refresh; snapshot stored on profile.
- **Resume builder** (`/students/<id>/resume`): helps polish draft text; downloadable `.txt` where implemented.

If no API key is set, UI still loads; coach shows configuration hints instead of generated text.

`.env` next to `app.py` is parsed with **override** so keys in the file beat stale shell variables (see `load_dotenv(..., override=True)` in `app.py`).

---

## File uploads

- **Endpoint**: POST to upload from the profile page (`/students/<id>/upload`).
- **Allowed extensions**: `pdf`, `png`, `jpg`, `jpeg`, `doc`, `docx`, `txt`.
- **Max size**: 5 MB (Flask `MAX_CONTENT_LENGTH`).
- **Serving**: `GET /files/<stored_name>` only serves names that appear on some profile’s attachment list, and rejects path-like names (`/`, `\`, `..`) to avoid traversal.

---

## Routes (URL reference)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Home; redirects to pinned profile workspace if valid. |
| GET | `/profiles` | Directory with search/sort/filters. |
| GET/POST | `/join` | Quick join. |
| POST | `/session/profile/<student_id>` | Pin workspace. |
| POST | `/session/clear` | Clear pinned workspace. |
| GET | `/students/<student_id>` | Profile workspace (dashboard, progress, uploads, notes). |
| GET | `/students/<student_id>/ai-coach` | AI coach. |
| POST | `/students/<student_id>/ai-coach/clear` | Clear saved coach text. |
| GET | `/students/<student_id>/polish.txt` | Download polished resume text. |
| GET/POST | `/students/<student_id>/resume` | Resume studio. |
| POST | `/students/<student_id>/progress` | Add progress log line. |
| POST | `/students/<student_id>/upload` | Upload attachment. |
| POST | `/students/<student_id>/attachments/<index>/delete` | Delete attachment. |
| GET | `/files/<stored_name>` | Serve allowed upload. |
| GET | `/reports` | Cohort reports. |
| GET | `/learning` | External resources hub. |
| GET | `/learn` | Checklist index. |
| GET | `/learn/m/<module_slug>` | Module tasks. |
| GET | `/learn/r/<slug>` | Single checklist resource + toggle form. |
| POST | `/resources/checklist/<slug>/toggle` | Toggle checklist item (form: `student_id`, optional safe `next`). |
| POST | `/students/<student_id>/resources/<slug>/toggle` | Legacy toggle URL (same behavior). |
| GET | `/export.csv` | Export enriched students CSV. |
| POST | `/demo-data` | Load built-in demo students (only if store is empty). |
| GET/POST | `/students/new` | New profile form. |
| GET/POST | `/students/<student_id>/edit` | Edit profile. |
| POST | `/students/<student_id>/delete` | Delete profile. |
| GET | `/health` | JSON `{"status":"ok","service":"openprep"}` for probes. |

---

## Environment variables

Create a `.env` file in the **project root** (same folder as `app.py`) if you use AI features or want a non-default secret.

| Variable | Required | Purpose |
|----------|----------|---------|
| `FLASK_SECRET_KEY` | Recommended in production | Flask session signing. Default exists for local demo only. |
| `GROQ_API_KEY` | Optional | Enables Groq chat for coach/resume. |
| `GROQ_MODEL` | Optional | Groq model id (default `llama-3.3-70b-versatile`). |
| `OPENAI_API_KEY` | Optional | Used if Groq key absent. |
| `OPENAI_MODEL` | Optional | OpenAI model (default `gpt-4o-mini`). |
| `GROQ_DEBUG` | Optional | Set to `1` / `true` to log limited 401 debug info. |

Never commit real API keys or production secrets to git.

---

## Where and how to run

### Where

- **Machine**: Your laptop or any host with Python 3.10+.
- **Directory**: The project root — the folder that contains `app.py`, `data/`, `templates/`, and `static/`.

### Prerequisites

- Python **3.10** or newer installed and on `PATH`.
- (Recommended) A virtual environment in the project folder.

### Install dependencies

**Windows (PowerShell)**

```powershell
cd "C:\path\to\Project-1_ Smart Student Management System"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux (bash)**

```bash
cd /path/to/Project-1_\ Smart\ Student\ Management\ System
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Run the development server

```bash
python app.py
```

By default Flask serves at **`http://127.0.0.1:5000`**. Open that URL in a browser.

Alternative (explicit Flask CLI):

```bash
set FLASK_APP=app.py
flask run
```

(On Unix: `export FLASK_APP=app.py` then `flask run`.)

### Stop the server

Press **Ctrl+C** in the terminal where it is running.

---

## Automated tests

Smoke tests live under `tests/` and use the standard library only.

From the project root:

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

They use a temporary `students.json` path where needed so your real data file is not modified.

---

## Demo data

If `data/students.json` is **empty** (`[]`), the home flow can offer loading **demo students** via POST to `/demo-data` (when exposed in the UI). After load, demo rows receive new `OP######` ids during save/migration.

---

## Security and deployment notes

- Designed for **local or trusted small deployments**. There is no built-in multi-user auth; anyone who can reach the server can use the UI.
- Use a strong **`FLASK_SECRET_KEY`** in production and HTTPS reverse proxy as appropriate.
- **Do not** expose the app to the public internet without reviewing authentication, rate limits, and backups.
- Uploaded files are constrained by extension and size; attachment download checks membership in student records.

---

## Project folder structure

```text
Project root/
├── app.py                 # Flask app, routes, business logic
├── requirements.txt       # Python dependencies
├── README.md              # Short quick start
├── PROJECT_DETAILS.md     # This file
├── .env                   # Local secrets (optional; do not commit)
├── data/
│   ├── students.json      # Profiles (created if missing)
│   ├── curriculum.json    # Checklist + external URLs
│   └── companies.json     # Track blurbs for UI
├── templates/             # Jinja2 HTML
├── static/
│   ├── styles.css
│   └── app.js
├── uploads/               # Created when first upload runs
└── tests/
    ├── __init__.py
    └── test_smoke.py
```

---

## Glossary

| Term | Meaning |
|------|---------|
| OpenPrep | Product name shown in the UI for this app. |
| Checklist slug | Stable string id for one curriculum task or signal; stored in `completed_resources`. |
| Pinned workspace | Session value pointing at the active `OP######` profile. |
| External hub | Curated outbound link (LeetCode, GFG, etc.); practice happens on that site. |

---

## Getting help when something breaks

1. Read the **flash message** at the top of the page after an action.
2. Check the **terminal** where `python app.py` is running for tracebacks.
3. For **401** from Groq, verify `GROQ_API_KEY` in `.env` and optional `GROQ_DEBUG`.
4. If checklist links 404, update URLs in `data/curriculum.json` (external sites change paths).

---

*Last updated to match the codebase layout and routes described above.*
