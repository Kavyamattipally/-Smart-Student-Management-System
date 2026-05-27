from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.utils import secure_filename


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "placement-prep-demo-key")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent
try:
    from dotenv import load_dotenv

    # override=True: values in .env replace any stale GROQ_API_KEY from the OS/shell (fixes HTTP 401 after rotating keys).
    load_dotenv(BASE_DIR / ".env", override=True)
except ImportError:
    pass
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
DATA_FILE = DATA_DIR / "students.json"
CURRICULUM_FILE = DATA_DIR / "curriculum.json"
COMPANIES_FILE = DATA_DIR / "companies.json"

SESSION_PROFILE = "active_profile_id"
ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "doc", "docx", "txt"}
PROGRESS_LOG_LIMIT = 60

# Canonical profile id: letters "OP" + exactly six decimal digits (e.g. OP482917). Allocated at random, unique in this store.
OPENPREP_ID_RE = re.compile(r"^OP(\d{6})$", re.IGNORECASE)


def collect_reserved_profile_keys(students: list[dict]) -> set[str]:
    """Lowercase ids in use (canonical + legacy) to avoid collisions when allocating."""
    keys: set[str] = set()
    for st in students:
        sid = str(st.get("id", "")).strip()
        if sid:
            keys.add(sid.lower())
        for x in st.get("legacy_ids") or []:
            if isinstance(x, str) and x.strip():
                keys.add(x.strip().lower())
    return keys


def allocate_openprep_user_id(students: list[dict]) -> str:
    """Return a new OP + six random digits, unique against all ids and legacy_ids on disk."""
    keys = collect_reserved_profile_keys(students)
    for _ in range(400):
        cand = f"OP{secrets.randbelow(1_000_000):06d}"
        if cand.lower() not in keys:
            keys.add(cand.lower())
            return cand
    raise RuntimeError("Could not allocate a unique OpenPrep profile id")


def ensure_canonical_openprep_ids(students: list[dict]) -> bool:
    """Normalize every record to OP######; push former ids into legacy_ids so old URLs keep working."""
    changed = False
    for st in students:
        sid = str(st.get("id", "")).strip()
        m = OPENPREP_ID_RE.fullmatch(sid)
        if m:
            canon = f"OP{m.group(1)}"
            if sid != canon:
                st["id"] = canon
                changed = True
            continue
        old_id = sid
        new_id = allocate_openprep_user_id(students)
        st["id"] = new_id
        if old_id:
            legs = st.setdefault("legacy_ids", [])
            if isinstance(legs, list) and old_id not in legs:
                legs.append(old_id)
        changed = True
    return changed


_RESOURCE_CATALOG: list[dict] | None = None
_RESOURCE_CATALOG_MTIME: float | None = None


SUBJECTS = (
    "dsa",
    "aptitude",
    "cs_fundamentals",
    "web_development",
    "projects",
    "communication",
)
SUBJECT_LABELS = {
    "dsa": "DSA",
    "aptitude": "Aptitude",
    "cs_fundamentals": "CS Fundamentals",
    "web_development": "Web Development",
    "projects": "Projects",
    "communication": "Communication",
}

DEMO_STUDENTS = [
    {
        "roll_no": "PP101",
        "name": "Ananya Rao",
        "email": "ananya.rao@example.com",
        "phone": "9876543210",
        "course": "CSE - AI",
        "year": "2nd Year",
        "company_track": "Product-Based",
        "target_role": "Software Development Engineer",
        "problems_solved": 420,
        "mock_interviews": 8,
        "gender": "Female",
        "dob": "2005-08-14",
        "guardian": "Meera Rao",
        "address": "Hyderabad",
        "status": "Active",
        "attendance": 94,
        "notes": "Product-track candidate with strong DSA and project portfolio.",
        "marks": {
            "dsa": 94,
            "aptitude": 82,
            "cs_fundamentals": 88,
            "web_development": 90,
            "projects": 96,
            "communication": 84,
        },
    },
    {
        "roll_no": "PP102",
        "name": "Rohan Mehta",
        "email": "rohan.mehta@example.com",
        "phone": "9876501234",
        "course": "CSE - Data Science",
        "year": "3rd Year",
        "company_track": "Service-Based",
        "target_role": "Associate Software Engineer",
        "problems_solved": 180,
        "mock_interviews": 4,
        "gender": "Male",
        "dob": "2004-11-20",
        "guardian": "Kavita Mehta",
        "address": "Pune",
        "status": "Active",
        "attendance": 81,
        "notes": "Service-track candidate with good aptitude and steady fundamentals.",
        "marks": {
            "dsa": 76,
            "aptitude": 88,
            "cs_fundamentals": 82,
            "web_development": 78,
            "projects": 74,
            "communication": 86,
        },
    },
    {
        "roll_no": "PP103",
        "name": "Sara Khan",
        "email": "sara.khan@example.com",
        "phone": "9988776655",
        "course": "CSE - Cyber Security",
        "year": "1st Year",
        "company_track": "Competitive Coding",
        "target_role": "Coding Contest / Internship",
        "problems_solved": 260,
        "mock_interviews": 2,
        "gender": "Female",
        "dob": "2006-03-09",
        "guardian": "Imran Khan",
        "address": "Delhi",
        "status": "Active",
        "attendance": 72,
        "notes": "Competitive-track candidate. Needs consistency and interview practice.",
        "marks": {
            "dsa": 84,
            "aptitude": 72,
            "cs_fundamentals": 70,
            "web_development": 66,
            "projects": 62,
            "communication": 64,
        },
    },
    {
        "roll_no": "PP104",
        "name": "Vikram Iyer",
        "email": "vikram.iyer@example.com",
        "phone": "9123456780",
        "course": "IT",
        "year": "4th Year",
        "company_track": "Product-Based",
        "target_role": "Backend Developer",
        "problems_solved": 95,
        "mock_interviews": 1,
        "gender": "Male",
        "dob": "2003-06-27",
        "guardian": "Lakshmi Iyer",
        "address": "Chennai",
        "status": "Active",
        "attendance": 63,
        "notes": "Needs a focused 30-day plan before product-company interviews.",
        "marks": {
            "dsa": 58,
            "aptitude": 64,
            "cs_fundamentals": 61,
            "web_development": 66,
            "projects": 55,
            "communication": 62,
        },
    },
]


def ensure_data_file() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    if not DATA_FILE.exists():
        DATA_FILE.write_text("[]", encoding="utf-8")


def ensure_upload_dir() -> None:
    UPLOAD_DIR.mkdir(exist_ok=True)


def migrate_student_record(student: dict) -> dict:
    if "id" not in student:
        student["id"] = ""
    student.setdefault("roll_no", "")
    student.setdefault("linkedin", "")
    student.setdefault("skills", "")
    student.setdefault("education_summary", "")
    student.setdefault("experience_summary", "")
    student.setdefault("achievements", "")
    student.setdefault("progress_log", [])
    student.setdefault("attachments", [])
    student.setdefault("completed_resources", [])
    student.setdefault("interests", "")
    student.setdefault("polished_resume", "")
    student.setdefault("polished_resume_at", "")
    student.setdefault("ai_coach_snapshot", "")
    student.setdefault("ai_coach_at", "")
    student.setdefault("ai_coach_focus", "")
    student.setdefault("legacy_ids", [])
    if not isinstance(student.get("legacy_ids"), list):
        student["legacy_ids"] = []
    if not isinstance(student.get("progress_log"), list):
        student["progress_log"] = []
    if not isinstance(student.get("attachments"), list):
        student["attachments"] = []
    if not isinstance(student.get("completed_resources"), list):
        student["completed_resources"] = []
    return student


