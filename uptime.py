#!/usr/bin/env python3
"""Website Uptime Monitor — check whether configured websites are
responding and record availability history.

Architecture
------------
This module is the **service layer**: pure functions that own the
data and the rules (``load_sites`` / ``save_sites`` plus ``add_site``,
``check_site``, ``check_all``, ``delete_site`` and
``site_uptime``). They raise :class:`MonitorError` on bad input
instead of printing or exiting, so the command-line app and the Flask
web app (``app.py``) can both use them.

The ``cmd_*`` functions at the bottom are the thin command-line
wrappers. ``app.py`` does the same for HTTP requests.

Checks use only the standard library (``urllib``) with a 10-second
timeout. Sites live in ``sites.json``; every check is appended to
``history.json`` (kept to the latest 1,000 entries). A site is "up"
when it answers with any 2xx or 3xx status.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SITES_FILE = os.path.join(BASE_DIR, "sites.json")
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")

CHECK_TIMEOUT = 10
MAX_HISTORY = 1000


class MonitorError(ValueError):
    """Raised when a monitor operation is invalid (bad URL, missing site)."""


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _load_json(path: str) -> list[dict]:
    """Load a JSON list file (empty list when missing/corrupt)."""
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        print(f"Warning: {path} is corrupted; starting with an "
              "empty list.", file=sys.stderr)
        return []
    return data if isinstance(data, list) else []


def _save_json(path: str, data: list[dict]) -> None:
    """Persist ``data`` as indented JSON."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def load_sites() -> list[dict]:
    """Load all monitored sites."""
    return _load_json(SITES_FILE)


def save_sites(sites: list[dict]) -> None:
    """Persist ``sites``."""
    _save_json(SITES_FILE, sites)


def load_history() -> list[dict]:
    """Load the check history (newest first)."""
    return _load_json(HISTORY_FILE)


def save_history(history: list[dict]) -> None:
    """Persist the check history (capped at ``MAX_HISTORY`` entries)."""
    _save_json(HISTORY_FILE, history[:MAX_HISTORY])


def next_id(sites: list[dict]) -> int:
    """Return the next free site id for ``sites``."""
    return max((s["id"] for s in sites), default=0) + 1


def find_site(sites: list[dict], site_id: int) -> dict | None:
    """Return the site with ``site_id``, or ``None`` when missing."""
    for site in sites:
        if site["id"] == site_id:
            return site
    return None


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def normalize_url(raw: str) -> str:
    """Normalize a user-entered URL (adds ``https://`` when missing).

    Raises :class:`MonitorError` when the result has no host or an
    unsupported scheme.
    """
    raw = raw.strip()
    if not raw:
        raise MonitorError("URL is required.")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise MonitorError(f"Unsupported URL scheme {parsed.scheme!r}: "
                           "use http:// or https://.")
    if not parsed.netloc:
        raise MonitorError(f"Invalid URL {raw!r}: no host name.")
    return raw


