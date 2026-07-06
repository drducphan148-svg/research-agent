#!/usr/bin/env python3
"""Database models for Research Agent — SQLite."""
import sqlite3
import json
from datetime import datetime, timezone
import os

DB_PATH = os.path.join(os.path.dirname(__file__), 'research.db')


# ── helpers ────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Create tables if not exist."""
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS research (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL,
            research_type TEXT DEFAULT 'cross_sectional',
            background  TEXT DEFAULT '',
            objectives  TEXT DEFAULT '',
            methods     TEXT DEFAULT '',
            expected_results TEXT DEFAULT '',
            status      TEXT DEFAULT 'draft',
            created_at  TEXT DEFAULT (datetime('now')),
            updated_at  TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS field_definition (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            research_id INTEGER NOT NULL REFERENCES research(id) ON DELETE CASCADE,
            field_name  TEXT NOT NULL,
            field_type  TEXT NOT NULL DEFAULT 'text',
            field_options TEXT DEFAULT '[]',
            field_order INTEGER DEFAULT 0,
            required    INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS patient (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            research_id INTEGER NOT NULL REFERENCES research(id) ON DELETE CASCADE,
            patient_code TEXT DEFAULT '',
            data        TEXT DEFAULT '{}',
            created_at  TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS discussion_section (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            research_id INTEGER NOT NULL REFERENCES research(id) ON DELETE CASCADE,
            section     TEXT DEFAULT '',
            content     TEXT DEFAULT '',
            created_at  TEXT DEFAULT (datetime('now'))
        );
    """)
    conn.commit()
    conn.close()


# ── Research ───────────────────────────────────────
def create_research(title, research_type):
    conn = get_db()
    conn.execute("INSERT INTO research (title, research_type) VALUES (?, ?)",
                 (title, research_type))
    conn.commit()
    rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return rid


def get_research(rid):
    conn = get_db()
    row = conn.execute("SELECT * FROM research WHERE id=?", (rid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_research():
    conn = get_db()
    rows = conn.execute("SELECT * FROM research ORDER BY updated_at DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_research(rid, **kwargs):
    allowed = {'title', 'research_type', 'background', 'objectives',
               'methods', 'expected_results', 'status'}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates:
        return
    updates['updated_at'] = datetime.now(timezone.utc).isoformat()
    sets = ', '.join(f"{k}=?" for k in updates)
    vals = list(updates.values()) + [rid]
    conn = get_db()
    conn.execute(f"UPDATE research SET {sets} WHERE id=?", vals)
    conn.commit()
    conn.close()


def delete_research(rid):
    conn = get_db()
    conn.execute("DELETE FROM research WHERE id=?", (rid,))
    conn.commit()
    conn.close()


# ── Field Definitions ──────────────────────────────
def get_fields(research_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM field_definition WHERE research_id=? ORDER BY field_order, id",
        (research_id,)
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d['field_options'] = json.loads(d['field_options']) if isinstance(d['field_options'], str) else d['field_options']
        except (json.JSONDecodeError, TypeError):
            d['field_options'] = []
        result.append(d)
    return result


def save_fields(research_id, fields):
    """Replace all field definitions for a research."""
    conn = get_db()
    conn.execute("DELETE FROM field_definition WHERE research_id=?", (research_id,))
    for order, f in enumerate(fields):
        conn.execute(
            "INSERT INTO field_definition (research_id, field_name, field_type, field_options, field_order, required) VALUES (?,?,?,?,?,?)",
            (research_id, f['name'], f.get('type', 'text'),
             json.dumps(f.get('options', []), ensure_ascii=False),
             order, 1 if f.get('required') else 0)
        )
    conn.commit()
    conn.close()


# ── Patient Data ───────────────────────────────────
def add_patient(research_id, patient_code, data_dict):
    conn = get_db()
    conn.execute(
        "INSERT INTO patient (research_id, patient_code, data) VALUES (?,?,?)",
        (research_id, patient_code, json.dumps(data_dict, ensure_ascii=False))
    )
    conn.commit()
    pid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return pid


def get_patients(research_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM patient WHERE research_id=? ORDER BY id", (research_id,)
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d['data_obj'] = json.loads(d['data'])
        result.append(d)
    return result


def delete_patient(pid):
    conn = get_db()
    conn.execute("DELETE FROM patient WHERE id=?", (pid,))
    conn.commit()
    conn.close()


# ── Discussion ─────────────────────────────────────
def get_discussion(research_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM discussion_section WHERE research_id=? ORDER BY id",
        (research_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_discussion(research_id, sections):
    """Replace all discussion sections."""
    conn = get_db()
    conn.execute("DELETE FROM discussion_section WHERE research_id=?", (research_id,))
    for sec in sections:
        conn.execute(
            "INSERT INTO discussion_section (research_id, section, content) VALUES (?,?,?)",
            (research_id, sec.get('section', ''), sec.get('content', ''))
        )
    conn.commit()
    conn.close()
