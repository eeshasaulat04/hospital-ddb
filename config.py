"""Cluster configuration: the three hospital sites and where each fragment lives.

Set DDB_MODE=docker (default) when the nodes run with docker compose,
or DDB_MODE=local when they run as local PostgreSQL servers (scripts/local_cluster.sh).
"""
import os

MODE = os.getenv("DDB_MODE", "docker")

# Set by docker-compose for the app container: reach the nodes by container name.
IN_DOCKER = os.getenv("DDB_IN_DOCKER") == "1"

DB_NAME = "hospital"
DB_USER = os.getenv("DDB_USER", "postgres")
DB_PASSWORD = os.getenv("DDB_PASSWORD", "postgres")

# code -> site details. "port" is the port your laptop uses to reach the node.
NODES = {
    "KHI": {"city": "Karachi",   "site": "Site 1 - Karachi (Head Office)", "port": 5433, "container": "node_khi"},
    "LHE": {"city": "Lahore",    "site": "Site 2 - Lahore Branch",         "port": 5434, "container": "node_lhe"},
    "ISB": {"city": "Islamabad", "site": "Site 3 - Islamabad Branch",      "port": 5435, "container": "node_isb"},
}

HEAD_OFFICE = "KHI"

# OUR GAP FIX: each city's fragment gets ONE backup copy at a neighbouring site (a ring).
#   Karachi's data -> backed up at Lahore
#   Lahore's data  -> backed up at Islamabad
#   Islamabad's data -> backed up at Karachi
BACKUP_SITE = {"KHI": "LHE", "LHE": "ISB", "ISB": "KHI"}

# Seconds to wait before deciding a site is unreachable.
CONNECT_TIMEOUT = int(os.getenv("DDB_CONNECT_TIMEOUT", "2"))

# After a site fails, skip it for this many seconds instead of re-trying every query.
DOWN_COOLDOWN = 10


def conn_params(code):
    """Connection settings used by Python (from your laptop, or from the app container)."""
    if IN_DOCKER:
        host, port = NODES[code]["container"], 5432
    else:
        host, port = "localhost", NODES[code]["port"]
    return dict(host=host, port=port, dbname=DB_NAME,
                user=DB_USER, password=DB_PASSWORD, connect_timeout=CONNECT_TIMEOUT)


def internal_conninfo(code):
    """Connection string one node uses to reach another node (replication / FDW)."""
    if MODE == "docker":
        host, port = NODES[code]["container"], 5432
    else:
        host, port = "localhost", NODES[code]["port"]
    return f"host={host} port={port} dbname={DB_NAME} user={DB_USER} password={DB_PASSWORD}"


def fdw_options(code):
    if MODE == "docker":
        return NODES[code]["container"], 5432
    return "localhost", NODES[code]["port"]


def frag(table, code):
    """Fragment table name, e.g. frag('patient', 'LHE') -> 'patient_lhe'."""
    return f"{table}_{code.lower()}"
