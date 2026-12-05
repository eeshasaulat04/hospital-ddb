"""Start / stop one site, to simulate a site failure.

Inside the app container we talk to Docker through its socket (/var/run/docker.sock),
using only the Python standard library. From a laptop we use the docker command.
"""
import http.client, os, socket, subprocess, time
import psycopg2
from config import MODE, IN_DOCKER, NODES, conn_params

HERE = os.path.dirname(os.path.abspath(__file__))
DOCKER_SOCK = "/var/run/docker.sock"


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=30)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(30)
        self.sock.connect(self._path)


def _docker_api(action, container):
    conn = _UnixHTTPConnection(DOCKER_SOCK)
    conn.request("POST", f"/containers/{container}/{action}?t=2")
    resp = conn.getresponse()
    resp.read()
    conn.close()
    if resp.status not in (204, 304):   # 304 = already in that state
        raise RuntimeError(f"Docker could not {action} {container} (HTTP {resp.status})")


def _run(action, code):
    if IN_DOCKER:
        _docker_api(action, NODES[code]["container"])
    elif MODE == "docker":
        subprocess.run(["docker", action, NODES[code]["container"]], check=True, capture_output=True)
    else:
        subprocess.run(["bash", os.path.join(HERE, "scripts", "local_cluster.sh"), f"{action}-node", code],
                       check=True, capture_output=True)


def is_up(code):
    try:
        params = dict(conn_params(code), connect_timeout=1)
        psycopg2.connect(**params).close()
        return True
    except psycopg2.OperationalError:
        return False


def stop_site(code):
    _run("stop", code)
    while is_up(code):
        time.sleep(0.2)


def start_site(code, timeout=60):
    _run("start", code)
    t0 = time.time()
    while not is_up(code):
        if time.time() - t0 > timeout:
            raise RuntimeError(f"{code} did not come back")
        time.sleep(0.3)
