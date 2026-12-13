import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import get_settings


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    path = Path(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


def initialize() -> None:
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS screenings (
            screening_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL,
            candidate_name TEXT NOT NULL, candidate_phone TEXT NOT NULL,
            job_id TEXT NOT NULL, job_json TEXT NOT NULL, questions_json TEXT NOT NULL,
            candidate_context_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL, call_sid TEXT UNIQUE, call_status TEXT,
            duration_seconds INTEGER, transcript TEXT NOT NULL DEFAULT '',
            report_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_screenings_candidate ON screenings(candidate_id)")
        columns = {row[1] for row in db.execute("PRAGMA table_info(screenings)")}
        if "candidate_context_json" not in columns:
            db.execute("ALTER TABLE screenings ADD COLUMN candidate_context_json TEXT NOT NULL DEFAULT '{}'")


def create_screening(data: dict[str, Any]) -> dict[str, Any]:
    now = _now()
    with connect() as db:
        db.execute("""INSERT INTO screenings
            (screening_id,candidate_id,candidate_name,candidate_phone,job_id,job_json,
             questions_json,candidate_context_json,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (data["screening_id"], data["candidate_id"], data["candidate_name"],
             data["candidate_phone"], data["job_id"], json.dumps(data["job"]),
             json.dumps(data["questions"]), json.dumps(data.get("candidate_context", {})),
             "created", now, now))
    return get_screening(data["screening_id"])


def get_screening(screening_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM screenings WHERE screening_id=?", (screening_id,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["job"] = json.loads(result.pop("job_json"))
    context = json.loads(result.pop("candidate_context_json", "{}"))
    result["has_resume_context"] = bool(context.get("resume_text") or context.get("resume_url"))
    result.pop("questions_json")
    result["transcript"] = result["transcript"] or ""
    result["created_at"] = datetime.fromisoformat(result["created_at"])
    result["updated_at"] = datetime.fromisoformat(result["updated_at"])
    return result


def get_questions(screening_id: str) -> list[str]:
    with connect() as db:
        row = db.execute("SELECT questions_json FROM screenings WHERE screening_id=?", (screening_id,)).fetchone()
    return json.loads(row[0]) if row else []


def update_call(screening_id: str, *, call_sid: str | None = None,
                call_status: str | None = None, status: str | None = None,
                duration_seconds: int | None = None) -> None:
    fields, values = [], []
    for key, value in (("call_sid", call_sid), ("call_status", call_status),
                       ("status", status), ("duration_seconds", duration_seconds)):
        if value is not None:
            fields.append(f"{key}=?")
            values.append(value)
    fields.append("updated_at=?")
    values.extend([_now(), screening_id])
    with connect() as db:
        db.execute(f"UPDATE screenings SET {', '.join(fields)} WHERE screening_id=?", values)


def append_transcript(screening_id: str, speaker: str, text: str) -> None:
    if not text.strip():
        return
    with connect() as db:
        row = db.execute("SELECT transcript FROM screenings WHERE screening_id=?", (screening_id,)).fetchone()
        if row is None:
            return
        transcript = row[0] + f"\n{speaker}: {text.strip()}"
        db.execute("UPDATE screenings SET transcript=?, updated_at=? WHERE screening_id=?",
                   (transcript.strip(), _now(), screening_id))


def replace_transcript(screening_id: str, transcript: str) -> None:
    with connect() as db:
        db.execute("UPDATE screenings SET transcript=?, updated_at=? WHERE screening_id=?",
                   (transcript, _now(), screening_id))


def save_report(screening_id: str, report: dict[str, Any], status: str) -> None:
    with connect() as db:
        db.execute("UPDATE screenings SET report_json=?, status=?, updated_at=? WHERE screening_id=?",
                   (json.dumps(report), status, _now(), screening_id))


def get_report(screening_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT report_json FROM screenings WHERE screening_id=?", (screening_id,)).fetchone()
    return json.loads(row[0]) if row and row[0] else None
