import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from groq import Groq
from pydantic import BaseModel

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DB_FILE = BASE_DIR / "Complain.db"
MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

ALLOWED_CATEGORIES = {"billing", "technical", "service", "product", "safety", "other"}
ALLOWED_SEVERITIES = {"low", "medium", "high", "critical"}
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

app = FastAPI(title="Smart Complaint System")


def get_groq_client() -> Optional[Groq]:
    """Return a Groq client when GROQ_API_KEY is configured."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return None
    return Groq(api_key=api_key)


def get_db() -> sqlite3.Connection:
    """Open a SQLite connection with row-mapping enabled."""
    db = sqlite3.connect(DB_FILE)
    db.row_factory = sqlite3.Row
    return db


def init_db() -> None:
    """Create the tickets table if it does not already exist."""
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            complaint TEXT,
            category TEXT,
            severity TEXT,
            summary TEXT,
            status TEXT DEFAULT 'open',
            created_at TEXT
        )
        """
    )
    db.commit()
    db.close()


init_db()


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[Message]


class TicketRequest(BaseModel):
    name: str = ""
    complaint: str


class StatusUpdate(BaseModel):
    status: Literal["open", "in_progress", "resolved"]


SYSTEM_PROMPT = """You are an HR manager for a company complaint system where employees raise workplace, service, technical, billing, product, or safety complaints.
Your job: Listen empathetically to the user's problem and collect the key details (what happened, where, and when).
Ask at most one short question at a time and keep replies under 3 sentences.
Once you have enough details, tell the user to click the 'Raise Ticket' button.
Never promise a specific fix or timeline to resolve."""

CLASSIFY_PROMPT = """Analyze the complaint and reply ONLY with JSON in this exact format:
{"category":"...","severity":"...","summary":"..."}
- category: one of billing, technical, service, product, safety, other
- severity: one of low, medium, high, critical
  (critical = safety risk or total outage, high = major loss or blocked work, medium = moderate inconvenience, low = minor issue or suggestion)
- summary: one short sentence summarizing the issue"""


@app.post("/api/chat")
def chat(request: ChatRequest):
    if not request.messages:
        raise HTTPException(status_code=400, detail="Messages list cannot be empty")

    client = get_groq_client()
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="GROQ_API_KEY is not configured. Add it to your .env file.",
        )

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(m.model_dump() for m in request.messages)

    try:
        result = client.chat.completions.create(model=MODEL, messages=messages)
        reply = result.choices[0].message.content or ""
        return {"reply": reply.strip()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Chatbot error: {exc}")


def classify(text: str) -> dict:
    """Classify complaint text into category, severity, and a short summary."""
    data: dict = {}
    client = get_groq_client()
    if client is not None:
        try:
            result = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": CLASSIFY_PROMPT},
                    {"role": "user", "content": text},
                ],
                response_format={"type": "json_object"},
            )
            content = result.choices[0].message.content or "{}"
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}

    category = str(data.get("category", "other")).strip().lower()
    if category not in ALLOWED_CATEGORIES:
        category = "other"

    severity = str(data.get("severity", "medium")).strip().lower()
    if severity not in ALLOWED_SEVERITIES:
        severity = "medium"

    summary = str(data.get("summary", "")).strip() or text.strip()[:120]

    return {"category": category, "severity": severity, "summary": summary}


@app.post("/api/tickets")
def create_ticket(req: TicketRequest):
    complaint_text = req.complaint.strip()
    if not complaint_text:
        raise HTTPException(status_code=400, detail="Complaint text is empty")

    info = classify(complaint_text)
    reporter_name = req.name.strip() or "Anonymous"
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    db = get_db()
    cur = db.execute(
        """
        INSERT INTO tickets (name, complaint, category, severity, summary, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            reporter_name,
            complaint_text,
            info["category"],
            info["severity"],
            info["summary"],
            created_at,
        ),
    )
    db.commit()
    row = db.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()
    db.close()
    return dict(row)


@app.get("/api/tickets")
def list_tickets(severity: Optional[str] = None, status: Optional[str] = None):
    query = "SELECT * FROM tickets"
    clauses = []
    params: list[str] = []

    if severity:
        clauses.append("severity = ?")
        params.append(severity.strip().lower())
    if status:
        clauses.append("status = ?")
        params.append(status.strip().lower())

    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id DESC"

    db = get_db()
    rows = [dict(r) for r in db.execute(query, params).fetchall()]
    db.close()
    rows.sort(key=lambda t: SEVERITY_ORDER.get(t["severity"], 2))
    return rows


@app.patch("/api/tickets/{ticket_id}")
def update_status(ticket_id: int, body: StatusUpdate):
    db = get_db()
    cur = db.execute(
        "UPDATE tickets SET status = ? WHERE id = ?",
        (body.status, ticket_id),
    )
    if cur.rowcount == 0:
        db.close()
        raise HTTPException(status_code=404, detail="Ticket not found")
    db.commit()
    row = db.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    db.close()
    return dict(row)


@app.get("/api/stats")
def stats():
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
    open_count = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE status != 'resolved'"
    ).fetchone()[0]
    urgent = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE severity IN ('high', 'critical') AND status != 'resolved'"
    ).fetchone()[0]
    critical = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE severity = 'critical'"
    ).fetchone()[0]
    high = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE severity = 'high'"
    ).fetchone()[0]
    medium = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE severity = 'medium'"
    ).fetchone()[0]
    low = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE severity = 'low'"
    ).fetchone()[0]
    db.close()
    return {
        "total": total,
        "open": open_count,
        "urgent": urgent,
        "critical": critical,
        "high": high,
        "medium": medium,
        "low": low,
    }


app.mount("/", StaticFiles(directory=str(BASE_DIR), html=True), name="frontend")
