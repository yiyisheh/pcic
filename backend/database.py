import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .models import AuditLog, ECN, now


class DomainError(Exception):
    def __init__(self, detail, status_code=409):
        super().__init__(str(detail))
        self.detail = detail
        self.status_code = status_code


class Store:
    def __init__(self, path):
        self.path = str(path)
        self.uri = self.path == ":memory:"
        self.anchor = None
        if self.uri:
            self.path = f"file:pcic-{uuid4()}?mode=memory&cache=shared"
            self.anchor = self.connect()
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.transaction(write=True) as tx:
            for statement in (
                "CREATE TABLE IF NOT EXISTS records (kind TEXT, key TEXT, body TEXT NOT NULL, "
                "PRIMARY KEY(kind, key))",
                "CREATE TABLE IF NOT EXISTS audit_logs (seq INTEGER PRIMARY KEY, "
                "ecn_id TEXT NOT NULL, body TEXT NOT NULL)",
                "CREATE INDEX IF NOT EXISTS audit_ecn ON audit_logs (ecn_id, seq)",
                "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_logs "
                "BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END",
                "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_logs "
                "BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END",
                "CREATE TRIGGER IF NOT EXISTS audit_no_replace BEFORE INSERT ON audit_logs "
                "WHEN EXISTS (SELECT 1 FROM audit_logs WHERE seq=NEW.seq) "
                "BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END",
            ):
                tx.conn.execute(statement)

    def connect(self):
        conn = sqlite3.connect(self.path, uri=self.uri, timeout=15, check_same_thread=False)
        conn.execute("PRAGMA recursive_triggers=ON")
        return conn

    @contextmanager
    def transaction(self, *, write=False):
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Repository(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def close(self):
        if self.anchor is not None:
            self.anchor.close()


class Repository:
    def __init__(self, conn):
        self.conn = conn

    def get(self, kind, key):
        row = self.conn.execute(
            "SELECT body FROM records WHERE kind=? AND key=?", (kind, key)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind, key, value):
        self.conn.execute(
            "INSERT INTO records VALUES (?, ?, ?) ON CONFLICT(kind, key) "
            "DO UPDATE SET body=excluded.body",
            (kind, key, json.dumps(value, ensure_ascii=False, allow_nan=False)),
        )

    def all(self, kind):
        rows = self.conn.execute("SELECT body FROM records WHERE kind=? ORDER BY key", (kind,))
        return [json.loads(body) for (body,) in rows]

    def ecn(self, ecn_id):
        record = self.get("ecn", ecn_id)
        if record is None:
            raise DomainError("ECN 不存在", 404)
        return ECN.model_validate(record)

    def audit(self, ecn_id, actor, department, action, before, after, explanation):
        entry = AuditLog(
            log_id=uuid4().hex, ecn_id=ecn_id, timestamp=now(), actor=actor,
            department=department, action=action, before_snapshot=before,
            after_snapshot=after, explanation=explanation,
        )
        self.conn.execute(
            "INSERT INTO audit_logs (ecn_id, body) VALUES (?, ?)",
            (ecn_id, entry.model_dump_json()),
        )

    def save_ecn(self, ecn, *, actor, department, action, explanation):
        before = self.get("ecn", ecn.ecn_id)
        after = ecn.model_dump(mode="json")
        self.put("ecn", ecn.ecn_id, after)
        self.audit(ecn.ecn_id, actor, department, action, before, after, explanation)
        return ecn

    def audit_logs(self, ecn_id):
        self.ecn(ecn_id)
        rows = self.conn.execute(
            "SELECT body FROM audit_logs WHERE ecn_id=? ORDER BY seq", (ecn_id,)
        )
        return [json.loads(body) for (body,) in rows]
