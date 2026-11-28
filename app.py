#!/usr/bin/env python3
"""Website Uptime Monitor — web UI (Flask).

Thin routes only: each handler parses and validates its HTTP input,
calls one service function from :mod:`uptime`, then renders a page or
redirects. All checking rules live in ``uptime.py``.

Run it with:

    pip install -r requirements.txt
    python app.py

Then open http://127.0.0.1:5000 in your browser.
Set the PORT environment variable to use a different port.
The command-line app still works: python3 uptime.py --help
"""

from __future__ import annotations

import os
import sys

from flask import Flask, flash, redirect, render_template, request, url_for

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uptime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-key")

APP_NAME = "Website Uptime Monitor"
APP_TAGLINE = "Is it up? Checks, response times and availability history"


@app.context_processor
def inject_globals() -> dict:
    """Make the app name and tagline available to every template."""
    return {"app_name": APP_NAME, "app_tagline": APP_TAGLINE}


@app.route("/")
def index() -> str:
    """Dashboard: stats, add-site form and the site table."""
    return render_template("index.html", sites=uptime.list_sites(),
                           stats=uptime.monitor_stats(), history=None,
                           history_site=None)


@app.route("/add", methods=["POST"])
def add() -> str:
    """Add a site to monitor, then go back to the dashboard."""
    try:
        site = uptime.add_site(request.form.get("name", ""),
                               request.form.get("url", ""))
    except uptime.MonitorError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Added site [{site['id']}] {site['name']!r} ({site['url']}).",
          "success")
    return redirect(url_for("index"))


@app.route("/check/<int:site_id>", methods=["POST"])
def check(site_id: int) -> str:
    """Check one site now, then go back to the dashboard."""
    try:
        entry = uptime.check_site(site_id)
    except uptime.MonitorError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    if entry["ok"]:
        flash(f"UP — HTTP {entry['status']} in {entry['ms']} ms.", "success")
    else:
        flash(f"DOWN — {entry['error'] or 'no response'} "
              f"(HTTP {entry['status'] or '-'}).", "error")
    return redirect(url_for("index"))


@app.route("/check-all", methods=["POST"])
def check_all() -> str:
    """Check every site now, then go back to the dashboard."""
    entries = uptime.check_all()
    down = sum(1 for e in entries if not e["ok"])
    if down:
        flash(f"Checked {len(entries)} site(s): {down} down.", "error")
    else:
        flash(f"Checked {len(entries)} site(s): all up.", "success")
    return redirect(url_for("index"))


@app.route("/history/<int:site_id>")
def history(site_id: int) -> str:
    """Show one site's check history."""
    try:
        entries = uptime.site_history(site_id)
        site = uptime.find_site(uptime.load_sites(), site_id)
    except uptime.MonitorError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    return render_template("index.html", sites=uptime.list_sites(),
                           stats=uptime.monitor_stats(), history=entries,
                           history_site=site)


@app.route("/delete/<int:site_id>", methods=["POST"])
def delete(site_id: int) -> str:
    """Delete a monitored site and its history."""
    try:
        site = uptime.delete_site(site_id)
    except uptime.MonitorError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Deleted site [{site['id']}] {site['name']!r}.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port)
