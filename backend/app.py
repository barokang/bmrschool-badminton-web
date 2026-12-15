"""별무리 배드민턴 API.

Flask + psycopg2. Supabase Postgres의 badminton_* 테이블만 사용한다.
(bmrschool-bible-reading 테이블은 건드리지 않는다.)
"""
import os
import random
import re
import string
import threading
import traceback

import psycopg2
from psycopg2 import pool
from psycopg2.extras import Json, RealDictCursor
from flask import Flask, jsonify, request

DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()

SEED_TEACHERS = [
    "강윤민", "정혜은", "김한나", "김동휘", "이은택",
    "이상찬", "권오상", "강미원", "구본길", "박한배",
]

MODES = {"singles": 1, "doubles": 2, "triples": 3}

app = Flask(__name__)

_pool = None
_pool_lock = threading.Lock()
_schema_ready = False
_schema_lock = threading.Lock()


# ---------------------------------------------------------------- DB helpers
def _dsn():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL environment variable is not set")
    url = DATABASE_URL
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = pool.ThreadedConnectionPool(
                    1, 5, _dsn(), connect_timeout=10, keepalives=1,
                    keepalives_idle=30, keepalives_interval=10, keepalives_count=5,
                )
    return _pool


def _reset_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.closeall()
            except Exception:
                pass
        _pool = None


class _Conn:
    """Connection context manager: returns the connection to the pool, or
    throws the pool away when the connection turns out to be broken."""

    def __enter__(self):
        self.db = _get_pool().getconn()
        return self.db

    def __exit__(self, exc_type, exc, tb):
        broken = exc_type is not None and isinstance(
            exc, (psycopg2.OperationalError, psycopg2.InterfaceError)
        )
        try:
            if exc_type is None:
                self.db.commit()
            else:
                self.db.rollback()
        except Exception:
            broken = True
        if broken:
            try:
                self.db.close()
            except Exception:
                pass
            _reset_pool()
        else:
            try:
                _get_pool().putconn(self.db, close=broken)
            except Exception:
                pass
        return False


