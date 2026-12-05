"""Query routers. This file holds the project's main contribution.

BaselineRouter  - how the base paper's design behaves: every city fragment lives at exactly one
                  site, so if that site is down the city's records cannot be read.
FailoverRouter  - OUR FIX: tries the city's own site first, then the neighbour site that holds
                  its backup copy. Down sites are skipped for a short cooldown so later queries
                  do not wait for another timeout.

Both give location transparency: the caller asks for a patient or a city, never for a server.
"""
import time
import psycopg2
from config import NODES, BACKUP_SITE, DOWN_COOLDOWN, conn_params, frag


class SiteUnavailable(Exception):
    pass


class Result:
    def __init__(self, rows, served_by, primary, ms):
        self.rows, self.served_by, self.primary, self.ms = rows, served_by, primary, ms

    @property
    def used_backup(self):
        return self.served_by != self.primary


class BaselineRouter:
    name = "Baseline (one copy per fragment)"

    def __init__(self):
        self.pool = {}          # site code -> open connection
        self.down_until = {}    # site code -> time until which we skip it

    # ---------- connections ----------
    def _conn(self, code):
        c = self.pool.get(code)
        if c is None or c.closed:
            c = psycopg2.connect(**conn_params(code))
            c.autocommit = True
            self.pool[code] = c
        return c

    def _run(self, code, sql, params=None):
        try:
            with self._conn(code).cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall() if cur.description else []
        except psycopg2.OperationalError:
            old = self.pool.pop(code, None)
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
            raise

    def candidates(self, city_code):
        return [city_code]

    # ---------- core routing ----------
    def query_city(self, city_code, sql, params=None):
        """Run SQL against one city's fragments. Use {patient} and {appointment} in the SQL;
        they are replaced with that city's fragment table names."""
        sql = sql.format(patient=frag("patient", city_code), appointment=frag("appointment", city_code))
        t0 = time.perf_counter()
        last_error = None
        for site in self.candidates(city_code):
            if self.down_until.get(site, 0) > time.time():
                continue
            try:
                rows = self._run(site, sql, params)
                return Result(rows, site, city_code, (time.perf_counter() - t0) * 1000)
            except psycopg2.OperationalError as e:
                self.down_until[site] = time.time() + DOWN_COOLDOWN
                last_error = e
        raise SiteUnavailable(f"No reachable copy of {NODES[city_code]['city']} data "
                              f"({str(last_error).splitlines()[0] if last_error else 'site marked down'})")

    # ---------- location-transparent operations ----------
    def city_summary(self, city_code):
        return self.query_city(city_code, """
            SELECT count(DISTINCT p.patient_id), count(a.appointment_id), COALESCE(sum(a.fee),0)
            FROM {patient} p LEFT JOIN {appointment} a USING (patient_id)""")

    def find_patient(self, patient_id):
        """User gives only a patient ID; the router finds which site has the record."""
        for city in NODES:
            try:
                r = self.query_city(city, "SELECT patient_id, full_name, gender, city FROM {patient} "
                                          "WHERE patient_id = %s", [patient_id])
            except SiteUnavailable:
                continue
            if r.rows:
                return r
        return None

    def patient_history(self, city_code, patient_id):
        """Profile + appointments + doctor names. The doctor catalog is replicated at every site,
        so this join also works on a backup site."""
        return self.query_city(city_code, """
            SELECT p.full_name, a.appointment_date, d.full_name, d.specialization, a.status, a.fee
            FROM {patient} p JOIN {appointment} a USING (patient_id) JOIN doctor d USING (doctor_id)
            WHERE p.patient_id = %s ORDER BY a.appointment_date""", [patient_id])

    def add_appointment(self, city_code, appointment_id, patient_id, doctor_id, appt_date, fee):
        """Writes go ONLY to the city's own (primary) site. During an outage the city's data is
        read-only, so the two copies can never disagree (consistency over availability for writes)."""
        site = city_code
        if self.down_until.get(site, 0) > time.time():
            raise SiteUnavailable(f"{NODES[site]['city']} site is down: its records are read-only until it recovers")
        try:
            self._run(site, f"INSERT INTO {frag('appointment', city_code)} "
                            "(appointment_id, patient_id, doctor_id, appointment_date, status, fee) "
                            "VALUES (%s,%s,%s,%s,'Booked',%s)",
                      [appointment_id, patient_id, doctor_id, appt_date, fee])
        except psycopg2.OperationalError:
            self.down_until[site] = time.time() + DOWN_COOLDOWN
            raise SiteUnavailable(f"{NODES[site]['city']} site is down: its records are read-only until it recovers")

    def reset_health(self):
        self.down_until.clear()

    def close(self):
        for c in self.pool.values():
            try:
                c.close()
            except Exception:
                pass
        self.pool.clear()


class FailoverRouter(BaselineRouter):
    name = "Proposed (neighbour backup + failover)"

    def candidates(self, city_code):
        return [city_code, BACKUP_SITE[city_code]]   # own site first, then the neighbour backup
