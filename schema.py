"""DDL for every site. setup_cluster.py runs it and also saves it under sql/ for the report appendix."""
from config import NODES, HEAD_OFFICE, BACKUP_SITE, frag

# ---------- Replicated catalog (master at head office, read-only copies elsewhere) ----------
CATALOG_DDL = """
CREATE TABLE IF NOT EXISTS branch (
    branch_id    INT PRIMARY KEY,
    branch_name  VARCHAR(80) NOT NULL,
    city         VARCHAR(30) NOT NULL
);
CREATE TABLE IF NOT EXISTS doctor (
    doctor_id      INT PRIMARY KEY,
    full_name      VARCHAR(80) NOT NULL,
    specialization VARCHAR(40) NOT NULL,
    branch_id      INT NOT NULL REFERENCES branch(branch_id)
);
"""

# ---------- Vertical fragment: billing columns of PATIENT, kept only at head office ----------
BILLING_DDL = """
CREATE TABLE IF NOT EXISTS patient_billing (
    patient_id         INT PRIMARY KEY,
    insurance_provider VARCHAR(40),
    policy_number      VARCHAR(20)
);
"""


def fragment_ddl(code, primary=True):
    """Horizontal fragments for one city.

    primary=True  -> the city's own site: CHECK on the selection predicate + foreign keys.
    primary=False -> backup copy at the neighbour site: same columns and keys, no FKs
                     (rows arrive through replication, already validated at the primary).
    """
    city = NODES[code]["city"]
    p, a = frag("patient", code), frag("appointment", code)
    check = f"CHECK (city = '{city}')" if primary else ""
    fk_pat = f"REFERENCES {p}(patient_id) ON DELETE CASCADE" if primary else ""
    fk_doc = "REFERENCES doctor(doctor_id)" if primary else ""
    return f"""
-- {'PRIMARY' if primary else 'BACKUP'} fragments for {city}
CREATE TABLE IF NOT EXISTS {p} (
    patient_id    INT PRIMARY KEY,
    full_name     VARCHAR(80) NOT NULL,
    gender        CHAR(1) NOT NULL CHECK (gender IN ('M','F')),
    date_of_birth DATE NOT NULL,
    blood_group   VARCHAR(3),
    phone         VARCHAR(15),
    city          VARCHAR(30) NOT NULL {check}
);
CREATE TABLE IF NOT EXISTS {a} (
    appointment_id   INT PRIMARY KEY,
    patient_id       INT NOT NULL {fk_pat},
    doctor_id        INT NOT NULL {fk_doc},
    appointment_date DATE NOT NULL,
    status           VARCHAR(12) NOT NULL CHECK (status IN ('Booked','Completed','Cancelled')),
    fee              NUMERIC(8,2) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_{a}_patient ON {a}(patient_id);
"""


def site_ddl(code):
    """Everything one site stores (see the allocation matrix in the report)."""
    parts = [f"-- ===== {NODES[code]['site']} =====", CATALOG_DDL, fragment_ddl(code, primary=True)]
    backed_up = [c for c, b in BACKUP_SITE.items() if b == code]   # whose backup lives here
    for c in backed_up:
        parts.append(fragment_ddl(c, primary=False))
    if code == HEAD_OFFICE:
        parts.append(BILLING_DDL)
    return "\n".join(parts)


GLOBAL_SCHEMA = """
-- Global (un-distributed) schema in 3NF, before fragmentation
CREATE TABLE branch (
    branch_id    INT PRIMARY KEY,
    branch_name  VARCHAR(80) NOT NULL,
    city         VARCHAR(30) NOT NULL
);
CREATE TABLE doctor (
    doctor_id      INT PRIMARY KEY,
    full_name      VARCHAR(80) NOT NULL,
    specialization VARCHAR(40) NOT NULL,
    branch_id      INT NOT NULL REFERENCES branch(branch_id)
);
CREATE TABLE patient (
    patient_id         INT PRIMARY KEY,
    full_name          VARCHAR(80) NOT NULL,
    gender             CHAR(1) NOT NULL,
    date_of_birth      DATE NOT NULL,
    blood_group        VARCHAR(3),
    phone              VARCHAR(15),
    city               VARCHAR(30) NOT NULL,
    insurance_provider VARCHAR(40),
    policy_number      VARCHAR(20)
);
CREATE TABLE appointment (
    appointment_id   INT PRIMARY KEY,
    patient_id       INT NOT NULL REFERENCES patient(patient_id),
    doctor_id        INT NOT NULL REFERENCES doctor(doctor_id),
    appointment_date DATE NOT NULL,
    status           VARCHAR(12) NOT NULL,
    fee              NUMERIC(8,2) NOT NULL
);
"""
