"""Web dashboard for the demo.  Run:  python app.py   then open http://localhost:8080

Uses only the Python standard library + psycopg2. On start it builds the whole
distributed database (setup_cluster.py), then serves the dashboard.
"""
import json, os, random, sys, threading, time, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

import psycopg2
import setup_cluster
from config import NODES, HEAD_OFFICE, BACKUP_SITE, frag, conn_params
from data_gen import generate
from router import BaselineRouter, FailoverRouter, SiteUnavailable
from nodes import stop_site, start_site, is_up
from twopc import transfer_patient

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.getenv("PORT", "8080"))
LOCK = threading.Lock()          # one demo action at a time keeps the output easy to follow
ROUTERS = {"backup": FailoverRouter(), "nobackup": BaselineRouter()}
STATE = {"ready": False, "message": "Starting..."}
_, _, PATIENTS, _ = generate()


def reset_routers():
    for r in ROUTERS.values():
        r.reset_health()
        r.close()


def q(code, sql, params=None):
    c = psycopg2.connect(**conn_params(code))
    c.autocommit = True
    try:
        with c.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else []
    finally:
        c.close()


# ---------------------------------------------------------------- actions
def api_status():
    sites = []
    for code, n in NODES.items():
        up = is_up(code)
        info = {"code": code, "city": n["city"], "site": n["site"], "up": up,
                "backup_at": NODES[BACKUP_SITE[code]]["city"],
                "holds_backup_of": NODES[[c for c, b in BACKUP_SITE.items() if b == code][0]]["city"]}
        if up:
            info["patients"] = q(code, f"SELECT count(*) FROM {frag('patient', code)}")[0][0]
            info["appointments"] = q(code, f"SELECT count(*) FROM {frag('appointment', code)}")[0][0]
        sites.append(info)
    return {"ready": STATE["ready"], "message": STATE["message"], "sites": sites}


def api_site(code, action):
    if code not in NODES:
        raise ValueError("unknown site")
    (stop_site if action == "stop" else start_site)(code)
    reset_routers()
    return {"ok": True, "message": f"{NODES[code]['city']} site is now {'OFF' if action == 'stop' else 'ON'}"}


def api_search(patient_id, use_backup):
    r = ROUTERS["backup" if use_backup else "nobackup"]
    unreachable = []
    for city in NODES:
        try:
            res = r.patient_history(city, patient_id)
        except SiteUnavailable:
            unreachable.append(NODES[city]["city"])
            continue
        if res.rows:
            return {"found": True, "patient": res.rows[0][0], "home_city": NODES[city]["city"],
                    "served_by": NODES[res.served_by]["city"], "used_backup": res.used_backup,
                    "ms": round(res.ms, 2),
                    "appointments": [[str(x) for x in row[1:]] for row in res.rows]}
    return {"found": False, "unreachable": unreachable,
            "message": (f"Could not reach the data of: {', '.join(unreachable)}. The patient may be stored there."
                        if unreachable else "No patient with this ID.")}


def api_availability(use_backup, n=300):
    r = ROUTERS["backup" if use_backup else "nobackup"]
    rnd = random.Random(7)
    ok = backup = 0
    failed = {}
    for p in (rnd.choice(PATIENTS) for _ in range(n)):
        try:
            res = r.patient_history(p["code"], p["patient_id"])
            ok += 1
            backup += res.used_backup
        except SiteUnavailable:
            failed[p["city"]] = failed.get(p["city"], 0) + 1
    return {"requests": n, "answered": ok, "pct": round(100 * ok / n, 1), "from_backup": backup, "failed": failed}


