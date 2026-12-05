"""Builds the whole distributed database from scratch. Safe to run again (it resets everything).

    python setup_cluster.py

Steps: reset -> create tables per site -> load catalog -> replication (catalog + neighbour backups)
-> load fragments -> postgres_fdw global views at head office -> wait for replicas to catch up.
"""
import os, time
import psycopg2
from config import NODES, HEAD_OFFICE, BACKUP_SITE, conn_params, internal_conninfo, fdw_options, frag
from schema import site_ddl, GLOBAL_SCHEMA
from data_gen import generate

SQL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql")
saved = {"replication_setup.sql": [], "fdw_setup.sql": []}


def connect(code):
    c = psycopg2.connect(**conn_params(code))
    c.autocommit = True
    return c


def run(conn, sql, save_as=None, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall() if cur.description else None
    if save_as:
        saved[save_as].append(sql.strip() + ";")
    return rows


def insert_rows(conn, table, cols, rows, batch=500):
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        one = "(" + ",".join(["%s"] * len(cols)) + ")"
        sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES " + ",".join([one] * len(chunk))
        run(conn, sql, params=[v for r in chunk for v in r])


def count(conn, table):
    return run(conn, f"SELECT count(*) FROM {table}")[0][0]


def wait_for(conn, table, expected, label, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if count(conn, table) == expected:
            print(f"   synced  {label:<38} {expected} rows")
            return
        time.sleep(0.3)
    raise RuntimeError(f"Replication did not finish for {label}")


def reset(conns):
    print("1. Resetting all sites")
    for code, c in conns.items():
        for (sub,) in run(c, "SELECT subname FROM pg_subscription"):
            run(c, f"DROP SUBSCRIPTION {sub}")
    for code, c in conns.items():
        for (pub,) in run(c, "SELECT pubname FROM pg_publication"):
            run(c, f"DROP PUBLICATION {pub}")
        for (slot,) in run(c, "SELECT slot_name FROM pg_replication_slots WHERE NOT active"):
            run(c, "SELECT pg_drop_replication_slot(%s)", params=[slot])
        for (gid,) in run(c, "SELECT gid FROM pg_prepared_xacts"):
            run(c, f"ROLLBACK PREPARED '{gid}'")
        run(c, "DROP SCHEMA IF EXISTS remote CASCADE")
        run(c, "DROP SCHEMA public CASCADE")
        run(c, "CREATE SCHEMA public")


def main():
    conns = {code: connect(code) for code in NODES}
    reset(conns)
    os.makedirs(SQL_DIR, exist_ok=True)
    with open(os.path.join(SQL_DIR, "global_schema.sql"), "w") as f:
        f.write(GLOBAL_SCHEMA)

    print("2. Creating tables at each site (allocation)")
    for code, c in conns.items():
        ddl = site_ddl(code)
        run(c, ddl)
        with open(os.path.join(SQL_DIR, f"site_{code.lower()}.sql"), "w") as f:
            f.write(ddl)
        print(f"   {NODES[code]['site']}")

    branches, doctors, patients, appts = generate()
    head = conns[HEAD_OFFICE]
    print("3. Loading replicated catalog at head office (master copy)")
    insert_rows(head, "branch", ["branch_id", "branch_name", "city"], branches)
    insert_rows(head, "doctor", ["doctor_id", "full_name", "specialization", "branch_id"], doctors)

    print("4. Setting up replication")
    run(head, "CREATE PUBLICATION pub_catalog FOR TABLE branch, doctor", "replication_setup.sql")
    for code, c in conns.items():
        run(c, f"CREATE PUBLICATION pub_{code.lower()}_fragments FOR TABLE "
               f"{frag('patient', code)}, {frag('appointment', code)}", "replication_setup.sql")
    for code, c in conns.items():
        if code != HEAD_OFFICE:   # full replication of the catalog: read-only copies
            run(c, f"CREATE SUBSCRIPTION sub_catalog_{code.lower()} CONNECTION '{internal_conninfo(HEAD_OFFICE)}' "
                   f"PUBLICATION pub_catalog", "replication_setup.sql")
    for code, bkp in BACKUP_SITE.items():   # our fix: one neighbour backup per fragment
        run(conns[bkp], f"CREATE SUBSCRIPTION sub_backup_{code.lower()}_at_{bkp.lower()} "
                        f"CONNECTION '{internal_conninfo(code)}' PUBLICATION pub_{code.lower()}_fragments",
            "replication_setup.sql")
        print(f"   {NODES[code]['city']} fragments -> backup copy at {NODES[bkp]['city']}")
    for code, c in conns.items():
        if code != HEAD_OFFICE:
            wait_for(c, "doctor", len(doctors), f"doctor catalog at {NODES[code]['city']}")

    print("5. Loading horizontal fragments at their own sites")
    pcols = ["patient_id", "full_name", "gender", "date_of_birth", "blood_group", "phone", "city"]
    acols = ["appointment_id", "patient_id", "doctor_id", "appointment_date", "status", "fee"]
    for code, c in conns.items():
        ps = [[p[k] for k in pcols] for p in patients if p["code"] == code]
        as_ = [[a[k] for k in acols] for a in appts if a["code"] == code]
        insert_rows(c, frag("patient", code), pcols, ps)
        insert_rows(c, frag("appointment", code), acols, as_)
        print(f"   {NODES[code]['city']:<10} {len(ps)} patients, {len(as_)} appointments")
    print("   Vertical fragment patient_billing -> head office")
    insert_rows(head, "patient_billing", ["patient_id", "insurance_provider", "policy_number"],
                [[p["patient_id"], p["insurance_provider"], p["policy_number"]] for p in patients])

    print("6. Location transparency at head office (postgres_fdw + global views)")
    run(head, "CREATE EXTENSION IF NOT EXISTS postgres_fdw", "fdw_setup.sql")
    run(head, "CREATE SCHEMA remote", "fdw_setup.sql")
    for code in NODES:
        if code == HEAD_OFFICE:
            continue
        host, port = fdw_options(code)
        srv = f"srv_{code.lower()}"
        run(head, f"CREATE SERVER {srv} FOREIGN DATA WRAPPER postgres_fdw "
                  f"OPTIONS (host '{host}', port '{port}', dbname 'hospital', connect_timeout '2')", "fdw_setup.sql")
        run(head, f"CREATE USER MAPPING FOR CURRENT_USER SERVER {srv} "
                  f"OPTIONS (user '{conn_params(code)['user']}', password '{conn_params(code)['password']}')",
            "fdw_setup.sql")
        run(head, f"IMPORT FOREIGN SCHEMA public LIMIT TO ({frag('patient', code)}, {frag('appointment', code)}) "
                  f"FROM SERVER {srv} INTO remote", "fdw_setup.sql")
    run(head, """CREATE VIEW patient_all AS
        SELECT * FROM patient_khi
        UNION ALL SELECT * FROM remote.patient_lhe
        UNION ALL SELECT * FROM remote.patient_isb""", "fdw_setup.sql")
    run(head, """CREATE VIEW appointment_all AS
        SELECT * FROM appointment_khi
        UNION ALL SELECT * FROM remote.appointment_lhe
        UNION ALL SELECT * FROM remote.appointment_isb""", "fdw_setup.sql")
    run(head, """CREATE VIEW patient_global AS
        SELECT p.*, b.insurance_provider, b.policy_number
        FROM patient_all p JOIN patient_billing b USING (patient_id)""", "fdw_setup.sql")

    print("7. Waiting for neighbour backups to catch up")
    for code, bkp in BACKUP_SITE.items():
        n_p = sum(1 for p in patients if p["code"] == code)
        n_a = sum(1 for a in appts if a["code"] == code)
        wait_for(conns[bkp], frag("patient", code), n_p, f"{frag('patient', code)} @ {NODES[bkp]['city']}")
        wait_for(conns[bkp], frag("appointment", code), n_a, f"{frag('appointment', code)} @ {NODES[bkp]['city']}")

    for name, stmts in saved.items():
        with open(os.path.join(SQL_DIR, name), "w") as f:
            f.write("\n\n".join(stmts) + "\n")
    for c in conns.values():
        c.close()
    print(f"\nDone. {len(patients)} patients, {len(appts)} appointments across {len(NODES)} sites.")


if __name__ == "__main__":
    main()
