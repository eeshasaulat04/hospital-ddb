#!/usr/bin/env bash
# Run the 3 sites as local PostgreSQL servers (no Docker). Linux/macOS, run as a normal user.
#   bash scripts/local_cluster.sh init        # create + start all 3 nodes
#   bash scripts/local_cluster.sh stop-node LHE / start-node LHE
#   bash scripts/local_cluster.sh stop | start | destroy
# Then: export DDB_MODE=local
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$HERE/.pgdata"
PG_BIN="${PG_BIN:-$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1)}"
[ -x "$PG_BIN/pg_ctl" ] || PG_BIN="$(dirname "$(command -v pg_ctl)")"
declare -A PORT=( [KHI]=5433 [LHE]=5434 [ISB]=5435 )

start_node() { "$PG_BIN/pg_ctl" -D "$DATA/$1" -l "$DATA/$1.log" -w start >/dev/null; }
stop_node()  { "$PG_BIN/pg_ctl" -D "$DATA/$1" -m fast -w stop >/dev/null || true; }

case "$1" in
  init)
    mkdir -p "$DATA"
    for n in KHI LHE ISB; do
      "$PG_BIN/initdb" -D "$DATA/$n" -U postgres --auth=trust >/dev/null
      cat >> "$DATA/$n/postgresql.conf" <<EOF
port = ${PORT[$n]}
listen_addresses = 'localhost'
unix_socket_directories = '/tmp'
wal_level = logical
max_prepared_transactions = 20
EOF
      start_node $n
      "$PG_BIN/createdb" -h localhost -p ${PORT[$n]} -U postgres hospital
      echo "node $n up on port ${PORT[$n]}"
    done ;;
  start)      for n in KHI LHE ISB; do start_node $n; done ;;
  stop)       for n in KHI LHE ISB; do stop_node $n; done ;;
  start-node) start_node "$2" ;;
  stop-node)  stop_node "$2" ;;
  destroy)    for n in KHI LHE ISB; do stop_node $n; done; rm -rf "$DATA" ;;
  *) echo "usage: $0 init|start|stop|start-node CODE|stop-node CODE|destroy"; exit 1 ;;
esac
