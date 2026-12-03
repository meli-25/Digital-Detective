"""SQLite: одно соединение на запрос, изменения только через параметры SQL."""

import sqlite3
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT 'Моя команда',
    notes TEXT NOT NULL DEFAULT '',
    suspect TEXT NOT NULL DEFAULT '',
    motive TEXT NOT NULL DEFAULT '',
    method TEXT NOT NULL DEFAULT '',
    proof TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bookmarks (
    team_id TEXT NOT NULL REFERENCES teams(id),
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (team_id, evidence_id)
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db():
    get_db().executescript(SCHEMA)
