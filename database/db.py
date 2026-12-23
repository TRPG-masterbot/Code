import os
import sqlite3
import hashlib

from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone

DB_PATH = Path(
  os.environ.get(
    "TRPG_INPUT_DB",
    str(Path.home() / "trpg_data" / "input_logs.db")
  )
)

DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def init_db():
  with closing(sqlite3.connect(DB_PATH)) as conn:
    conn.execute("""
      CREATE TABLE IF NOT EXISTS input_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT NOT NULL,
        input_text TEXT NOT NULL,
        created_at TEXT NOT NULL
      )
    """)

    conn.commit()


def save_input(session_id, input_text):

  if not input_text or not input_text.strip():
    return

  session_hash = hashlib.sha256(
    session_id.encode("utf-8")
  ).hexdigest()

  created_at = datetime.now(
    timezone.utc
  ).isoformat()

  with closing(sqlite3.connect(DB_PATH, timeout=5)) as conn:

    conn.execute("""
      INSERT INTO input_logs (
        session_id,
        input_text,
        created_at
      )
      VALUES (?, ?, ?)
    """, (session_hash, input_text, created_at))

    conn.commit()


def get_inputs():

  with closing(sqlite3.connect(DB_PATH)) as conn:

    cursor = conn.execute("""
      SELECT id, session_id, input_text, created_at
      FROM input_logs
      ORDER BY id DESC
    """)

    return cursor.fetchall()