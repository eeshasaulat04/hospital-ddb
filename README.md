# Fault-Tolerant Distributed Patient Records (PDC Project)

A hospital chain with branches in **Karachi, Lahore and Islamabad**. Each city has its own
PostgreSQL database site. Each city's data is also **backed up at the next city**
(Karachi → Lahore → Islamabad → Karachi), so when one site goes down its patients can
still be read from the backup.

One command starts everything: the three database sites, the data (3,000 made-up patients)
and a **web dashboard** at port **8080**.

---

## Option A: Run on a university PC with GitHub Codespaces (nothing to install)

1. Sign in to **github.com** with a *personal* account.
2. Create a new repository: **+** → **New repository** → name it `hospital-ddb` → **Create repository**.
3. On the new repo page click **uploading an existing file**. Unzip `hospital-ddb.zip` on the
   PC, open the `hospital-ddb` folder, select **everything inside it** and drag it into the
   page. Click **Commit changes**.
   (Check that `docker-compose.yml`, `app.py` and the `web` folder are at the top level of the repo.)
4. Click the green **Code** button → **Codespaces** tab → **Create codespace on main**.
   Wait until VS Code opens in the browser.
5. In the terminal at the bottom, run:
   ```
   docker compose up --build
   ```
   The first time takes **3 to 5 minutes** (it downloads PostgreSQL and Python).
   Wait until you see: `Dashboard ready: http://localhost:8080`
6. Click **Open in Browser** in the popup. If you closed it: **PORTS** tab → row **8080** → 🌐 globe icon.
7. When you are done: press **Ctrl + C**, then go to **github.com/codespaces** → **⋯** → **Delete**,
   so you don't use up free hours.

Tip: start the codespace **10 minutes before** presenting.

## Option B: Run on a laptop with Docker Desktop

1. Install **Docker Desktop** from docker.com and open it. Wait until it says **Engine running**.
2. Unzip `hospital-ddb.zip`.
3. Open a terminal in the `hospital-ddb` folder
   (Windows: open the folder, click the address bar, type `cmd`, press Enter).
4. Run:
   ```
   docker compose up --build
   ```
5. When you see `Dashboard ready`, open **http://localhost:8080** in a browser.
6. To stop: press **Ctrl + C**, then run `docker compose down`.

After the first run, it starts in seconds and works without internet.

---

## What to show in the demo (about 5 minutes)

1. **All sites running.** Search patient `200417`: found, answered by **Lahore** (its own site).
2. Click **Turn off** on **Lahore**. Its card turns orange.
3. Untick **Use backup** and search `200417` again: **cannot reach Lahore's data**.
   This is the base paper's problem.
4. Tick **Use backup** and search again: found, answered by **Islamabad, from the backup copy**.
   This is our solution.
5. **Site failure test:** click **Run without backup** (about **68%**) and **Run with our backup** (**100%**).
6. **Two-phase commit:** move patient `100009` from Karachi to Lahore while Lahore is off: **global abort,
   nothing changed**. Turn Lahore **on**, move it again: **committed**. Tick **Simulate an error** and
   move another patient: **both sites roll back**.
7. **Correctness check** (all sites on): 3,000 patients, 0 in two fragments, all backups match.

**Reset database** (top right) puts everything back to the starting data.

---

## Files

| File | What it does |
|---|---|
| `docker-compose.yml` | The 3 database sites + the dashboard app |
| `Dockerfile` | Builds the dashboard app (Python 3.12 + psycopg2) |
| `app.py` | Web dashboard server (port 8080) |
| `web/index.html` | The dashboard page |
| `config.py` | Sites and the backup ring (`BACKUP_SITE`) |
| `schema.py` | Tables stored at each site |
| `data_gen.py` | 3,000 made-up patients and ~8,900 appointments (fixed seed) |
| `setup_cluster.py` | Builds everything: tables, data, logical replication, postgres_fdw views |
| `router.py` | **Our solution**: reads from the backup when a site is down |
| `twopc.py` | Two-phase commit for moving a patient between cities |
| `nodes.py` | Turns a site off and on |
| `demo.py` | Command-line tests used for the report (optional) |
| `sql/` | The SQL scripts, for the report appendix |

## Command-line tests (optional)

With the sites running (`docker compose up`), from a terminal with Python 3:
```
pip install -r requirements.txt
python demo.py all
```

## If something goes wrong

| Problem | Fix |
|---|---|
| `port is already allocated` | Another program uses 8080 or 5433–5435. Close it, or run `docker compose down` and try again. |
| Dashboard says "Setup failed" | Click **Reset database**, or stop with Ctrl + C and run `docker compose up --build` again. |
| `Cannot connect to the Docker daemon` (laptop) | Open Docker Desktop and wait for **Engine running**. |
| Page doesn't open in Codespaces | **PORTS** tab → 8080 → globe icon. |
