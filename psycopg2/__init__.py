"""Small built-in PostgreSQL driver with the same interface as psycopg2.

The project ships this so it needs no `pip install`: it runs on a plain Python image,
even where downloads from pypi.org are slow or blocked. It speaks the PostgreSQL
wire protocol directly (simple queries; trust, password or md5 login) and supports
what this project uses: connect, cursor, execute, fetchall/fetchone, commit,
rollback, autocommit, and the OperationalError / IntegrityError / DatabaseError
exceptions.
"""
import socket, struct, hashlib, datetime, decimal

class Error(Exception):
    pass
class OperationalError(Error):
    pass
class DatabaseError(Error):
    pass
class IntegrityError(DatabaseError):
    pass

def _quote(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float, decimal.Decimal)):
        return str(v)
    if isinstance(v, (datetime.date, datetime.datetime)):
        return "'" + v.isoformat() + "'"
    return "'" + str(v).replace("'", "''") + "'"

def _interp(sql, params):
    if not params:
        return sql
    parts = sql.split("%s")
    if len(parts) - 1 != len(params):
        raise ValueError("param count mismatch")
    out = parts[0]
    for p, rest in zip(params, parts[1:]):
        out += _quote(p) + rest
    return out

class Connection:
    def __init__(self, host, port, dbname, user, password, connect_timeout):
        try:
            self.s = socket.create_connection((host, int(port)), timeout=connect_timeout)
        except OSError as e:
            raise OperationalError(f'connection to server at "{host}", port {port} failed: {e}')
        self.s.settimeout(30)
        self.autocommit = False
        self._in_tx = False
        self.closed = 0
        body = struct.pack("!I", 196608)
        for k, v in (("user", user), ("database", dbname)):
            body += k.encode() + b"\0" + v.encode() + b"\0"
        body += b"\0"
        self.s.sendall(struct.pack("!I", len(body) + 4) + body)
        while True:
            t, payload = self._read()
            if t == b"R":
                code = struct.unpack("!I", payload[:4])[0]
                if code == 3:
                    self._send(b"p", password.encode() + b"\0")
                elif code == 5:
                    salt = payload[4:8]
                    inner = hashlib.md5(password.encode() + user.encode()).hexdigest()
                    outer = "md5" + hashlib.md5(inner.encode() + salt).hexdigest()
                    self._send(b"p", outer.encode() + b"\0")
                elif code != 0:
                    raise OperationalError(f"login method {code} not supported (the nodes use trust login)")
            elif t == b"E":
                raise OperationalError(self._err(payload))
            elif t == b"Z":
                break

    def _recvn(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise OperationalError("server closed the connection unexpectedly")
            buf += chunk
        return buf

    def _read(self):
        t = self._recvn(1)
        ln = struct.unpack("!I", self._recvn(4))[0]
        return t, self._recvn(ln - 4)

    def _send(self, t, payload):
        self.s.sendall(t + struct.pack("!I", len(payload) + 4) + payload)

    @staticmethod
    def _err(payload):
        fields = {}
        for f in payload.split(b"\0"):
            if f:
                fields[chr(f[0])] = f[1:].decode(errors="replace")
        return fields.get("M", "error"), fields.get("C", "")

    def _simple(self, sql):
        try:
            self._send(b"Q", sql.encode() + b"\0")
        except OSError as e:
            raise OperationalError(str(e))
        rows, desc, err, status = [], None, None, None
        while True:
            t, p = self._read()
            if t == b"T":
                n = struct.unpack("!H", p[:2])[0]
                pos, desc = 2, []
                for _ in range(n):
                    end = p.index(b"\0", pos)
                    name = p[pos:end].decode()
                    oid = struct.unpack("!I", p[end + 7:end + 11])[0]
                    pos = end + 1 + 18
                    desc.append((name, oid))
            elif t == b"D":
                n = struct.unpack("!H", p[:2])[0]
                pos, row = 2, []
                for _ in range(n):
                    ln = struct.unpack("!i", p[pos:pos + 4])[0]
                    pos += 4
                    if ln == -1:
                        row.append(None)
                    else:
                        row.append(p[pos:pos + ln].decode())
                        pos += ln
                rows.append(tuple(row))
            elif t == b"C":
                status = p.rstrip(b"\0").decode()
            elif t == b"E":
                err = self._err(p)
            elif t == b"Z":
                break
        if err:
            msg, code = err
            if code.startswith("23"):
                raise IntegrityError(msg)
            if code.startswith("08") or code.startswith("57P"):
                raise OperationalError(msg)
            raise DatabaseError(msg)
        return desc, rows, status

    def cursor(self):
        return Cursor(self)

    def commit(self):
        if self._in_tx:
            self._in_tx = False
            self._simple("COMMIT")

    def rollback(self):
        if self._in_tx:
            self._in_tx = False
            self._simple("ROLLBACK")

    def close(self):
        if not self.closed:
            try:
                self._send(b"X", b"")
                self.s.close()
            except OSError:
                pass
            self.closed = 1

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is None:
            self.commit()
        else:
            self.rollback()

def _conv(v):
    if v is None:
        return None
    try:
        if v.lstrip("-").isdigit():
            return int(v)
        if v.count(".") == 1 and v.replace(".", "").lstrip("-").isdigit():
            return decimal.Decimal(v)
    except Exception:
        pass
    return v

class Cursor:
    def __init__(self, conn):
        self.conn, self._rows, self.description, self.rowcount = conn, [], None, -1

    def mogrify(self, sql, params=None):
        return _interp(sql, params).encode()

    def execute(self, sql, params=None):
        sql = _interp(sql, params)
        head = sql.strip().split(None, 1)[0].upper() if sql.strip() else ""
        if not self.conn.autocommit and not self.conn._in_tx:
            self.conn._simple("BEGIN")
            self.conn._in_tx = True
        desc, rows, status = self.conn._simple(sql)
        self.description = desc
        oids = [d[1] for d in desc] if desc else []
        self._rows = [tuple(_conv(x) if o in (20, 21, 23, 1700) else x for x, o in zip(r, oids)) for r in rows]
        self.description = [(d[0],) for d in desc] if desc else None
        try:
            self.rowcount = int(status.split()[-1])
        except Exception:
            self.rowcount = len(rows)

    def fetchall(self):
        r, self._rows = self._rows, []
        return r

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

def connect(host="localhost", port=5432, dbname="postgres", user="postgres",
            password="", connect_timeout=10, **kw):
    return Connection(host, port, dbname, user, password, connect_timeout)
