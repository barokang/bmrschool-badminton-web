"""스모크 테스트: 전 엔드포인트를 실제 서버에 대고 확인한다.

로컬:  cd backend && DATABASE_URL="$DATABASE_URL" python3 tests_smoke.py
라이브: python3 tests_smoke.py https://bmrschool-badminton-api.onrender.com
"""
import json
import sys

import requests as rq

from app import app  # noqa: E402  (로컬 모드에서만 쓰지만 import는 무해)

BASE = (sys.argv[1] if len(sys.argv) > 1 else "").rstrip("/")
LOCAL = not BASE


def call(method, path, **kw):
    if LOCAL:
        res = app.test_client().open(path, method=method, **kw)
        try:
            body = json.loads(res.get_data(as_text=True) or "null")
        except Exception:
            body = None
        return res.status_code, body, len(res.get_data())

    res = rq.request(method, BASE + path, timeout=90, **kw)
    try:
        body = res.json()
    except Exception:
        body = None
    return res.status_code, body, len(res.content)


def show(label, out):
    code, body, size = out
    print(label, code, json.dumps(body, ensure_ascii=False)[:400])
    return code, body


def main():
    ok = True

    code, body, size = call("HEAD", "/api/health")
    print("HEAD /api/health", code, "bytes=", size)
    ok &= code == 200

    out = show("GET /api/health", call("GET", "/api/health"))
    ok &= out[0] == 200 and (out[1] or {}).get("db") == "ok"
    ok &= call("GET", "/api/health")[2] < 1024

    boot = show("GET /api/bootstrap", call("GET", "/api/bootstrap"))[1]
    ok &= len(boot["players"]) >= 10
    print("  players:", [p["name"] for p in boot["players"]])
    print("  matches:", len(boot["matches"]), "plans:", list(boot["plans"])[:5])

    # ---- player lifecycle
    p = show("POST /api/players", call("POST", "/api/players", json={"name": "테스트선생님", "order": 99}))[1]
    pid = p["player"]["id"]
    show("PATCH /api/players", call("PATCH", "/api/players/" + pid, json={"name": "테스트선생님2"}))

    # ---- match lifecycle
    m = show("POST /api/matches", call("POST", "/api/matches", json={
        "date": "2026-12-14", "mode": "singles",
        "a": ["p1"], "b": [pid], "sa": 11, "sb": 7,
    }, ))[1]
    mid = m["match"]["id"]
    show("PUT /api/matches", call("PUT", "/api/matches/" + mid, json={
        "date": "2026-12-14", "mode": "singles",
        "a": ["p1"], "b": [pid], "sa": 9, "sb": 11,
    }))
    code, _ = show("DELETE player with match (expect 409)", call("DELETE", "/api/players/" + pid))
    ok &= code == 409

    code, _ = show("POST tie (expect 400)", call("POST", "/api/matches", json={
        "date": "2026-12-14", "mode": "singles", "a": ["p1"], "b": [pid], "sa": 5, "sb": 5,
    }))
    ok &= code == 400

    # ---- plan lifecycle
    plan = {
        "mode": "doubles", "playerIds": ["p1", "p2", "p3", "p4"], "perGame": 3,
        "src": "smoketest1", "ts": 1,
        "matches": [
            {"a": ["p1", "p2"], "b": ["p3", "p4"], "sa": "11", "sb": "8"},
            {"a": ["p1", "p3"], "b": ["p2", "p4"], "sa": "", "sb": ""},
        ],
    }
    show("PUT /api/plans", call("PUT", "/api/plans/2026-12-14", json=plan))
    boot2 = call("GET", "/api/bootstrap")[1]
    ok &= "2026-12-14" in boot2["plans"]
    print("  plan matches:", boot2["plans"]["2026-12-14"]["matches"])

    show("DELETE /api/plans", call("DELETE", "/api/plans/2026-12-14"))
    show("DELETE /api/matches", call("DELETE", "/api/matches/" + mid))
    code, _ = show("DELETE player (now allowed)", call("DELETE", "/api/players/" + pid))
    ok &= code == 200

    boot3 = call("GET", "/api/bootstrap")[1]
    print("cleanup -> players:", len(boot3["players"]), "matches:", len(boot3["matches"]),
          "plans:", list(boot3["plans"]))

    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