def db():
    return _Conn()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS badminton_players (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    ord         INTEGER NOT NULL DEFAULT 0,
    ts          BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS badminton_matches (
    id          TEXT PRIMARY KEY,
    match_date  TEXT NOT NULL,
    mode        TEXT NOT NULL,
    team_a      JSONB NOT NULL DEFAULT '[]'::jsonb,
    team_b      JSONB NOT NULL DEFAULT '[]'::jsonb,
    score_a     INTEGER NOT NULL,
    score_b     INTEGER NOT NULL,
    ts          BIGINT,
    src         TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS badminton_matches_date_idx
    ON badminton_matches (match_date);

CREATE TABLE IF NOT EXISTS badminton_plans (
    plan_date   TEXT PRIMARY KEY,
    mode        TEXT NOT NULL,
    player_ids  JSONB NOT NULL DEFAULT '[]'::jsonb,
    per_game    INTEGER,
    src         TEXT,
    ts          BIGINT,
    matches     JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def ensure_schema():
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        for attempt in (1, 2):
            try:
                with db() as conn:
                    with conn.cursor() as cur:
                        cur.execute(SCHEMA_SQL)
                        cur.execute("SELECT count(*) AS n FROM badminton_players")
                        empty = cur.fetchone()[0] == 0
                        if empty:
                            base = int(__import__("time").time() * 1000)
                            for i, name in enumerate(SEED_TEACHERS, start=1):
                                cur.execute(
                                    "INSERT INTO badminton_players (id, name, ord, ts) "
                                    "VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                                    ("p%d" % i, name, i, base),
                                )
                _schema_ready = True
                return
            except Exception:
                if attempt == 2:
                    raise
                _reset_pool()


@app.before_request
def _before():
    if request.method == "OPTIONS":
        return ("", 204)
    # health must stay fast even when the schema is not created yet
    if request.path in ("/api/health", "/api/health/"):
        return None
    ensure_schema()


@app.after_request
def _cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,HEAD,OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type,Accept"
    resp.headers["Access-Control-Max-Age"] = "86400"
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- utilities
def _err(msg, code=400):
    return jsonify(ok=False, error=msg), code


def _rand_id(prefix):
    return prefix + "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(8))


def _player_row(r):
    return {"id": r["id"], "name": r["name"], "order": r["ord"], "ts": r["ts"]}


def _match_row(r):
    return {
        "id": r["id"],
        "date": r["match_date"],
        "mode": r["mode"],
        "a": r["team_a"],
        "b": r["team_b"],
        "sa": r["score_a"],
        "sb": r["score_b"],
        "ts": r["ts"],
        "src": r["src"],
    }


def _plan_row(r):
    return {
        "date": r["plan_date"],
        "mode": r["mode"],
        "playerIds": r["player_ids"],
        "perGame": r["per_game"],
        "src": r["src"],
        "ts": r["ts"],
        "matches": r["matches"],
    }


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _clean_team(value, mode):
    if not isinstance(value, list):
        return None
    size = MODES[mode]
    ids = [str(v) for v in value if v]
    if len(ids) != size or len(set(ids)) != size:
        return None
    return ids


def _clean_score(value):
    if value is None or value == "":
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    if n < 0 or n > 99:
        return None
    return n


# ---------------------------------------------------------------- endpoints
@app.route("/api/health", methods=["GET", "HEAD"])
def health():
    try:
        with db() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return jsonify(ok=True, db="ok"), 200
    except Exception as exc:
        app.logger.warning("health check failed: %s", exc.__class__.__name__)
        _reset_pool()
        return jsonify(ok=False, db="error"), 503


@app.route("/api/bootstrap", methods=["GET"])
def bootstrap():
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT id, name, ord, ts FROM badminton_players "
                    "ORDER BY ord ASC, name ASC"
                )
                players = [_player_row(r) for r in cur.fetchall()]
                cur.execute(
                    "SELECT * FROM badminton_matches ORDER BY match_date ASC, ts ASC"
                )
                matches = [_match_row(r) for r in cur.fetchall()]
                cur.execute("SELECT * FROM badminton_plans ORDER BY plan_date ASC")
                plans = {}
                for r in cur.fetchall():
                    plans[r["plan_date"]] = _plan_row(r)
        return jsonify(ok=True, players=players, matches=matches, plans=plans)
    except Exception as exc:
        app.logger.error("bootstrap failed: %s", exc)
        return _err("db_error", 500)


@app.route("/api/players", methods=["POST"])
def create_player():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    if not name:
        return _err("name_required")
    pid = str(body.get("id") or "").strip() or _rand_id("u")
    try:
        order = int(body.get("order") or 0)
    except (TypeError, ValueError):
        order = 0
    ts = body.get("ts")
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "INSERT INTO badminton_players (id, name, ord, ts) "
                    "VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING "
                    "RETURNING id, name, ord, ts",
                    (pid, name, order, ts),
                )
                r = cur.fetchone()
                if r is None:
                    return _err("duplicate_id", 409)
        return jsonify(ok=True, player=_player_row(r)), 201
    except Exception as exc:
        app.logger.error("create_player failed: %s", exc)
        return _err("db_error", 500)


@app.route("/api/players/<pid>", methods=["PATCH"])
def update_player(pid):
    body = request.get_json(silent=True) or {}
    sets, params = [], []
    if "name" in body:
        name = str(body.get("name") or "").strip()
        if not name:
            return _err("name_required")
        sets.append("name = %s")
        params.append(name)
    if "order" in body:
        try:
            sets.append("ord = %s")
            params.append(int(body.get("order") or 0))
        except (TypeError, ValueError):
            return _err("bad_order")
    if not sets:
        return _err("nothing_to_update")
    params.append(pid)
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "UPDATE badminton_players SET " + ", ".join(sets) +
                    " WHERE id = %s RETURNING id, name, ord, ts",
                    params,
                )
                r = cur.fetchone()
        if r is None:
            return _err("not_found", 404)
        return jsonify(ok=True, player=_player_row(r))
    except Exception as exc:
        app.logger.error("update_player failed: %s", exc)
        return _err("db_error", 500)


@app.route("/api/players/<pid>", methods=["DELETE"])
def delete_player(pid):
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT count(*) AS n FROM badminton_matches "
                    "WHERE team_a ? %s OR team_b ? %s",
                    (pid, pid),
                )
                used = cur.fetchone()["n"]
                if used:
                    return _err("has_matches:%d" % used, 409)
                cur.execute("DELETE FROM badminton_players WHERE id = %s RETURNING id", (pid,))
                r = cur.fetchone()
        if r is None:
            return _err("not_found", 404)
        return jsonify(ok=True)
    except Exception as exc:
        app.logger.error("delete_player failed: %s", exc)
        return _err("db_error", 500)


def _match_values(body):
    date = str(body.get("date") or "").strip()
    if not DATE_RE.match(date):
        return None, "bad_date"
    mode = str(body.get("mode") or "").strip()
    if mode not in MODES:
        return None, "bad_mode"
    a = _clean_team(body.get("a"), mode)
    b = _clean_team(body.get("b"), mode)
    if a is None or b is None:
        return None, "bad_teams"
    if set(a) & set(b):
        return None, "overlap"
    sa = _clean_score(body.get("sa"))
    sb = _clean_score(body.get("sb"))
    if sa is None or sb is None:
        return None, "bad_score"
    if sa == sb:
        return None, "tie"
    ts = body.get("ts")
    src = body.get("src") or None
    return (date, mode, Json(a), Json(b), sa, sb, ts, src), None


