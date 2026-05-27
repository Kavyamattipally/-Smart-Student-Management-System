# OpenPrep — Smart Student Management System

A **Flask** web app for placement prep: profiles, checklist progress against external practice links, readiness dashboards, optional **AI coach** and **resume** help (Groq or OpenAI), file uploads, and CSV export.

## Quick start

**Where:** project folder (where `app.py` lives).  
**Prerequisites:** Python 3.10+.

```bash
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000** in your browser.

Optional: create `.env` beside `app.py` with `GROQ_API_KEY` (and/or `OPENAI_API_KEY`) for AI features. Use `FLASK_SECRET_KEY` for sessions in any shared deployment.

## Full documentation

Everything else — architecture, data files, every route, scoring, checklist behavior, tests, and security notes — is in:

**[PROJECT_DETAILS.md](PROJECT_DETAILS.md)**

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

## Health check

`GET /health` returns JSON: `{"status":"ok","service":"openprep"}`.
