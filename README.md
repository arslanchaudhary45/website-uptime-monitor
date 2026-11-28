# Website Uptime Monitor

Check whether configured websites are responding and record
availability history. Each check records the HTTP status, response
time and any error; the dashboard shows current status, uptime
percentage and the full check history per site. Checks use only the
Python standard library (`urllib`, 10-second timeout) — no extra
dependencies.

## Setup

```bash
cd website-uptime-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Web app

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser. The web app covers
everything the CLI does: add sites, check one site or all sites now,
view per-site check history with response times, see uptime
percentages, and delete sites. It ships with two demo sites
(`example.com` and `example.org`) and a few demo checks so the
dashboard is not empty. Set the `PORT` environment variable to run
on a different port.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests in `tests/` cover the service layer in `uptime.py`: URL
normalization and validation, duplicate sites, live checks against
example.com, unreachable hosts, HTTP error statuses, history
recording, uptime percentages and corrupt data files.

## Architecture

- `uptime.py` — the service layer: URL validation, `urllib` checks,
  history recording and uptime math (typed functions, `MonitorError`
  on bad input). The `cmd_*` functions at the bottom are thin
  command-line wrappers.
- `app.py` — the Flask web UI: thin routes that validate HTTP input
  and call the service. No checking rules live in the routes.
- `templates/` + `static/` — the web pages and the shared design
  system (same layout, colors and components as the other projects).
- `sites.json` — monitored sites (created on first use; two demo
  sites shipped).
- `history.json` — check history, newest first, capped at 1,000 entries.

## Command line

```bash
cd website-uptime-monitor
python3 uptime.py --help
```

## Commands

### Add a website to monitor

```bash
python3 uptime.py add "My blog" https://example.com
python3 uptime.py add "Local app" localhost:8000     # https:// is added when missing
```

### List monitored sites

```bash
python3 uptime.py list
```

### Check one site now

```bash
python3 uptime.py check 1
```

### Check all sites now

```bash
python3 uptime.py check-all
```

### Show a site's check history

```bash
python3 uptime.py history 1
```

### Delete a monitored site

```bash
python3 uptime.py delete 1
```

## Data

Sites are saved in `sites.json`; every check is saved in
`history.json` in this folder. A site is "up" when it answers with a
2xx or 3xx status; a 4xx/5xx status, a refused connection, a DNS
failure or a timeout is "down" with the error recorded.
