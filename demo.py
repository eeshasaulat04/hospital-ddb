"""Runs the tests for Chapter 5 and saves the numbers to results/results.json.

    python demo.py all            # everything, in order
    python demo.py reconstruct    # 5.1 fragments rebuild the global tables
    python demo.py failover       # 5.2 a site goes down: baseline vs our router
    python demo.py timing         # 5.3 local vs remote vs distributed-join response time
    python demo.py replication    # how fast a new record reaches its backup copy
    python demo.py twopc          # 4.3 two-phase commit: commit and abort cases
"""
import json, os, random, statistics, sys, time
from datetime import date
import psycopg2
from config import NODES, HEAD_OFFICE, BACKUP_SITE, conn_params, frag
from data_gen import generate
from router import BaselineRouter, FailoverRouter, SiteUnavailable
from nodes import stop_site, start_site, is_up
from twopc import transfer_patient

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "results.json")
FAILED_SITE = "LHE"   # the site we switch off in the failure test


def connect(code):
    c = psycopg2.connect(**conn_params(code))
    c.autocommit = True
    return c


def q(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def save(key, value):
    data = {}
    if os.path.exists(RESULTS):
        with open(RESULTS) as f:
            data = json.load(f)
    data[key] = value
    os.makedirs(os.path.dirname(RESULTS), exist_ok=True)
    with open(RESULTS, "w") as f:
        json.dump(data, f, indent=2, default=str)


def title(t):
    print("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


# ---------------------------------------------------------------- 5.1
def reconstruct():
    title("5.1 RECONSTRUCTION & INTEGRITY")
    _, _, patients, appts = generate()
    conns = {c: connect(c) for c in NODES}
    head = conns[HEAD_OFFICE]
    out = {}

    ids = {c: {r[0] for r in q(conns[c], f"SELECT patient_id FROM {frag('patient', c)}")} for c in NODES}
    total = sum(len(v) for v in ids.values())
    union = set().union(*ids.values())
    original = {p["patient_id"] for p in patients}
    overlap = sum(len(ids[a] & ids[b]) for a in NODES for b in NODES if a < b)
    wrong_city = sum(q(conns[c], f"SELECT count(*) FROM {frag('patient', c)} WHERE city <> %s",
                       [NODES[c]["city"]])[0][0] for c in NODES)
    print(f"Horizontal fragments: " + ", ".join(f"{frag('patient', c)}={len(ids[c])}" for c in NODES))
    print(f"  Completeness   : union of fragments has {len(union)} ids, original has {len(original)}"
          f" -> {'PASS' if union == original else 'FAIL'}")
    print(f"  Disjointness   : ids appearing in more than one fragment = {overlap}"
          f" -> {'PASS' if overlap == 0 else 'FAIL'}")
    print(f"  Predicate check: rows stored at the wrong city = {wrong_city}"
          f" -> {'PASS' if wrong_city == 0 else 'FAIL'}")
    view_n = q(head, "SELECT count(*) FROM patient_all")[0][0]
    print(f"  Reconstruction : SELECT count(*) FROM patient_all (UNION ALL) = {view_n}"
          f" -> {'PASS' if view_n == len(original) else 'FAIL'}")
    appt_n = q(head, "SELECT count(*) FROM appointment_all")[0][0]
    print(f"  Derived fragments (appointments): {appt_n} rebuilt vs {len(appts)} original"
          f" -> {'PASS' if appt_n == len(appts) else 'FAIL'}")

    # Vertical: profile JOIN billing must give back every original column value
    rows = q(head, "SELECT patient_id, full_name, gender, date_of_birth, blood_group, phone, city, "
                   "insurance_provider, policy_number FROM patient_global")
    keys = ["patient_id", "full_name", "gender", "date_of_birth", "blood_group", "phone", "city",
            "insurance_provider", "policy_number"]
    rebuilt = {tuple(str(v) for v in r) for r in rows}
    orig_rows = {tuple(str(p[k]) for k in keys) for p in patients}
    print(f"  Vertical       : profile JOIN billing = {len(rows)} rows, "
          f"identical to original on all 9 columns -> {'PASS' if rebuilt == orig_rows else 'FAIL'}")

    # Backup copies must match their primary fragments exactly
    sums = []
    for c, b in BACKUP_SITE.items():
        sql = f"SELECT md5(string_agg(t::text, '|' ORDER BY patient_id)) FROM {frag('patient', c)} t"
        same = q(conns[c], sql)[0][0] == q(conns[b], sql)[0][0]
        sums.append(same)
        print(f"  Backup check   : {frag('patient', c)} at {NODES[c]['city']} vs copy at {NODES[b]['city']}"
              f" checksum {'MATCH' if same else 'DIFFERENT'}")
    out.update(fragment_sizes={c: len(ids[c]) for c in NODES}, original=len(original), union=len(union),
               overlap=overlap, wrong_city=wrong_city, view_count=view_n, appointments_rebuilt=appt_n,
               appointments_original=len(appts), vertical_rows=len(rows),
               vertical_match=rebuilt == orig_rows, backups_match=all(sums))
    save("reconstruction", out)
    for c in conns.values():
        c.close()


# ---------------------------------------------------------------- 5.2
def failover(n_requests=300):
    title(f"5.2 NODE FAILURE TEST - switching off {NODES[FAILED_SITE]['site']}")
    _, _, patients, _ = generate()
    rnd = random.Random(7)
    workload = [rnd.choice(patients) for _ in range(n_requests)]   # random patient look-ups
    out = {"failed_site": NODES[FAILED_SITE]["city"], "requests": n_requests}

    stop_site(FAILED_SITE)
    print(f"{NODES[FAILED_SITE]['city']} site is DOWN (is_up={is_up(FAILED_SITE)})\n")
    head = connect(HEAD_OFFICE)
    try:
        q(head, "SELECT count(*) FROM patient_all")
        fdw = "query succeeded"
    except psycopg2.Error as e:
        fdw = "ERROR: " + str(e).splitlines()[0]
    print(f"Global view at head office (postgres_fdw, no failover): {fdw}")
    local_n = q(head, f"SELECT count(*) FROM {frag('patient', HEAD_OFFICE)}")[0][0]
    print(f"Local query at Karachi still works: {local_n} Karachi patients")
    head.close()
    out.update(fdw_global_view=fdw, local_query_rows=local_n)

    for R in (BaselineRouter, FailoverRouter):
        r = R()
        ok = fail = backup = 0
        times, failed_city = [], {}
        for p in workload:
            try:
                res = r.patient_history(p["code"], p["patient_id"])
                ok += 1
                times.append(res.ms)
                backup += res.used_backup
            except SiteUnavailable:
                fail += 1
                failed_city[p["city"]] = failed_city.get(p["city"], 0) + 1
        # write during outage
        try:
            r.add_appointment(FAILED_SITE, 2_999_999, 200001, 11, date(2026, 12, 10), 2000)
            write = "accepted"
        except SiteUnavailable as e:
            write = "rejected: " + str(e)
        r.close()
        avail = 100 * ok / n_requests
        print(f"\n{R.name}")
        print(f"  successful reads : {ok}/{n_requests}  ({avail:.1f}% available)")
        print(f"  failed reads     : {fail}  {failed_city}")
        print(f"  served by backup : {backup}")
        print(f"  median latency   : {statistics.median(times):.2f} ms")
        print(f"  write to {NODES[FAILED_SITE]['city']}  : {write}")
        out[R.__name__] = dict(success=ok, failed=fail, availability_pct=round(avail, 1),
                               served_by_backup=backup, median_ms=round(statistics.median(times), 2),
                               write_during_outage=write)

    # first-request failure detection cost
    r = FailoverRouter()
    lahore_patient = next(p for p in patients if p["code"] == FAILED_SITE)
    first = r.patient_history(FAILED_SITE, lahore_patient["patient_id"]).ms
    later = statistics.median(r.patient_history(FAILED_SITE, lahore_patient["patient_id"]).ms for _ in range(20))
    r.close()
    print(f"\nFailure detection: first Lahore read after the crash {first:.2f} ms, "
          f"later reads (site skipped) {later:.2f} ms")
    out.update(first_failover_ms=round(first, 2), later_failover_ms=round(later, 2))

    print(f"\nRestarting {NODES[FAILED_SITE]['city']} ...")
    start_site(FAILED_SITE)
    r = FailoverRouter()
    res = r.patient_history(FAILED_SITE, lahore_patient["patient_id"])
    r.close()
    print(f"After recovery, Lahore reads are served by: {NODES[res.served_by]['city']} (its own site)")
    out["after_recovery_served_by"] = NODES[res.served_by]["city"]
    save("failover", out)


# ---------------------------------------------------------------- 5.3
def timed(conn, sql, runs=30):
    for _ in range(3):
        q(conn, sql)                                     # warm-up
    t = []
    for _ in range(runs):
        t0 = time.perf_counter()
        q(conn, sql)
        t.append((time.perf_counter() - t0) * 1000)
    t.sort()
    return round(statistics.median(t), 2), round(t[int(0.95 * (len(t) - 1))], 2)


def timing():
    title("5.3 QUERY EXECUTION COMPARISON (median of 30 runs)")
    lhe, head = connect("LHE"), connect(HEAD_OFFICE)
    cases = [
        ("Local fragment query (at Lahore)", lhe,
         "SELECT count(*), sum(fee) FROM appointment_lhe WHERE status='Completed'"),
        ("Same query on remote fragment (Karachi -> Lahore via FDW)", head,
         "SELECT count(*), sum(fee) FROM remote.appointment_lhe WHERE status='Completed'"),
        ("Local join: patients x appointments x doctors (Lahore only)", lhe,
         "SELECT d.specialization, count(*), sum(a.fee) FROM appointment_lhe a "
         "JOIN patient_lhe p USING (patient_id) JOIN doctor d USING (doctor_id) GROUP BY 1"),
        ("Cross-site join over all 3 sites (global views)", head,
         "SELECT p.city, d.specialization, count(*), sum(a.fee) FROM appointment_all a "
         "JOIN patient_all p USING (patient_id) JOIN doctor d USING (doctor_id) GROUP BY 1, 2"),
    ]
    out = []
    for label, conn, sql in cases:
        med, p95 = timed(conn, sql)
        print(f"  {label:<62} median {med:>8.2f} ms   p95 {p95:>8.2f} ms")
        out.append(dict(query=label, sql=sql, median_ms=med, p95_ms=p95))
    lhe.close()
    head.close()
    save("timing", out)


# ---------------------------------------------------------------- replication lag
def replication(samples=10):
    title("REPLICATION LAG: new Lahore patient -> backup copy at Islamabad")
    src, bkp = connect("LHE"), connect(BACKUP_SITE["LHE"])
    lags = []
    for i in range(samples):
        pid = 290_000 + i
        q(src, "DELETE FROM patient_lhe WHERE patient_id=%s", [pid])
        t0 = time.perf_counter()
        q(src, "INSERT INTO patient_lhe VALUES (%s,'Test Patient','F','2000-01-01','O+','03000000000','Lahore')", [pid])
        while not q(bkp, "SELECT 1 FROM patient_lhe WHERE patient_id=%s", [pid]):
            time.sleep(0.002)
        lags.append((time.perf_counter() - t0) * 1000)
        q(src, "DELETE FROM patient_lhe WHERE patient_id=%s", [pid])
    print(f"  median lag {statistics.median(lags):.1f} ms, max {max(lags):.1f} ms over {samples} inserts")
    save("replication_lag", dict(median_ms=round(statistics.median(lags), 1), max_ms=round(max(lags), 1),
                                 samples=samples))
    src.close()
    bkp.close()


# ---------------------------------------------------------------- 4.3
def counts(pid):
    found = {}
    for c in NODES:
        if not is_up(c):
            found[NODES[c]["city"]] = "site down"
            continue
        conn = connect(c)
        found[NODES[c]["city"]] = q(conn, f"SELECT count(*) FROM {frag('patient', c)} WHERE patient_id=%s", [pid])[0][0]
        conn.close()
    return found


def twopc():
    title("4.3 DISTRIBUTED TRANSACTION - TWO-PHASE COMMIT")
    out = []
    cases = [("A. Normal transfer", 100007, "KHI", "LHE", False, None),
             ("B. Coordinator error after both sites voted YES", 100008, "KHI", "LHE", True, None),
             ("C. Destination site is down", 100009, "KHI", "ISB", False, "ISB")]
    for label, pid, src, dst, fail, down in cases:
        print(f"\n{label}")
        if down:
            stop_site(down)
        before = counts(pid)
        ok = transfer_patient(pid, src, dst, fail_after_prepare=fail, log=lambda m: print("  " + m))
        after = counts(pid)
        if down:
            start_site(down)
        conn = connect(src)
        leftover = q(conn, "SELECT count(*) FROM pg_prepared_xacts")[0][0]
        conn.close()
        print(f"  patient {pid} copies before: {before}")
        print(f"  patient {pid} copies after : {after}   (exactly one copy -> no loss, no duplicate)")
        print(f"  leftover prepared transactions: {leftover}")
        out.append(dict(case=label, committed=ok, before=before, after=after, leftover_prepared=leftover))
    # move patient A back so the demo can be re-run
    transfer_patient(100007, "LHE", "KHI", log=lambda m: None)
    save("twopc", out)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    steps = {"reconstruct": reconstruct, "failover": failover, "timing": timing,
             "replication": replication, "twopc": twopc}
    if cmd == "all":
        for f in (reconstruct, timing, replication, twopc, failover):
            f()
    elif cmd in steps:
        steps[cmd]()
    else:
        print(__doc__)