def api_transfer(patient_id, src, dst, fail):
    if src == dst or src not in NODES or dst not in NODES:
        raise ValueError("choose two different cities")
    down = [NODES[c]["city"] for c in (src, dst) if not is_up(c)]
    log = []
    ok = transfer_patient(patient_id, src, dst, fail_after_prepare=fail, log=log.append)
    if down:   # show a plain message instead of the raw connection error
        log = [f"  failure: {', '.join(down)} site is off, so it cannot vote YES" if "failure: connection" in l else l
               for l in log]
    where = {}
    for code in NODES:
        where[NODES[code]["city"]] = (q(code, f"SELECT count(*) FROM {frag('patient', code)} WHERE patient_id=%s",
                                        [patient_id])[0][0] if is_up(code) else "site off")
    return {"committed": ok, "log": log, "where": where}


def api_correctness():
    off = [NODES[c]["city"] for c in NODES if not is_up(c)]
    if off:
        raise RuntimeError(f"Turn {', '.join(off)} back on first: the check reads every site.")
    head = HEAD_OFFICE
    out = {}
    ids = {}
    for code in NODES:
        ids[code] = {r[0] for r in q(code, f"SELECT patient_id FROM {frag('patient', code)}")}
    union = set().union(*ids.values())
    out["fragments"] = {NODES[c]["city"]: len(v) for c, v in ids.items()}
    out["total"] = len(union)
    out["overlap"] = sum(len(ids[a] & ids[b]) for a in NODES for b in NODES if a < b)
    out["view_count"] = q(head, "SELECT count(*) FROM patient_all")[0][0]
    out["vertical_rows"] = q(head, "SELECT count(*) FROM patient_global")[0][0]
    checks = []
    for c, b in BACKUP_SITE.items():
        sql = f"SELECT md5(string_agg(t::text, '|' ORDER BY patient_id)) FROM {frag('patient', c)} t"
        checks.append({"fragment": frag("patient", c), "backup_at": NODES[b]["city"],
                       "match": q(c, sql)[0][0] == q(b, sql)[0][0]})
    out["backups"] = checks
    return out


def api_reset():
    for code in NODES:
        if not is_up(code):
            start_site(code)
    reset_routers()
    setup_cluster.main()
    return {"ok": True, "message": "Database rebuilt from scratch"}


# ---------------------------------------------------------------- web server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method):
        u = urlparse(self.path)
        p = {k: v[0] for k, v in parse_qs(u.query).items()}
        if method == "GET" and u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "web", "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if method == "GET" and u.path == "/api/status":
            return self._send(200, api_status())
        if not STATE["ready"]:
            return self._send(503, {"error": STATE["message"]})
        routes = {
            ("POST", "/api/site"): lambda: api_site(p["code"], p["action"]),
            ("GET", "/api/search"): lambda: api_search(int(p["id"]), p.get("backup", "1") == "1"),
            ("POST", "/api/availability"): lambda: api_availability(p.get("backup", "1") == "1"),
            ("POST", "/api/transfer"): lambda: api_transfer(int(p["id"]), p["from"], p["to"], p.get("fail") == "1"),
            ("POST", "/api/correctness"): api_correctness,
            ("POST", "/api/reset"): api_reset,
        }
        fn = routes.get((method, u.path))
        if not fn:
            return self._send(404, {"error": "not found"})
        try:
            with LOCK:
                return self._send(200, fn())
        except (KeyError, ValueError) as e:
            return self._send(400, {"error": "Please type a valid patient ID (a number) and choose two different cities."})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e).splitlines()[0] if str(e) else type(e).__name__})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def boot():
    try:
        STATE["message"] = "Waiting for the three database sites..."
        t0 = time.time()
        while not all(is_up(c) for c in NODES):
            if time.time() - t0 > 120:
                raise RuntimeError("database sites did not start")
            time.sleep(1)
        STATE["message"] = "Building the distributed database (about 20 seconds)..."
        setup_cluster.main()
        STATE["ready"], STATE["message"] = True, "Ready"
        print(f"\n  Dashboard ready:  http://localhost:{PORT}\n", flush=True)
    except Exception as e:
        traceback.print_exc()
        STATE["message"] = f"Setup failed: {e}"


if __name__ == "__main__":
    threading.Thread(target=boot, daemon=True).start()
    print(f"Starting dashboard on port {PORT} ...", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