def new_profile_defaults_dict(new_id: str) -> dict:
    """Shared baseline for Quick join and New profile — one neutral skill + checklist starting point."""
    return {
        "id": new_id,
        "roll_no": "",
        "name": "",
        "email": "",
        "phone": "",
        "course": "",
        "year": "1st Year",
        "company_track": "Product-Based",
        "target_role": "",
        "interests": "",
        "problems_solved": 0,
        "mock_interviews": 0,
        "gender": "",
        "dob": "",
        "guardian": "",
        "address": "",
        "status": "Active",
        "attendance": 70,
        "notes": "",
        "linkedin": "",
        "skills": "",
        "education_summary": "",
        "experience_summary": "",
        "achievements": "",
        "marks": {subject: 50.0 for subject in SUBJECTS},
    }


def new_student_migrated(new_id: str) -> dict:
    return migrate_student_record(new_profile_defaults_dict(new_id))


def load_students() -> list[dict]:
    ensure_data_file()
    try:
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return []
    students = [migrate_student_record(dict(s)) for s in raw]
    if ensure_canonical_openprep_ids(students):
        save_students(students)
    return students


def save_students(students: list[dict]) -> None:
    ensure_data_file()
    DATA_FILE.write_text(json.dumps(students, indent=2), encoding="utf-8")


def load_json_file(path: Path, fallback):
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return fallback


def slugify_label(text: str) -> str:
    text = (text or "").lower().strip()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def _normalize_weekly_task(task) -> dict[str, str | None]:
    """Curriculum tasks may be plain strings or {title, url, provider, link_label}."""
    if isinstance(task, str):
        t = task.strip()
        return {"title": t, "external_url": None, "external_label": None, "provider": None}
    if isinstance(task, dict):
        title = (task.get("title") or task.get("label") or "").strip()
        url = (task.get("url") or task.get("external_url") or "").strip() or None
        provider = (task.get("provider") or task.get("source") or "").strip() or None
        link_label = (task.get("link_label") or "").strip() or None
        return {
            "title": title or "Task",
            "external_url": url,
            "external_label": link_label,
            "provider": provider,
        }
    return {"title": "Task", "external_url": None, "external_label": None, "provider": None}


def _normalize_signal_entry(entry) -> dict[str, str | None]:
    if isinstance(entry, str):
        lab = entry.strip()
        return {"label": lab, "external_url": None, "provider": None}
    if isinstance(entry, dict):
        label = (entry.get("label") or entry.get("title") or "").strip() or "Signal"
        url = (entry.get("url") or entry.get("external_url") or "").strip() or None
        provider = (entry.get("provider") or entry.get("source") or "").strip() or None
        return {"label": label, "external_url": url, "provider": provider}
    return {"label": "Signal", "external_url": None, "provider": None}


def load_learning_content() -> dict:
    curriculum = load_json_file(CURRICULUM_FILE, {})
    companies = load_json_file(COMPANIES_FILE, {})
    weekly = []
    for mod in curriculum.get("weekly_modules", []):
        m = dict(mod)
        ms = m.setdefault("slug", slugify_label(f"{m.get('week', '')}-{m.get('title', '')}"))
        norm_tasks = []
        for i, task in enumerate(m.get("tasks") or []):
            n = _normalize_weekly_task(task)
            norm_tasks.append({**n, "checklist_slug": f"{ms}-task-{i + 1}"})
        m["tasks"] = norm_tasks
        weekly.append(m)
    signal_links = []
    for entry in curriculum.get("non_technical", []):
        n = _normalize_signal_entry(entry)
        signal_links.append({**n, "slug": f"signal-{slugify_label(n['label'])}"})
    return {
        "curriculum": curriculum,
        "companies": companies,
        "weekly_modules": weekly,
        "roadmap": curriculum.get("roadmap", []),
        "non_technical": curriculum.get("non_technical", []),
        "signal_links": signal_links,
        "external_hubs": curriculum.get("external_hubs", []),
        "company_tracks": companies.get("tracks", []),
        "featured_companies": companies.get("featured_companies", []),
    }


def build_resource_catalog() -> list[dict]:
    curriculum = load_json_file(CURRICULUM_FILE, {})
    out: list[dict] = []
    for mod in curriculum.get("weekly_modules", []):
        ms = mod.get("slug") or slugify_label(f"{mod.get('week', '')}-{mod.get('title', '')}")
        title = mod.get("title", "Module")
        for i, task in enumerate(mod.get("tasks") or []):
            n = _normalize_weekly_task(task)
            ts = f"{ms}-task-{i + 1}"
            out.append(
                {
                    "slug": ts,
                    "kind": "task",
                    "title": n["title"],
                    "external_url": n["external_url"],
                    "external_label": n["external_label"],
                    "provider": n["provider"],
                    "module_slug": ms,
                    "module_title": title,
                    "week": mod.get("week", ""),
                }
            )
    for entry in curriculum.get("non_technical", []):
        n = _normalize_signal_entry(entry)
        ss = f"signal-{slugify_label(n['label'])}"
        out.append(
            {
                "slug": ss,
                "kind": "signal",
                "title": n["label"],
                "external_url": n["external_url"],
                "external_label": None,
                "provider": n["provider"],
                "module_slug": None,
                "module_title": "Interview signals",
                "week": "",
            }
        )
    return out


def get_resource_catalog() -> list[dict]:
    global _RESOURCE_CATALOG, _RESOURCE_CATALOG_MTIME
    try:
        mtime = CURRICULUM_FILE.stat().st_mtime
    except OSError:
        mtime = None
    if _RESOURCE_CATALOG is None or _RESOURCE_CATALOG_MTIME != mtime:
        _RESOURCE_CATALOG = build_resource_catalog()
        _RESOURCE_CATALOG_MTIME = mtime
    return _RESOURCE_CATALOG


def resource_slug_set() -> set[str]:
    return {r["slug"] for r in get_resource_catalog()}


def _is_safe_relative_app_path(path: str) -> bool:
    """Reject open redirects and odd control characters; allow same-origin paths only."""
    p = (path or "").strip()
    if not p.startswith("/") or p.startswith("//"):
        return False
    if any(c in p for c in ("\n", "\r", "\x00", "\\")):
        return False
    return True


def _redirect_after_checklist_toggle(slug: str) -> str:
    nxt = request.form.get("next") or ""
    if _is_safe_relative_app_path(nxt):
        return nxt
    row = next((r for r in get_resource_catalog() if r["slug"] == slug), None)
    if row and row.get("module_slug"):
        return url_for("learn_module", module_slug=row["module_slug"])
    return url_for("learn_resource", slug=slug)


def _flat_upload_stored_name(stored_name: str) -> str | None:
    """Attachment keys are single path segments under UPLOAD_DIR (no traversal)."""
    sn = (stored_name or "").strip()
    if not sn or "/" in sn or "\\" in sn or ".." in sn:
        return None
    return sn


def weekly_modules_for_learn() -> list[dict]:
    curriculum = load_json_file(CURRICULUM_FILE, {})
    rows = []
    for mod in curriculum.get("weekly_modules", []):
        ms = mod.get("slug") or slugify_label(f"{mod.get('week', '')}-{mod.get('title', '')}")
        tasks = []
        for i, task in enumerate(mod.get("tasks") or []):
            n = _normalize_weekly_task(task)
            tasks.append(
                {
                    "slug": f"{ms}-task-{i + 1}",
                    "title": n["title"],
                    "external_url": n["external_url"],
                    "external_label": n["external_label"],
                    "provider": n["provider"],
                }
            )
        rows.append(
            {
                "slug": ms,
                "week": mod.get("week", ""),
                "title": mod.get("title", ""),
                "goal": mod.get("goal", ""),
                "tasks": tasks,
            }
        )
    return rows


