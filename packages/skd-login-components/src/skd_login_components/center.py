"""Personal, local search index. Pollers write snapshots; only changed records enter the outbox."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests


@dataclass(frozen=True)
class Entry:
    key: str
    kind: str
    title: str
    body: str = ""
    course: str = ""
    sender: str = ""
    url: str = ""
    published: str = ""
    details: dict = field(default_factory=dict)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_db():
    from skd_login.accounts import _accounts_root

    return Path(os.environ.get("SKD_CENTER_DB", _accounts_root().parent / "center" / "campus.sqlite3")).expanduser()


def connect(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=20)
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS records(
            id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, scope TEXT NOT NULL,
            remote TEXT NOT NULL, kind TEXT, title TEXT, body TEXT, course TEXT,
            sender TEXT, url TEXT, published TEXT, details TEXT, updated TEXT, unread INTEGER,
            UNIQUE(source,scope,remote));
        CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(title,course,sender,body,tokenize='trigram');
        CREATE TABLE IF NOT EXISTS syncs(
            source TEXT, scope TEXT, checked TEXT, count INTEGER, PRIMARY KEY(source,scope));
        CREATE TABLE IF NOT EXISTS events(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, record INTEGER REFERENCES records(id) ON DELETE CASCADE,
            action TEXT, created TEXT, delivered TEXT, title TEXT, course TEXT);
        CREATE INDEX IF NOT EXISTS pending ON events(delivered,seq);
    """)
    return db


def ingest(db, source: str, scope: str, entries: Iterable[Entry], *, notify=True, replace=False, feed=None):
    """Commit one complete source, including its change cursor, or nothing on reader failure."""
    snapshot = {entry.key: entry for entry in entries}
    feed = feed or scope
    stamp = now()
    added = changed = removed = 0
    notified = set()
    with db:
        db.execute("BEGIN IMMEDIATE")
        first = not db.execute("SELECT 1 FROM syncs WHERE source=? AND scope=?", (source, feed)).fetchone()
        existing = {r["remote"]: r["id"] for r in db.execute(
            "SELECT remote,id FROM records WHERE source=? AND scope=?", (source, scope))} if replace else {}
        # Feed readers return newest first. Preserve that order with the descending id cursor.
        for key in reversed(snapshot) if source in {"mail", "piazza"} else snapshot:
            item = snapshot[key]
            existing.pop(key, None)
            old = db.execute("SELECT * FROM records WHERE source=? AND scope=? AND remote=?",
                             (source, scope, key)).fetchone()
            values = (item.kind, item.title, item.body, item.course, item.sender, item.url,
                      item.published, json.dumps(item.details, ensure_ascii=False, sort_keys=True))
            if old and tuple(old[k] for k in ("kind", "title", "body", "course", "sender", "url",
                                              "published", "details")) == values:
                continue
            group = item.url if item.kind == "document" else key
            alert = int(not first and notify and group not in notified)
            if old:
                rid = old["id"]
                db.execute("""UPDATE records SET kind=?,title=?,body=?,course=?,sender=?,url=?,published=?,
                              details=?,updated=?,unread=? WHERE id=?""", (*values, stamp, alert, rid))
                db.execute("DELETE FROM terms WHERE rowid=?", (rid,))
                changed += 1
            else:
                rid = db.execute("""INSERT INTO records
                    (source,scope,remote,kind,title,body,course,sender,url,published,details,updated,unread)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (source, scope, key, *values, stamp, alert)).lastrowid
                added += 1
            db.execute("INSERT INTO terms(rowid,title,course,sender,body) VALUES(?,?,?,?,?)",
                       (rid, item.title, item.course, item.sender, item.body))
            if alert:
                notified.add(group)
                db.execute("INSERT INTO events(record,action,created,title,course) VALUES(?,?,?,?,?)",
                           (rid, "updated" if old else "new", stamp, item.title, item.course))
        # Bounded feeds are not authoritative about removals. Only prune complete local/directory scans.
        if replace:
            for rid in existing.values():
                db.execute("DELETE FROM terms WHERE rowid=?", (rid,))
                db.execute("DELETE FROM records WHERE id=?", (rid,))
                removed += 1
        db.execute("INSERT OR REPLACE INTO syncs VALUES (?,?,?,?)", (source, feed, stamp, len(snapshot)))
    return dict(source=source, baseline=first, scanned=len(snapshot), new=added, updated=changed,
                removed=removed, notified=len(notified))


def search(db, query="", *, source=None, kind=None, course=None, sender=None, since=None,
           unread=False, before=None, limit=20, inbox=False):
    clauses, args = [], []
    for column, value in (("source", source), ("kind", kind)):
        if value:
            clauses.append(f"{column}=?")
            args.append(value)
    for column, value in (("course", course), ("sender", sender)):
        if value:
            clauses.append(f"instr(lower({column}),lower(?))>0")
            args.append(value)
    if inbox:
        clauses.append("kind NOT IN ('document','teacher')")
    if unread:
        clauses.append("unread=1")
    if since:
        clauses.append("coalesce(nullif(published,''),updated)>=?")
        args.append(since)
    if before:
        clauses.append("id<?")
        args.append(before)
    # Phrase-quote FTS input. One/two-character Chinese terms cannot form trigrams.
    for word in query.split():
        if len(word) >= 3:
            clauses.append("id IN (SELECT rowid FROM terms WHERE terms MATCH ?)")
            args.append('"' + word.replace('"', '""') + '"')
        else:
            clauses.append("instr(lower(title||' '||course||' '||sender||' '||body),lower(?))>0")
            args.append(word)
    sql = "SELECT id,source,kind,title,course,sender,published,updated,unread,url,details,substr(body,1,220) preview FROM records"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC LIMIT ?"
    return [dict(row, details=json.loads(row["details"])) for row in db.execute(sql, [*args, limit])]


def events(db, *, after=None, limit=100):
    where = "e.delivered IS NULL" if after is None else "e.seq>?"
    return [dict(r) for r in db.execute(f"""SELECT e.seq,e.action,e.created,r.id,r.source,r.kind,e.title,e.course
        FROM events e JOIN records r ON r.id=e.record WHERE {where} ORDER BY e.seq LIMIT ?""",
        (limit,) if after is None else (after, limit))]


def deliver(db, *, webhook=False, output=None):
    """At-least-once; acknowledgement follows delivery. Never send bodies or credentials."""
    count = 0
    while True:
        with db:
            db.execute("BEGIN IMMEDIATE")
            batch = events(db)
            if not batch:
                return count
            if webhook:
                url = os.environ["SKD_CENTER_WEBHOOK"]
                if not url.startswith("https://"):
                    raise ValueError("SKD_CENTER_WEBHOOK must use HTTPS")
                result = requests.post(url, json={"events": batch}, allow_redirects=False, timeout=12)
                if not 200 <= result.status_code < 300:
                    raise RuntimeError(f"webhook HTTP {result.status_code}")
            elif output:
                with Path(output).open("a", encoding="utf-8") as stream:
                    for event in batch:
                        print(json.dumps(event, ensure_ascii=False), file=stream)
            else:
                print(json.dumps({"events": batch}, ensure_ascii=False), flush=True)
            db.execute("UPDATE events SET delivered=? WHERE seq<=? AND delivered IS NULL",
                       (now(), batch[-1]["seq"]))
            count += len(batch)
