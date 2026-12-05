"""Two-Phase Commit (2PC): move a patient's records from one city's site to another.

The move touches two sites: INSERT at the destination and DELETE at the source.
Either both happen or neither does.

Phase 1 (prepare / vote): each site does its part and runs PREPARE TRANSACTION.
                          A prepared transaction is saved to disk but not yet visible.
Phase 2 (decide):         all voted YES -> COMMIT PREPARED everywhere.
                          any failure   -> ROLLBACK (PREPARED) everywhere.
Needs max_prepared_transactions > 0 on every node (set in docker-compose.yml).
"""
import uuid
import psycopg2
from config import NODES, conn_params, frag

PCOLS = "patient_id, full_name, gender, date_of_birth, blood_group, phone"
ACOLS = "appointment_id, patient_id, doctor_id, appointment_date, status, fee"


def _connect(code):
    c = psycopg2.connect(**conn_params(code))
    c.autocommit = True        # we send BEGIN / PREPARE / COMMIT PREPARED ourselves
    return c


def _exec(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else None


def transfer_patient(patient_id, src, dst, fail_after_prepare=False, log=print):
    """Returns True if committed, False if aborted. fail_after_prepare=True simulates the
    coordinator hitting an error after both sites have voted, to show the global rollback."""
    gid = f"transfer_{patient_id}_{uuid.uuid4().hex[:6]}"
    conns, prepared = {}, []
    log(f"[2PC] Transfer patient {patient_id}: {NODES[src]['city']} -> {NODES[dst]['city']}  (gid={gid})")
    try:
        # ---------- PHASE 1: PREPARE ----------
        for code in (src, dst):
            conns[code] = _connect(code)
        s, d = conns[src], conns[dst]

        _exec(s, "BEGIN")
        prow = _exec(s, f"SELECT {PCOLS} FROM {frag('patient', src)} WHERE patient_id=%s FOR UPDATE", [patient_id])
        if not prow:
            raise ValueError(f"patient {patient_id} not found at {NODES[src]['city']}")
        arows = _exec(s, f"SELECT {ACOLS} FROM {frag('appointment', src)} WHERE patient_id=%s", [patient_id])
        _exec(s, f"DELETE FROM {frag('appointment', src)} WHERE patient_id=%s", [patient_id])
        _exec(s, f"DELETE FROM {frag('patient', src)} WHERE patient_id=%s", [patient_id])
        _exec(s, f"PREPARE TRANSACTION '{gid}'")
        prepared.append(src)
        log(f"  phase 1: {NODES[src]['city']:<10} deleted 1 patient + {len(arows)} appointments -> PREPARED (vote YES)")

        _exec(d, "BEGIN")
        _exec(d, f"INSERT INTO {frag('patient', dst)} ({PCOLS}, city) VALUES (%s,%s,%s,%s,%s,%s,%s)",
              list(prow[0]) + [NODES[dst]["city"]])
        for r in arows:
            _exec(d, f"INSERT INTO {frag('appointment', dst)} ({ACOLS}) VALUES (%s,%s,%s,%s,%s,%s)", list(r))
        _exec(d, f"PREPARE TRANSACTION '{gid}'")
        prepared.append(dst)
        log(f"  phase 1: {NODES[dst]['city']:<10} inserted 1 patient + {len(arows)} appointments -> PREPARED (vote YES)")

        if fail_after_prepare:
            raise RuntimeError("simulated coordinator error after both votes")

        # ---------- PHASE 2: COMMIT ----------
        for code in (src, dst):
            _exec(conns[code], f"COMMIT PREPARED '{gid}'")
        log("  phase 2: all sites voted YES -> COMMIT PREPARED on both sites")
        return True

    except (psycopg2.Error, ValueError, RuntimeError) as e:
        log(f"  failure: {str(e).splitlines()[0]}")
        for code, c in conns.items():
            try:
                if code in prepared:
                    _exec(c, f"ROLLBACK PREPARED '{gid}'")
                else:
                    _exec(c, "ROLLBACK")
            except psycopg2.Error:
                pass
        log(f"  phase 2: GLOBAL ABORT -> rolled back at {', '.join(NODES[c]['city'] for c in conns) or 'no site'}")
        return False
    finally:
        for c in conns.values():
            try:
                c.close()
            except Exception:
                pass