def resource_progress_detail(student: dict) -> dict:
    catalog = get_resource_catalog()
    total = len(catalog)
    slugs = resource_slug_set()
    done_raw = student.get("completed_resources") or []
    if not isinstance(done_raw, list):
        done_raw = []
    done_set = {x for x in done_raw if isinstance(x, str)} & slugs
    done = len(done_set)
    pct = round(100 * done / total) if total else 0
    tasks_total = sum(1 for r in catalog if r["kind"] == "task")
    signals_total = sum(1 for r in catalog if r["kind"] == "signal")
    tasks_done = sum(1 for r in catalog if r["kind"] == "task" and r["slug"] in done_set)
    signals_done = sum(1 for r in catalog if r["kind"] == "signal" and r["slug"] in done_set)
    w = done / total if total else 0.0
    return {
        "done": done,
        "total": total,
        "pct": pct,
        "done_set": done_set,
        "tasks_done": tasks_done,
        "tasks_total": tasks_total,
        "signals_done": signals_done,
        "signals_total": signals_total,
        "weight": w,
    }


def bounded_float(value: str, default: float = 0) -> float:
    try:
        return max(0, min(100, float(value or default)))
    except ValueError:
        return default


def positive_int(value: str, default: int = 0) -> int:
    try:
        return max(0, int(float(value or default)))
    except ValueError:
        return default


def mark_value(marks: dict, subject: str) -> float:
    legacy_subjects = {
        "dsa": ("data_structures", "programming", "math"),
        "aptitude": ("math", "science"),
        "cs_fundamentals": ("database", "computer", "science"),
        "web_development": ("computer", "english"),
        "projects": ("ai_ml", "computer", "web_development"),
        "communication": ("english",),
    }
    if subject in marks:
        return float(marks.get(subject) or 0)
    for legacy_subject in legacy_subjects.get(subject, ()):
        if legacy_subject in marks:
            return float(marks.get(legacy_subject) or 0)
    return 0


def calculate_grade(average: float) -> str:
    if average >= 90:
        return "A+"
    if average >= 80:
        return "A"
    if average >= 70:
        return "B"
    if average >= 60:
        return "C"
    if average >= 50:
        return "D"
    return "F"


def performance_label(average: float) -> str:
    if average >= 85:
        return "Interview Ready"
    if average >= 70:
        return "Almost Ready"
    if average >= 50:
        return "Needs Practice"
    return "High Priority"


def display_profile_ref(student: dict) -> str:
    roll = (student.get("roll_no") or "").strip()
    if roll:
        return roll
    sid = str(student.get("id") or "").strip()
    m = OPENPREP_ID_RE.fullmatch(sid)
    if m:
        return f"OP{m.group(1)}"
    if sid:
        return sid
    return "Open profile"


def enrich_student(student: dict) -> dict:
    marks = student.get("marks", {})
    normalized_marks = {subject: mark_value(marks, subject) for subject in SUBJECTS}
    total = sum(normalized_marks.values())
    average = round(total / len(SUBJECTS), 2)
    attendance = bounded_float(str(student.get("attendance") or 0))
    product_readiness = round(
        (
            normalized_marks["dsa"]
            + normalized_marks["cs_fundamentals"]
            + normalized_marks["projects"]
            + normalized_marks["web_development"]
        )
        / 4,
        2,
    )
    service_readiness = round(
        (
            normalized_marks["aptitude"]
            + normalized_marks["communication"]
            + normalized_marks["cs_fundamentals"]
        )
        / 3,
        2,
    )
    competitive_readiness = round(
        (normalized_marks["dsa"] + normalized_marks["aptitude"]) / 2,
        2,
    )
    non_technical_readiness = round(
        (
            normalized_marks["communication"] * 2
            + normalized_marks["aptitude"]
            + normalized_marks["projects"]
            + normalized_marks["web_development"] * 0.5
        )
        / 4.5,
        2,
    )
    company_track = student.get("company_track") or student.get("status") or "Product-Based"
    track_scores = {
        "Product-Based": product_readiness,
        "Service-Based": service_readiness,
        "Competitive Coding": competitive_readiness,
        "Non-Technical Roles": non_technical_readiness,
    }
    skill_readiness = track_scores.get(company_track, product_readiness)
    rp = resource_progress_detail(student)
    if rp["total"]:
        readiness_score = round(skill_readiness * (1 - rp["weight"]) + rp["pct"] * rp["weight"])
    else:
        readiness_score = skill_readiness
    return {
        **student,
        "status": student.get("status", "Active"),
        "year": student.get("year", "1st Year"),
        "company_track": company_track,
        "target_role": student.get("target_role", "Software Developer"),
        "interests": student.get("interests", ""),
        "problems_solved": int(float(student.get("problems_solved") or 0)),
        "mock_interviews": int(float(student.get("mock_interviews") or 0)),
        "gender": student.get("gender", ""),
        "dob": student.get("dob", ""),
        "guardian": student.get("guardian", ""),
        "address": student.get("address", ""),
        "notes": student.get("notes", ""),
        "attendance": max(0, min(100, attendance)),
        "marks": normalized_marks,
        "total": round(total, 2),
        "average": average,
        "readiness_score": readiness_score,
        "skill_readiness": skill_readiness,
        "resource_progress_pct": rp["pct"],
        "resource_done": rp["done"],
        "resource_total": rp["total"],
        "resource_tasks_done": rp["tasks_done"],
        "resource_tasks_total": rp["tasks_total"],
        "resource_signals_done": rp["signals_done"],
        "resource_signals_total": rp["signals_total"],
        "resource_weight": rp["weight"],
        "product_readiness": product_readiness,
        "service_readiness": service_readiness,
        "competitive_readiness": competitive_readiness,
        "non_technical_readiness": non_technical_readiness,
        "lab_readiness": product_readiness,
        "grade": calculate_grade(readiness_score),
        "performance": performance_label(readiness_score),
    }


def apply_profile_from_form(
    form_data,
    student_id: str | None = None,
    existing: dict | None = None,
) -> dict:
    if existing is None:
        sid = (student_id or "").strip()
        base = migrate_student_record({"id": sid})
    else:
        base = migrate_student_record(dict(existing))
        # Always keep the stored canonical id — the URL may still use a legacy alias.
    return {
        **base,
        "roll_no": form_data.get("roll_no", "").strip(),
        "name": form_data.get("name", "").strip(),
        "email": form_data.get("email", "").strip(),
        "phone": form_data.get("phone", "").strip(),
        "company_track": form_data.get("company_track", base.get("company_track", "Product-Based")).strip(),
        "target_role": form_data.get("target_role", "").strip(),
        "interests": form_data.get("interests", "").strip(),
        "notes": form_data.get("notes", "").strip(),
    }


def merge_preserved_fields(base: dict, incoming: dict) -> dict:
    preserved = {
        "progress_log": base.get("progress_log", []),
        "attachments": base.get("attachments", []),
        "completed_resources": base.get("completed_resources", []),
    }
    merged = {**base, **incoming}
    merged.update(preserved)
    return merged


def find_student(students: list[dict], student_id: str) -> dict | None:
    q = (student_id or "").strip()
    if not q:
        return None
    ql = q.lower()
    for student in students:
        sid = str(student.get("id", "")).strip()
        if sid.lower() == ql:
            return student
        legs = student.get("legacy_ids")
        if isinstance(legs, list):
            for alt in legs:
                if str(alt).strip().lower() == ql:
                    return student
    return None


def canonical_student_id(student: dict) -> str:
    return (student.get("id") or "").strip()


def redirect_student_to_canonical(student_id: str, student: dict, endpoint: str, **url_values) -> Response | None:
    """For GET requests: if URL used a legacy id, redirect to the canonical OP#### route."""
    if request.method != "GET":
        return None
    canon = canonical_student_id(student)
    if not canon or (student_id or "").strip().lower() == canon.lower():
        return None
    url_values = dict(url_values)
    url_values["student_id"] = canon
    loc = url_for(endpoint, **url_values)
    qs = request.query_string.decode()
    if qs:
        loc = f"{loc}?{qs}"
    return redirect(loc, code=302)