@app.route("/api/matches", methods=["POST"])
def create_match():
    body = request.get_json(silent=True) or {}
    values, error = _match_values(body)
    if error:
        return _err(error)
    mid = str(body.get("id") or "").strip() or _rand_id("m")
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "INSERT INTO badminton_matches "
                    "(id, match_date, mode, team_a, team_b, score_a, score_b, ts, src) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (id) DO UPDATE SET "
                    "match_date = EXCLUDED.match_date, mode = EXCLUDED.mode, "
                    "team_a = EXCLUDED.team_a, team_b = EXCLUDED.team_b, "
                    "score_a = EXCLUDED.score_a, score_b = EXCLUDED.score_b, "
                    "ts = EXCLUDED.ts, src = EXCLUDED.src "
                    "RETURNING *",
                    (mid,) + values,
                )
                r = cur.fetchone()
        return jsonify(ok=True, match=_match_row(r)), 201
    except Exception as exc:
        app.logger.error("create_match failed: %s", exc)
        return _err("db_error", 500)


@app.route("/api/matches/<mid>", methods=["PUT"])
def update_match(mid):
    body = request.get_json(silent=True) or {}
    values, error = _match_values(body)
    if error:
        return _err(error)
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "UPDATE badminton_matches SET match_date = %s, mode = %s, "
                    "team_a = %s, team_b = %s, score_a = %s, score_b = %s, "
                    "ts = %s, src = %s WHERE id = %s RETURNING *",
                    values + (mid,),
                )
                r = cur.fetchone()
        if r is None:
            return _err("not_found", 404)
        return jsonify(ok=True, match=_match_row(r))
    except Exception as exc:
        app.logger.error("update_match failed: %s", exc)
        return _err("db_error", 500)


@app.route("/api/matches/<mid>", methods=["DELETE"])
def delete_match(mid):
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM badminton_matches WHERE id = %s RETURNING id", (mid,))
                r = cur.fetchone()
        if r is None:
            return _err("not_found", 404)
        return jsonify(ok=True)
    except Exception as exc:
        app.logger.error("delete_match failed: %s", exc)
        return _err("db_error", 500)


def _clean_plan_matches(value, mode):
    if not isinstance(value, list):
        return None
    size = MODES[mode]
    out = []
    for item in value:
        if not isinstance(item, dict):
            return None
        a = [str(v) for v in (item.get("a") or []) if v]
        b = [str(v) for v in (item.get("b") or []) if v]
        if len(a) != size or len(b) != size or set(a) & set(b):
            return None
        out.append({
            "a": a,
            "b": b,
            "sa": "" if item.get("sa") in (None, "") else str(item.get("sa")),
            "sb": "" if item.get("sb") in (None, "") else str(item.get("sb")),
        })
    return out


@app.route("/api/plans/<date>", methods=["PUT"])
def put_plan(date):
    if not DATE_RE.match(date or ""):
        return _err("bad_date")
    body = request.get_json(silent=True) or {}
    mode = str(body.get("mode") or "").strip()
    if mode not in MODES:
        return _err("bad_mode")
    matches = _clean_plan_matches(body.get("matches"), mode)
    if matches is None:
        return _err("bad_matches")
    player_ids = [str(v) for v in (body.get("playerIds") or []) if v]
    per_game = body.get("perGame")
    try:
        per_game = int(per_game) if per_game not in (None, "") else None
    except (TypeError, ValueError):
        per_game = None
    try:
        with db() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "INSERT INTO badminton_plans "
                    "(plan_date, mode, player_ids, per_game, src, ts, matches, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, now()) "
                    "ON CONFLICT (plan_date) DO UPDATE SET "
                    "mode = EXCLUDED.mode, player_ids = EXCLUDED.player_ids, "
                    "per_game = EXCLUDED.per_game, src = EXCLUDED.src, "
                    "ts = EXCLUDED.ts, matches = EXCLUDED.matches, updated_at = now() "
                    "RETURNING *",
                    (date, mode, Json(player_ids), per_game, body.get("src"),
                     body.get("ts"), Json(matches)),
                )
                r = cur.fetchone()
        return jsonify(ok=True, plan=_plan_row(r))
    except Exception as exc:
        app.logger.error("put_plan failed: %s", exc)
        return _err("db_error", 500)


@app.route("/api/plans/<date>", methods=["DELETE"])
def delete_plan(date):
    try:
        with db() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM badminton_plans WHERE plan_date = %s", (date,))
        return jsonify(ok=True)
    except Exception as exc:
        app.logger.error("delete_plan failed: %s", exc)
        return _err("db_error", 500)


@app.route("/", methods=["GET"])
def index():
    return jsonify(ok=True, service="bmrschool-badminton-api",
                   endpoints=["/api/health", "/api/bootstrap"])


@app.errorhandler(500)
def _on_500(exc):
    app.logger.error("unhandled: %s", traceback.format_exc())
    return jsonify(ok=False, error="server_error"), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