def check_url(url: str, timeout: int = CHECK_TIMEOUT) -> dict:
    """Check one URL and return ``{status, ok, ms, error}``.

    Never raises for a failed request: a refused connection, DNS
    failure or timeout is reported as ``ok=False`` with the error.
    An HTTP error status (e.g. 404, 500) is still a *response*, so
    its status code is recorded and ``ok`` is False.
    """
    started = time.monotonic()
    request = urllib.request.Request(url, headers={"User-Agent": "UptimeMonitor/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            response.read(1024)  # confirm the body actually arrives
            return {"status": status, "ok": 200 <= status < 400,
                    "ms": round((time.monotonic() - started) * 1000),
                    "error": None}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "ok": False,
                "ms": round((time.monotonic() - started) * 1000),
                "error": f"HTTP {exc.code}"}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return {"status": None, "ok": False,
                "ms": round((time.monotonic() - started) * 1000),
                "error": str(reason)}


def site_uptime(history: list[dict], site_id: int) -> float | None:
    """Return the uptime percentage for ``site_id`` (``None`` if unchecked)."""
    checks = [h for h in history if h["site_id"] == site_id]
    if not checks:
        return None
    up = sum(1 for h in checks if h["ok"])
    return round(100 * up / len(checks), 1)


# ---------------------------------------------------------------------------
# Service operations
# ---------------------------------------------------------------------------

def add_site(name: str, url: str) -> dict:
    """Add a site to monitor and return it.

    Raises :class:`MonitorError` on a blank name, a bad URL, or a URL
    that is already monitored.
    """
    name = name.strip()
    if not name:
        raise MonitorError("Site name is required.")
    url = normalize_url(url)
    sites = load_sites()
    if any(s["url"].rstrip("/") == url.rstrip("/") for s in sites):
        raise MonitorError(f"{url!r} is already being monitored.")
    site = {
        "id": next_id(sites),
        "name": name,
        "url": url,
        "added": datetime.now().isoformat(timespec="seconds"),
        "last_status": None,
        "last_ms": None,
        "last_error": None,
        "last_checked": None,
        "checks": 0,
    }
    sites.append(site)
    save_sites(sites)
    return site


def list_sites() -> list[dict]:
    """Return all sites with their uptime percentage attached."""
    history = load_history()
    sites = []
    for site in load_sites():
        site = dict(site)
        site["uptime"] = site_uptime(history, site["id"])
        sites.append(site)
    return sorted(sites, key=lambda s: s["id"])


def record_check(site: dict, result: dict) -> dict:
    """Append a check result to history and update the site record."""
    entry = {
        "site_id": site["id"],
        "time": datetime.now().isoformat(timespec="seconds"),
        "status": result["status"],
        "ok": result["ok"],
        "ms": result["ms"],
        "error": result["error"],
    }
    history = load_history()
    history.insert(0, entry)
    save_history(history)
    sites = load_sites()
    target = find_site(sites, site["id"])
    if target is not None:
        target["last_status"] = result["status"]
        target["last_ms"] = result["ms"]
        target["last_error"] = result["error"]
        target["last_checked"] = entry["time"]
        target["checks"] = target.get("checks", 0) + 1
        save_sites(sites)
    return entry


def check_site(site_id: int) -> dict:
    """Check one site now; return the history entry.

    Raises :class:`MonitorError` when the site is missing.
    """
    site = find_site(load_sites(), site_id)
    if site is None:
        raise MonitorError(f"No monitored site with id {site_id}.")
    return record_check(site, check_url(site["url"]))


def check_all() -> list[dict]:
    """Check every monitored site now; return the history entries."""
    return [record_check(site, check_url(site["url"])) for site in load_sites()]


def site_history(site_id: int, limit: int = 50) -> list[dict]:
    """Return the latest checks for ``site_id``.

    Raises :class:`MonitorError` when the site is missing.
    """
    if find_site(load_sites(), site_id) is None:
        raise MonitorError(f"No monitored site with id {site_id}.")
    return [h for h in load_history() if h["site_id"] == site_id][:limit]


def delete_site(site_id: int) -> dict:
    """Delete a site and its history; return the site."""
    sites = load_sites()
    site = find_site(sites, site_id)
    if site is None:
        raise MonitorError(f"No monitored site with id {site_id}.")
    sites.remove(site)
    save_sites(sites)
    save_history([h for h in load_history() if h["site_id"] != site_id])
    return site


def monitor_stats() -> dict:
    """Return ``{"sites", "up", "down", "checks"}`` counts."""
    sites = list_sites()
    history = load_history()
    return {
        "sites": len(sites),
        "up": sum(1 for s in sites if s.get("last_status") is not None
                  and 200 <= s["last_status"] < 400),
        "down": sum(1 for s in sites if s.get("last_status") is not None
                    and not (200 <= s["last_status"] < 400)),
        "checks": len(history),
    }


def format_site(site: dict) -> str:
    """Render one site as a line of text for the command line."""
    status = site.get("last_status")
    if status is None:
        state = "never checked"
    elif 200 <= status < 400:
        state = f"UP (HTTP {status}, {site.get('last_ms')} ms)"
    else:
        state = f"DOWN (HTTP {status})" if status else f"DOWN ({site.get('last_error')})"
    return f"[{site['id']}] {site['name']} — {site['url']} — {state}"


# ---------------------------------------------------------------------------
# Command-line wrappers (thin: arguments -> service -> printed output)
# ---------------------------------------------------------------------------

def cmd_add(args: argparse.Namespace) -> int:
    """Add a site from parsed CLI arguments."""
    try:
        site = add_site(args.name, args.url)
    except MonitorError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Added site [{site['id']}] {site['name']!r} ({site['url']}).")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """List monitored sites from parsed CLI arguments."""
    sites = list_sites()
    if not sites:
        print("No sites monitored yet.")
        return 0
    for site in sites:
        uptime = f"{site['uptime']}%" if site["uptime"] is not None else "—"
        print(f"{format_site(site)} | uptime: {uptime}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Check one site from parsed CLI arguments."""
    try:
        entry = check_site(args.id)
    except MonitorError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if entry["ok"]:
        print(f"UP — HTTP {entry['status']} in {entry['ms']} ms.")
    else:
        print(f"DOWN — {entry['error'] or 'no response'} "
              f"(HTTP {entry['status'] or '-'}, {entry['ms']} ms).")
    return 0


def cmd_check_all(args: argparse.Namespace) -> int:
    """Check all sites from parsed CLI arguments."""
    for site, entry in zip(load_sites(), check_all()):
        state = "UP" if entry["ok"] else "DOWN"
        print(f"[{site['id']}] {site['name']}: {state} "
              f"(HTTP {entry['status'] or '-'}, {entry['ms']} ms)")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """Show a site's check history from parsed CLI arguments."""
    try:
        history = site_history(args.id)
    except MonitorError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not history:
        print("No checks recorded for this site yet.")
        return 0
    for entry in history:
        print(f"{entry['time']}  {'UP' if entry['ok'] else 'DOWN'}  "
              f"HTTP {entry['status'] or '-'}  {entry['ms']} ms"
              f"{'  ' + entry['error'] if entry['error'] else ''}")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    """Delete a site from parsed CLI arguments."""
    try:
        site = delete_site(args.id)
    except MonitorError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Deleted site [{site['id']}] {site['name']!r}.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="uptime.py",
        description="Website Uptime Monitor — check whether configured "
                    "websites are responding and record availability history.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="Add a website to monitor.")
    p.add_argument("name", help="Display name for the site.")
    p.add_argument("url", help="Site URL (https:// is added when missing).")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="List monitored sites.")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="Check one site now.")
    p.add_argument("id", type=int, help="Site id.")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("check-all", help="Check all sites now.")
    p.set_defaults(func=cmd_check_all)

    p = sub.add_parser("history", help="Show a site's check history.")
    p.add_argument("id", type=int, help="Site id.")
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("delete", help="Delete a monitored site.")
    p.add_argument("id", type=int, help="Site id.")
    p.set_defaults(func=cmd_delete)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for the command-line app."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