def subject_averages(students: list[dict]) -> dict:
    if not students:
        return {subject: 0 for subject in SUBJECTS}
    return {
        subject: round(
            sum(mark_value(student["marks"], subject) for student in students) / len(students),
            2,
        )
        for subject in SUBJECTS
    }


def course_summary(students: list[dict]) -> list[dict]:
    courses = {}
    for student in students:
        course = student["course"] or "Unassigned"
        courses.setdefault(course, []).append(student)

    summary = []
    for course, course_students in courses.items():
        summary.append(
            {
                "name": course,
                "count": len(course_students),
                "average": round(
                    sum(student["readiness_score"] for student in course_students)
                    / len(course_students),
                    2,
                ),
                "attendance": round(
                    sum(student["attendance"] for student in course_students) / len(course_students),
                    2,
                ),
            }
        )
    return sorted(summary, key=lambda item: item["average"], reverse=True)


def build_reports(students: list[dict]) -> dict:
    ranked = sorted(students, key=lambda student: student["readiness_score"], reverse=True)
    return {
        "honor_roll": [student for student in ranked if student["readiness_score"] >= 85],
        "intervention": [
            student
            for student in students
            if student["readiness_score"] < 65 or student["mock_interviews"] < 2
        ],
        "subject_averages": subject_averages(students),
        "course_summary": course_summary(students),
        "ranked": ranked,
    }


def dashboard_summary(students: list[dict]) -> dict:
    grade_counts = {grade: 0 for grade in ("A+", "A", "B", "C", "D", "F")}
    for student in students:
        grade_counts[student["grade"]] += 1

    topper = max(students, key=lambda student: student["readiness_score"], default=None)
    low_attendance = [student for student in students if student["attendance"] < 75]
    class_average = (
        round(sum(student["readiness_score"] for student in students) / len(students), 2)
        if students
        else 0
    )
    average_attendance = (
        round(sum(student["attendance"] for student in students) / len(students), 2)
        if students
        else 0
    )
    courses = sorted({student["course"] for student in students if student["course"]})
    subject_scores = subject_averages(students)
    strongest_subject = max(subject_scores.items(), key=lambda item: item[1], default=("N/A", 0))
    lab_ready = [student for student in students if student["readiness_score"] >= 75]
    project_risk = [
        student
        for student in students
        if student["readiness_score"] < 65 or student["mock_interviews"] < 2
    ]
    track_counts = {
        "Product-Based": 0,
        "Service-Based": 0,
        "Competitive Coding": 0,
        "Non-Technical Roles": 0,
    }
    for student in students:
        track_counts[student["company_track"]] = track_counts.get(student["company_track"], 0) + 1
    focus_areas = sorted(subject_scores.items(), key=lambda item: item[1])[:3]

    return {
        "grade_counts": grade_counts,
        "topper": topper,
        "low_attendance": low_attendance,
        "class_average": class_average,
        "average_attendance": average_attendance,
        "courses": courses,
        "strongest_subject": strongest_subject,
        "subject_averages": subject_scores,
        "lab_ready": lab_ready,
        "project_risk": project_risk,
        "track_counts": track_counts,
        "focus_areas": focus_areas,
    }


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def build_rule_based_suggestions(student: dict) -> list[str]:
    track = student.get("company_track", "Product-Based")
    tips: list[str] = []
    rp = resource_progress_detail(student)
    if rp["total"]:
        tips.append(
            f"Checklist: {rp['done']}/{rp['total']} items done ({rp['pct']}%). "
            "Open /learn and mark each resource — your dashboard score follows completion."
        )
    marks = student.get("marks", {})
    weakest = sorted(
        ((s, mark_value(marks, s)) for s in SUBJECTS),
        key=lambda item: item[1],
    )[:3]

    if student.get("mock_interviews", 0) < 3:
        tips.append("Schedule at least three mock interviews this month and record one for self-review.")
    if student.get("problems_solved", 0) < 120 and track in {"Product-Based", "Competitive Coding"}:
        tips.append("Increase deliberate practice: aim for 120+ curated problems with spaced repetition on weak patterns.")

    for key, score in weakest:
        label = SUBJECT_LABELS.get(key, key)
        if score < 65:
            tips.append(f"Prioritize {label} — current self-rating is {score}. Use one focused block daily for the next 14 days.")

    if track == "Service-Based":
        tips.append("Service tracks reward aptitude + communication: add weekly timed aptitude sets and STAR stories for HR rounds.")
    elif track == "Non-Technical Roles":
        tips.append("Non-technical pipelines value storytelling: build a portfolio of case answers, volunteer impact, and measurable outcomes.")
    elif track == "Competitive Coding":
        tips.append("Contest readiness needs speed and pattern recall — mix virtual contests with editorial deep-dives on misses.")

    tips.append(
        f"Track alignment: you are on **{track}** with readiness **{student.get('readiness_score', 0)}** — "
        "tune weekly goals to the skills that move that score fastest."
    )
    seen: set[str] = set()
    unique: list[str] = []
    for tip in tips:
        if tip not in seen:
            seen.add(tip)
            unique.append(tip)
    return unique[:12]


def _normalize_llm_secret(raw: str | None) -> str:
    """Strip whitespace, UTF-8 BOM, optional quotes, and a leading 'Bearer ' prefix."""
    s = (raw or "").strip().lstrip("\ufeff")
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    if s.lower().startswith("bearer "):
        s = s[7:].strip()
    return s


_DOTENV_FILE_CACHE_MTIME: float | None = None
_DOTENV_FILE_CACHE_VARS: dict[str, str] = {}


def _parse_dotenv_file(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE parser (no python-dotenv required). UTF-8 / BOM / CRLF safe."""
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="utf-8-sig")
    out: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip("\r\n")
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1].strip()
        if k:
            out[k] = v
    return out


def _dotenv_file_vars() -> dict[str, str]:
    """Cached by .env mtime so edits apply without restarting (next request sees new file)."""
    global _DOTENV_FILE_CACHE_MTIME, _DOTENV_FILE_CACHE_VARS
    path = BASE_DIR / ".env"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _DOTENV_FILE_CACHE_MTIME != mtime:
        _DOTENV_FILE_CACHE_MTIME = mtime
        _DOTENV_FILE_CACHE_VARS = _parse_dotenv_file(path)
    return _DOTENV_FILE_CACHE_VARS


def llm_api_config() -> tuple[str, str, str] | None:
    """Bearer token, chat-completions URL, and model id (Groq if GROQ_API_KEY, else OpenAI).

    Project ``.env`` values win over process environment so the key next to ``app.py`` is always used when set.
    """
    local = _dotenv_file_vars()
    key = _normalize_llm_secret(local.get("GROQ_API_KEY")) or _normalize_llm_secret(
        os.environ.get("GROQ_API_KEY")
    )
    if key:
        model = (
            (local.get("GROQ_MODEL") or os.environ.get("GROQ_MODEL") or "llama-3.3-70b-versatile")
            .strip()
            .strip("\"'")
        )
        return (
            key,
            "https://api.groq.com/openai/v1/chat/completions",
            model,
        )
    key = _normalize_llm_secret(local.get("OPENAI_API_KEY")) or _normalize_llm_secret(
        os.environ.get("OPENAI_API_KEY")
    )
    if key:
        model = (
            (local.get("OPENAI_MODEL") or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini")
            .strip()
            .strip("\"'")
        )
        return (key, "https://api.openai.com/v1/chat/completions", model)
    return None


def _format_llm_http_error(detail: str, code: int) -> str:
    detail = (detail or "").strip()
    try:
        data = json.loads(detail)
        err = data.get("error")
        if isinstance(err, dict):
            inner = err.get("message") or err.get("type") or str(err)
            return f"HTTP {code}: {inner}"[:900]
    except (json.JSONDecodeError, TypeError):
        pass
    return f"HTTP {code}: {detail[:600]}" if detail else f"HTTP {code}"


def _groq_model_try_list(primary: str) -> list[str]:
    fallbacks = [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "openai/gpt-oss-20b",
    ]
    out: list[str] = []
    for m in [primary.strip()] + fallbacks:
        if m and m not in out:
            out.append(m)
    return out


def _llm_chat_once(
    api_key: str,
    completions_url: str,
    model: str,
    system: str,
    user_prompt: str,
    *,
    max_tokens: int,
    temperature: float,
) -> tuple[str | None, int | None, str]:
    """On success returns (text, None, ''). On failure (None, http_code_or_None, message)."""
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "stream": False,
            "max_completion_tokens": max_tokens,
        }
    ).encode()
    req = Request(
        completions_url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "OpenPrep/1.0 (Flask; +https://github.com/)",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=120) as resp:
            body = json.loads(resp.read().decode())
        choices = body.get("choices") or []
        if not choices:
            return None, None, "The API returned no completion choices."
        choice = choices[0]
        msg = choice.get("message") or {}
        content = (msg.get("content") or "").strip()
        if not content and msg.get("refusal"):
            return None, None, f"The model refused the request: {msg.get('refusal')}"
        if not content:
            app.logger.warning("LLM empty content model=%s finish=%s keys=%s", model, choice.get("finish_reason"), list(msg.keys()))
            return None, None, "The model returned an empty reply. Try another GROQ_MODEL or shorten the draft."
        return content, None, ""
    except HTTPError as exc:
        try:
            detail = exc.read().decode(errors="replace")
        except OSError:
            detail = str(exc)
        app.logger.warning("LLM HTTP %s model=%s: %s", exc.code, model, detail[:800])
        if exc.code == 401 and (os.environ.get("GROQ_DEBUG") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        ):
            app.logger.warning(
                "LLM 401 debug: key length=%s starts_with_gsk_=%s (set GROQ_DEBUG=0 to hide)",
                len(api_key),
                api_key.startswith("gsk_"),
            )
        return None, exc.code, _format_llm_http_error(detail, exc.code)
    except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        app.logger.warning("LLM request failed model=%s: %s", model, exc)
        return None, None, str(exc)[:500]
    except (KeyError, IndexError, TypeError) as exc:
        app.logger.warning("LLM bad response shape model=%s: %s", model, exc)
        return None, None, "Unexpected response from the model API."


def fetch_llm_text(
    system: str,
    user_prompt: str,
    *,
    max_tokens: int = 1200,
    temperature: float = 0.65,
    long_form: bool = False,
) -> tuple[str | None, str | None]:
    """Call configured provider. Returns (text, error_message). error is None on success."""
    cfg = llm_api_config()
    if not cfg:
        return None, "No API key configured. Add GROQ_API_KEY to your environment (create a key at https://console.groq.com/keys )."
    api_key, completions_url, primary_model = cfg
    cap = min(max_tokens, 8000) if long_form else min(max_tokens, 4000)
    is_groq = "groq.com" in completions_url
    models = _groq_model_try_list(primary_model) if is_groq else [primary_model]
    last_err = "Could not get a response from the model."
    for mid in models:
        text, http_code, err = _llm_chat_once(
            api_key,
            completions_url,
            mid,
            system,
            user_prompt,
            max_tokens=cap,
            temperature=temperature,
        )
        if text:
            return text, None
        if http_code == 403:
            return None, err
        if http_code == 401:
            return None, err
        if http_code == 429:
            return None, err or "Rate limited. Wait a moment and try again."
        last_err = err or last_err
    return None, last_err


def fetch_openai_text(system: str, user_prompt: str) -> str | None:
    text, err = fetch_llm_text(system, user_prompt, max_tokens=900)
    if err:
        app.logger.warning("LLM (fetch_openai_text): %s", err)
    return text


POLISH_STYLE_SYSTEM: dict[str, str] = {
    "concise": "Aim for a tight one-page resume: short bullets, strong verbs, minimal repetition.",
    "standard": "Balanced sections and bullet length; clear, professional wording.",
    "detailed": "Slightly fuller bullets where they add impact; still organized and scannable.",
}

COACH_FOCUS_IDS = ("job", "internship", "freelance", "general")


def normalize_coach_focus(value: str | None) -> str:
    """Map URL / stored focus to a current coach mode; migrate legacy values."""
    v = (value or "").strip().lower()
    if v in COACH_FOCUS_IDS:
        return v
    legacy = {
        "balanced": "general",
        "technical": "job",
        "interviews": "job",
        "competitive": "general",
    }
    return legacy.get(v, "general")


COACH_FOCUS_LABELS: dict[str, str] = {
    "job": "Full-time & job search",
    "internship": "Internships & early career",
    "freelance": "Freelance & independent work",
    "general": "All paths — balanced",
}
COACH_FOCUS_SYSTEM: dict[str, str] = {
    "job": (
        "You are a career coach for full-time employment (tech and non-tech). "
        "Emphasize role research, impact metrics on the resume, networking, and interview loops for permanent roles. "
        "Output 5–7 bullets; start each with a **bold** label. Include one weekly cadence block."
    ),
    "internship": (
        "You are a coach for internship and early-career pipelines (students and career switchers). "
        "Emphasize learning goals, project proof, outreach to recruiters, and structured skill practice without burning out. "
        "Output 5–7 bullets; start each with a **bold** label."
    ),
    "freelance": (
        "You are a coach for freelancing, contracting, and independent consulting. "
        "Emphasize positioning, portfolio, proposals, rate/sourcing basics, and client communication — without inventing past clients. "
        "Output 5–7 bullets; start each with a **bold** label."
    ),
    "general": (
        "You are a pragmatic coach applicable to any path: job, internship, freelance, or undecided. "
        "Balance skills, credibility, and interviews; keep advice inclusive for IT and non-IT. "
        "Output 5–7 bullets; start each with a **bold** label."
    ),
}


def coach_focus_display(student: dict) -> str:
    return COACH_FOCUS_LABELS.get(normalize_coach_focus(student.get("ai_coach_focus")), COACH_FOCUS_LABELS["general"])


def build_coach_user_prompt(student: dict, focus: str) -> str:
    label = COACH_FOCUS_LABELS.get(focus, COACH_FOCUS_LABELS["general"])
    return (
        f"Candidate: {student.get('name')}\n"
        f"Track: {student.get('company_track')}\n"
        f"Target role: {student.get('target_role')}\n"
        f"Readiness score: {student.get('readiness_score')}\n"
        f"Problems solved: {student.get('problems_solved')}, Mock interviews: {student.get('mock_interviews')}\n"
        f"Skill scores (0–100): {json.dumps(student.get('marks', {}))}\n"
        f"Coaching focus: {label}\n"
        "Give a concise, actionable plan with a realistic weekly cadence."
    )


def build_resume_text(student: dict) -> str:
    lines = [
        student.get("name", "Candidate").upper(),
        "—",
        f"Target: {student.get('target_role') or 'Open to opportunities'}  |  Track: {student.get('company_track')}",
    ]
    contact_bits = [
        student.get("email"),
        student.get("phone"),
        student.get("linkedin"),
        student.get("course"),
    ]
    contact = " | ".join(bit for bit in contact_bits if bit)
    if contact:
        lines.append(contact)
    lines.append("")
    lines.append("PROFESSIONAL SUMMARY")
    summary_parts = [
        student.get("notes"),
        f"Preparation focus: {student.get('company_track')} roles with readiness score {student.get('readiness_score', 0)} "
        f"and {student.get('problems_solved', 0)} practice problems completed.",
    ]
    lines.append(" ".join(part for part in summary_parts if part))
    lines.append("")
    if student.get("skills"):
        lines.append("CORE SKILLS")
        lines.append(student["skills"])
        lines.append("")
    if student.get("experience_summary"):
        lines.append("EXPERIENCE")
        lines.append(student["experience_summary"])
        lines.append("")
    if student.get("education_summary"):
        lines.append("EDUCATION")
        lines.append(student["education_summary"])
        lines.append("")
    if student.get("achievements"):
        lines.append("HIGHLIGHTS")
        lines.append(student["achievements"])
        lines.append("")
    lines.append("PREPARATION SIGNALS")
    lines.append(
        f"Checklist completion: {student.get('resource_done', 0)}/{student.get('resource_total', 0)} "
        f"({student.get('resource_progress_pct', 0)}%)"
    )
    lines.append(
        f"- Consistency index: {student.get('attendance', 0)}%"
        f"\n- Mock interviews completed: {student.get('mock_interviews', 0)}"
        f"\n- Skill mix (self-rated / 100): "
        + ", ".join(
            f"{SUBJECT_LABELS[s]} {student.get('marks', {}).get(s, 0)}"
            for s in SUBJECTS
        )
    )
    return "\n".join(line for line in lines if line is not None)


@app.context_processor
def inject_globals():
    return {
        "display_profile_ref": display_profile_ref,
        "coach_focus_display": coach_focus_display,
        "active_profile_id": session.get(SESSION_PROFILE),
    }


@app.route("/")
def home():
    aid = (session.get(SESSION_PROFILE) or "").strip()
    if aid:
        students = load_students()
        st = find_student(students, aid)
        if st:
            return redirect(url_for("student_detail", student_id=canonical_student_id(st)))
    return render_template("home.html", learning=load_learning_content())


@app.route("/profiles")
def profiles():
    query = request.args.get("q", "").strip().lower()
    sort_by = request.args.get("sort", "name")
    grade_filter = request.args.get("grade", "").strip()
    status_filter = request.args.get("status", "").strip()
    course_filter = request.args.get("course", "").strip()
    students = [enrich_student(student) for student in load_students()]
    all_students = students.copy()

    if query:
        students = [
            student
            for student in students
            if query in student["name"].lower()
            or query in (student.get("roll_no") or "").lower()
            or query in (student.get("course") or "").lower()
            or query in (student.get("email") or "").lower()
            or query in (student.get("target_role") or "").lower()
            or query in (student.get("interests") or "").lower()
            or query in student["id"].lower()
        ]

    if grade_filter:
        students = [student for student in students if student["grade"] == grade_filter]

    if status_filter:
        students = [student for student in students if student["company_track"] == status_filter]

    if course_filter:
        students = [student for student in students if student["course"] == course_filter]

    sort_options = {
        "name": lambda student: student["name"].lower(),
        "roll": lambda student: display_profile_ref(student).lower(),
        "course": lambda student: (student["course"] or "").lower(),
        "average": lambda student: student["readiness_score"],
        "grade": lambda student: student["grade"],
        "attendance": lambda student: student["attendance"],
    }
    reverse = sort_by in {"average", "attendance"}
    students.sort(key=sort_options.get(sort_by, sort_options["name"]), reverse=reverse)

    summary = dashboard_summary(all_students)
    track_total = sum(summary["track_counts"].values())

    return render_template(
        "profiles.html",
        students=students,
        total_students=len(all_students),
        summary=summary,
        track_total=track_total,
        learning=load_learning_content(),
        subject_labels=SUBJECT_LABELS,
        query=query,
        sort_by=sort_by,
        grade_filter=grade_filter,
        status_filter=status_filter,
        course_filter=course_filter,
    )


@app.route("/join", methods=["GET", "POST"], endpoint="join")
def quick_join():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        interests = request.form.get("interests", "").strip()
        track = request.form.get("company_track", "Product-Based").strip()
        if not name:
            flash("Add a display name to create your workspace.", "error")
            return render_template("join.html")

        students = load_students()
        new_id = allocate_openprep_user_id(students)
        new_student = new_student_migrated(new_id)
        new_student["name"] = name
        new_student["email"] = email
        new_student["phone"] = phone
        new_student["company_track"] = track if track else "Product-Based"
        new_student["interests"] = interests
        students.append(new_student)
        save_students(students)
        session[SESSION_PROFILE] = new_student["id"]
        flash("Welcome — your open workspace is live. Add skills and targets anytime.", "success")
        return redirect(url_for("student_detail", student_id=new_student["id"]))

    return render_template("join.html")


@app.route("/session/profile/<student_id>", methods=["POST"])
def set_active_profile(student_id: str):
    students = load_students()
    match = find_student(students, student_id)
    if match is None:
        flash("Profile not found.", "error")
        return redirect(url_for("home"))
    cid = canonical_student_id(match)
    session[SESSION_PROFILE] = cid
    flash("Active workspace updated.", "success")
    return redirect(url_for("student_detail", student_id=cid))


@app.route("/session/clear", methods=["POST"])
def clear_active_profile():
    session.pop(SESSION_PROFILE, None)
    flash("Cleared active workspace bookmark.", "success")
    return redirect(url_for("home"))


@app.route("/students/<student_id>")
def student_detail(student_id: str):
    students = load_students()
    student = find_student(students, student_id)
    if student is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    redir = redirect_student_to_canonical(student_id, student, "student_detail")
    if redir:
        return redir

    return render_template(
        "detail.html",
        student=enrich_student(student),
    )


@app.route("/students/<student_id>/ai-coach")
def ai_coach(student_id: str):
    students = load_students()
    raw = find_student(students, student_id)
    if raw is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    redir = redirect_student_to_canonical(student_id, raw, "ai_coach")
    if redir:
        return redir
    student = enrich_student(raw)
    rule_tips = build_rule_based_suggestions(student)
    llm_configured = llm_api_config() is not None

    focus = normalize_coach_focus(request.args.get("focus") or raw.get("ai_coach_focus"))
    refresh = (request.args.get("refresh") or "").lower() in ("1", "true", "yes")

    saved = (raw.get("ai_coach_snapshot") or "").strip()
    saved_focus = normalize_coach_focus(raw.get("ai_coach_focus"))
    had_saved = bool(saved)

    ai_paragraph = None
    ai_llm_error = None

    should_fetch = llm_configured and (refresh or not saved)

    if llm_configured and should_fetch:
        system = COACH_FOCUS_SYSTEM.get(focus, COACH_FOCUS_SYSTEM["general"])
        prompt = build_coach_user_prompt(student, focus)
        new_text, err = fetch_llm_text(
            system,
            prompt,
            max_tokens=1100,
            temperature=0.65,
        )
        if new_text:
            raw["ai_coach_snapshot"] = new_text
            raw["ai_coach_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            raw["ai_coach_focus"] = focus
            save_students(students)
            ai_paragraph = new_text
            if refresh:
                flash("AI coach plan updated.", "success")
            elif not had_saved:
                flash("AI coach plan saved to your profile.", "success")
        else:
            ai_llm_error = err
            ai_paragraph = saved if saved else None
    elif saved:
        ai_paragraph = saved
        focus = saved_focus

    at_display = (raw.get("ai_coach_at") or "").strip()
    coach_from_disk = bool(saved and not should_fetch)

    return render_template(
        "ai_coach.html",
        student=student,
        rule_tips=rule_tips,
        ai_paragraph=ai_paragraph,
        ai_llm_error=ai_llm_error,
        llm_configured=llm_configured,
        coach_focus=focus,
        ai_coach_saved_at=at_display,
        coach_from_disk=coach_from_disk,
    )


@app.post("/students/<student_id>/ai-coach/clear")
def clear_ai_coach(student_id: str):
    students = load_students()
    raw = find_student(students, student_id)
    if raw is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    raw["ai_coach_snapshot"] = ""
    raw["ai_coach_at"] = ""
    raw["ai_coach_focus"] = ""
    save_students(students)
    flash("Cleared saved AI coach plan from this profile.", "success")
    return redirect(url_for("ai_coach", student_id=canonical_student_id(raw)))


@app.route("/students/<student_id>/polish.txt")
def download_polished_resume(student_id: str):
    students = load_students()
    raw = find_student(students, student_id)
    if raw is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    redir = redirect_student_to_canonical(student_id, raw, "download_polished_resume")
    if redir:
        return redir
    cid = canonical_student_id(raw)
    body = (raw.get("polished_resume") or "").strip()
    if not body:
        flash("No saved resume polish yet — generate and save it from Resume studio.", "error")
        return redirect(url_for("resume_builder", student_id=cid))
    fname = slugify_label(raw.get("name") or "resume") or "resume"
    return Response(
        body,
        mimetype="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="openprep-{fname}-resume.txt"',
        },
    )


@app.route("/students/<student_id>/resume", methods=["GET", "POST"])
def resume_builder(student_id: str):
    students = load_students()
    raw = find_student(students, student_id)
    if raw is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    cid = canonical_student_id(raw)
    if request.method == "GET":
        redir = redirect_student_to_canonical(student_id, raw, "resume_builder")
        if redir:
            return redir
    student = enrich_student(raw)
    ai_resume = None
    ai_polish_error = None
    llm_configured = llm_api_config() is not None
    ai_polish_attempt = False
    polish_style = "standard"

    if request.method == "POST":
        action = request.form.get("action", "render")
        if action == "save_polish":
            body = request.form.get("polish_body", "").strip()
            if body:
                raw["polished_resume"] = body
                raw["polished_resume_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                save_students(students)
                flash("Saved AI polish to this profile.", "success")
            else:
                flash("Nothing to save — paste or generate polish first.", "error")
            return redirect(url_for("resume_builder", student_id=cid))
        if action == "clear_saved_polish":
            raw["polished_resume"] = ""
            raw["polished_resume_at"] = ""
            save_students(students)
            flash("Removed saved polish from this profile.", "success")
            return redirect(url_for("resume_builder", student_id=cid))
        if action == "ai_polish" and llm_configured:
            ai_polish_attempt = True
            style = request.form.get("polish_style", "standard").strip()
            if style not in POLISH_STYLE_SYSTEM:
                style = "standard"
            polish_style = style
            base_resume = build_resume_text(student)
            system = (
                "You rewrite resumes for hiring managers. Output plain text only with clear ALL-CAPS section headers "
                "(no markdown fences, no ```). Do not invent employers, degrees, dates, or metrics — only refine wording "
                "and structure from the draft.\n"
                + POLISH_STYLE_SYSTEM[style]
            )
            ai_resume, ai_polish_error = fetch_llm_text(
                system,
                f"Improve this resume draft. Preserve every factual claim.\n\n{base_resume}",
                max_tokens=3600,
                temperature=0.55,
                long_form=True,
            )

    draft = build_resume_text(student)
    saved_polish = (raw.get("polished_resume") or "").strip()
    saved_polish_at = (raw.get("polished_resume_at") or "").strip()
    return render_template(
        "resume_builder.html",
        student=student,
        draft_resume=draft,
        ai_resume=ai_resume,
        ai_polish_error=ai_polish_error,
        llm_configured=llm_configured,
        ai_polish_attempt=ai_polish_attempt,
        polish_style=polish_style,
        saved_polish=saved_polish,
        saved_polish_at=saved_polish_at,
    )


@app.route("/students/<student_id>/progress", methods=["POST"])
def add_progress(student_id: str):
    students = load_students()
    student = find_student(students, student_id)
    if student is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    cid = canonical_student_id(student)
    note = request.form.get("note", "").strip()
    if not note:
        flash("Add a short note before saving progress.", "error")
        return redirect(url_for("student_detail", student_id=cid) + "#progress-log")
    entry = {
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "note": note,
    }
    log = student.get("progress_log") or []
    log.insert(0, entry)
    student["progress_log"] = log[:PROGRESS_LOG_LIMIT]
    save_students(students)
    flash("Progress entry saved.", "success")
    return redirect(url_for("student_detail", student_id=cid) + "#progress-log")


@app.route("/students/<student_id>/upload", methods=["POST"])
def upload_attachment(student_id: str):
    ensure_upload_dir()
    students = load_students()
    student = find_student(students, student_id)
    if student is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    cid = canonical_student_id(student)
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Choose a file to upload.", "error")
        return redirect(url_for("student_detail", student_id=cid) + "#attachments")
    if not allowed_file(file.filename):
        flash("Unsupported file type. Use PDF, DOC/DOCX, PNG, JPG, or TXT.", "error")
        return redirect(url_for("student_detail", student_id=cid) + "#attachments")
    original = secure_filename(file.filename)
    stored = f"{uuid.uuid4().hex}_{original}"
    path = UPLOAD_DIR / stored
    file.save(path)
    attachments = student.get("attachments") or []
    attachments.append(
        {
            "label": original,
            "stored_name": stored,
            "uploaded_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
    )
    student["attachments"] = attachments[-12:]
    save_students(students)
    flash(f"Uploaded “{original}” — it is listed below.", "success")
    return redirect(url_for("student_detail", student_id=cid) + "#attachments")


@app.route("/students/<student_id>/attachments/<int:index>/delete", methods=["POST"])
def delete_attachment(student_id: str, index: int):
    ensure_upload_dir()
    students = load_students()
    student = find_student(students, student_id)
    if student is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    cid = canonical_student_id(student)
    attachments = student.get("attachments") or []
    if index < 0 or index >= len(attachments):
        flash("Attachment not found.", "error")
        return redirect(url_for("student_detail", student_id=cid) + "#attachments")
    removed = attachments.pop(index)
    stored = removed.get("stored_name")
    safe = _flat_upload_stored_name(stored or "")
    if safe:
        path = UPLOAD_DIR / safe
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    student["attachments"] = attachments
    save_students(students)
    flash("Attachment removed.", "success")
    return redirect(url_for("student_detail", student_id=cid) + "#attachments")


@app.route("/files/<path:stored_name>")
def serve_attachment(stored_name: str):
    ensure_upload_dir()
    safe = _flat_upload_stored_name(stored_name)
    if safe is None:
        abort(404)
    students = load_students()
    allowed = any(
        any(att.get("stored_name") == safe for att in s.get("attachments", []))
        for s in students
    )
    if not allowed:
        flash("File is not available.", "error")
        return redirect(url_for("home"))
    return send_from_directory(UPLOAD_DIR, safe, as_attachment=False)


@app.route("/reports")
def reports():
    students = [enrich_student(student) for student in load_students()]
    return render_template(
        "reports.html",
        students=students,
        reports=build_reports(students),
        summary=dashboard_summary(students),
        learning=load_learning_content(),
        subjects=SUBJECTS,
        subject_labels=SUBJECT_LABELS,
    )


@app.route("/learning")
def learning_hub():
    return render_template("learning.html", learning=load_learning_content())


@app.route("/learn")
def learn_index():
    return render_template(
        "learn_index.html",
        modules=weekly_modules_for_learn(),
        learning=load_learning_content(),
    )


@app.route("/learn/m/<module_slug>")
def learn_module(module_slug: str):
    modules = weekly_modules_for_learn()
    mod = next((m for m in modules if m["slug"] == module_slug), None)
    if mod is None:
        flash("Module not found.", "error")
        return redirect(url_for("learn_index"))
    return render_template(
        "learn_module.html",
        mod=mod,
        learning=load_learning_content(),
    )


@app.route("/learn/r/<slug>")
def learn_resource(slug: str):
    catalog = get_resource_catalog()
    item = next((r for r in catalog if r["slug"] == slug), None)
    if item is None:
        flash("Resource not found.", "error")
        return redirect(url_for("learn_index"))
    modules = weekly_modules_for_learn()
    mod = next((m for m in modules if m["slug"] == item.get("module_slug")), None)
    profiles = load_students()
    checklist_done_by_id: dict[str, bool] = {}
    for p in profiles:
        pid = str(p.get("id") or "").strip()
        if not pid:
            continue
        done_raw = p.get("completed_resources") or []
        done_set = {x for x in done_raw if isinstance(x, str)}
        checklist_done_by_id[pid] = slug in done_set
    aid = (session.get(SESSION_PROFILE) or "").strip()
    pinned_profile = next((p for p in profiles if str(p.get("id", "")).strip() == aid), None)
    return render_template(
        "learn_resource.html",
        item=item,
        module=mod,
        profiles=profiles,
        checklist_done_by_id=checklist_done_by_id,
        pinned_profile=pinned_profile,
    )


@app.post("/resources/checklist/<slug>/toggle")
def toggle_checklist_item(slug: str):
    if slug not in resource_slug_set():
        flash("Unknown checklist item.", "error")
        return redirect(url_for("learn_index"))
    student_id = request.form.get("student_id", "").strip()
    if not student_id:
        flash("Choose a profile before saving.", "error")
        return redirect(url_for("learn_resource", slug=slug))
    students = load_students()
    st = find_student(students, student_id)
    if st is None:
        flash("Profile not found.", "error")
        return redirect(url_for("learn_index"))
    done = list(st.get("completed_resources") or [])
    if slug in done:
        done = [x for x in done if x != slug]
        flash("Unchecked. Dashboard score will reflect this on the next view.", "success")
    else:
        done.append(slug)
        flash("Marked complete — checklist progress and dashboard updated.", "success")
    st["completed_resources"] = done
    save_students(students)
    return redirect(_redirect_after_checklist_toggle(slug))


@app.route("/students/<student_id>/resources/<slug>/toggle", methods=["POST"])
def toggle_resource_legacy(student_id: str, slug: str):
    """Backward-compatible: same as form POST with student_id in URL."""
    if slug not in resource_slug_set():
        flash("Unknown checklist item.", "error")
        return redirect(url_for("learn_index"))
    students = load_students()
    st = find_student(students, student_id)
    if st is None:
        flash("Profile not found.", "error")
        return redirect(url_for("learn_index"))
    done = list(st.get("completed_resources") or [])
    if slug in done:
        done = [x for x in done if x != slug]
        flash("Unchecked. Dashboard score will reflect this on the next view.", "success")
    else:
        done.append(slug)
        flash("Marked complete — checklist progress and dashboard updated.", "success")
    st["completed_resources"] = done
    save_students(students)
    return redirect(_redirect_after_checklist_toggle(slug))


@app.route("/export.csv")
def export_csv():
    students = [enrich_student(student) for student in load_students()]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Profile Ref",
            "Name",
            "Email",
            "Phone",
            "Course",
            "Year",
            "Status",
            "Attendance",
            "Company Track",
            "Target Role",
            "Problems Solved",
            "Mock Interviews",
            "DSA",
            "Aptitude",
            "CS Fundamentals",
            "Web Development",
            "Projects",
            "Communication",
            "Readiness Score",
            "Checklist %",
            "Checklist done",
            "Total",
            "Average",
            "Grade",
        ]
    )
    for student in students:
        writer.writerow(
            [
                display_profile_ref(student),
                student["name"],
                student["email"],
                student["phone"],
                student["course"],
                student["year"],
                student["status"],
                student["attendance"],
                student["company_track"],
                student["target_role"],
                student["problems_solved"],
                student["mock_interviews"],
                student["marks"].get("dsa", 0),
                student["marks"].get("aptitude", 0),
                student["marks"].get("cs_fundamentals", 0),
                student["marks"].get("web_development", 0),
                student["marks"].get("projects", 0),
                student["marks"].get("communication", 0),
                student["readiness_score"],
                student.get("resource_progress_pct", 0),
                f"{student.get('resource_done', 0)}/{student.get('resource_total', 0)}",
                student["total"],
                student["average"],
                student["grade"],
            ]
        )

    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=openprep_readiness.csv"},
    )


@app.route("/demo-data", methods=["POST"])
def demo_data():
    if load_students():
        flash("Demo records can be loaded only when the data file is empty.", "error")
    else:
        students = []
        for row in DEMO_STUDENTS:
            students.append({**migrate_student_record(dict(row)), "id": allocate_openprep_user_id(students)})
        save_students(students)
        flash("Demo records loaded successfully.", "success")
    return redirect(url_for("home"))


@app.route("/students/new", methods=["GET", "POST"])
def add_student():
    if request.method == "POST":
        students = load_students()
        new_id = allocate_openprep_user_id(students)
        base = new_student_migrated(new_id)
        student = apply_profile_from_form(request.form, student_id=new_id, existing=base)
        if not student["name"]:
            flash("Name is required.", "error")
            return render_template(
                "form.html",
                student=enrich_student(student),
                title="New profile",
                quick_join_alt=True,
                submit_label="Launch my dashboard",
            )

        roll = student["roll_no"]
        if roll and any((existing.get("roll_no") or "").lower() == roll.lower() for existing in students):
            flash("Another profile already uses this ID or roll number.", "error")
            return render_template(
                "form.html",
                student=enrich_student(student),
                title="New profile",
                quick_join_alt=True,
                submit_label="Launch my dashboard",
            )

        students.append(student)
        save_students(students)
        session[SESSION_PROFILE] = student["id"]
        flash("Welcome — your open workspace is live. Add skills and targets anytime.", "success")
        return redirect(url_for("student_detail", student_id=student["id"]))

    blank = migrate_student_record(dict(new_profile_defaults_dict("")))
    return render_template(
        "form.html",
        student=enrich_student(blank),
        title="New profile",
        quick_join_alt=True,
        submit_label="Launch my dashboard",
    )


@app.route("/students/<student_id>/edit", methods=["GET", "POST"])
def edit_student(student_id: str):
    students = load_students()
    student = find_student(students, student_id)
    if student is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    cid = canonical_student_id(student)
    if request.method == "GET":
        redir = redirect_student_to_canonical(student_id, student, "edit_student")
        if redir:
            return redir

    if request.method == "POST":
        updated = apply_profile_from_form(request.form, student_id=cid, existing=student)
        if not updated["name"]:
            flash("Name is required.", "error")
            return render_template("form.html", student=enrich_student(updated), title="Edit profile")

        roll = updated["roll_no"]
        duplicate_roll = roll and any(
            existing["id"] != cid and (existing.get("roll_no") or "").lower() == roll.lower()
            for existing in students
        )
        if duplicate_roll:
            flash("Another profile already uses this ID or roll number.", "error")
            return render_template("form.html", student=enrich_student(updated), title="Edit profile")

        merged = merge_preserved_fields(student, updated)
        student.clear()
        student.update(merged)
        save_students(students)
        flash("Profile updated successfully.", "success")
        return redirect(url_for("home"))

    return render_template("form.html", student=enrich_student(student), title="Edit profile")


@app.route("/students/<student_id>/delete", methods=["POST"])
def delete_student(student_id: str):
    students = load_students()
    target = find_student(students, student_id)
    if target is None:
        flash("Profile was not found.", "error")
        return redirect(url_for("home"))
    canon = canonical_student_id(target)
    next_students = [student for student in students if student["id"] != canon]
    if len(next_students) == len(students):
        flash("Profile was not found.", "error")
    else:
        for att in target.get("attachments", []):
            safe = _flat_upload_stored_name(att.get("stored_name", "") or "")
            if not safe:
                continue
            path = UPLOAD_DIR / safe
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        save_students(next_students)
        sess_id = session.get(SESSION_PROFILE)
        if sess_id and find_student(next_students, str(sess_id)) is None:
            session.pop(SESSION_PROFILE, None)
        flash("Profile deleted successfully.", "success")
    return redirect(url_for("home"))


@app.get("/health")
def health():
    return Response(
        json.dumps({"status": "ok", "service": "openprep"}),
        mimetype="application/json",
    )


if __name__ == "__main__":
    app.run(debug=True, use_reloader=False)
