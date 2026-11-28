"""Unit tests for the Website Uptime Monitor service layer (uptime.py).

Run from the project folder with:

    pip install -r requirements-dev.txt
    pytest

Tests use temporary data files, so they never touch the real
``sites.json`` or ``history.json``. Live checks are only made
against example.com (and can be skipped with -k "not live").
"""

from __future__ import annotations

import pytest

import uptime


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Point the service at fresh temporary data files per test."""
    monkeypatch.setattr(uptime, "SITES_FILE", str(tmp_path / "sites.json"))
    monkeypatch.setattr(uptime, "HISTORY_FILE", str(tmp_path / "history.json"))


def test_normalize_url_adds_scheme():
    """A bare host gets https:// added."""
    assert uptime.normalize_url("example.com") == "https://example.com"
    assert uptime.normalize_url("http://example.com/") == "http://example.com/"


def test_normalize_url_rejects_bad():
    """Blank URLs and unsupported schemes are refused."""
    with pytest.raises(uptime.MonitorError, match="URL is required"):
        uptime.normalize_url("   ")
    with pytest.raises(uptime.MonitorError, match="Unsupported URL scheme"):
        uptime.normalize_url("ftp://example.com")
    with pytest.raises(uptime.MonitorError, match="no host"):
        uptime.normalize_url("https://")


def test_add_site_and_duplicate():
    """Adding works; the same URL twice is refused."""
    site = uptime.add_site("Example", "example.com")
    assert site["id"] == 1
    assert site["url"] == "https://example.com"
    assert site["last_status"] is None
    with pytest.raises(uptime.MonitorError, match="already being monitored"):
        uptime.add_site("Example again", "https://example.com")


def test_add_site_rejects_blank_name():
    """A blank site name is refused."""
    with pytest.raises(uptime.MonitorError, match="Site name is required"):
        uptime.add_site("  ", "https://example.com")


def test_check_url_live_example_com():
    """example.com answers 200 (live check)."""
    result = uptime.check_url("https://example.com")
    assert result["ok"] is True
    assert result["status"] == 200
    assert result["ms"] >= 0
    assert result["error"] is None


def test_check_url_unreachable_host():
    """An unroutable host reports down with an error, never raising."""
    result = uptime.check_url("https://nonexistent.invalid", timeout=5)
    assert result["ok"] is False
    assert result["status"] is None
    assert result["error"]


def test_check_url_http_error_status(monkeypatch):
    """A 404 is a response: recorded with its status, marked down."""
    import urllib.error
    def fake_open(request, timeout=10):
        raise urllib.error.HTTPError("https://example.com/x", 404,
                                     "Not Found", {}, None)
    monkeypatch.setattr(uptime.urllib.request, "urlopen", fake_open)
    result = uptime.check_url("https://example.com/x")
    assert result["status"] == 404
    assert result["ok"] is False
    assert result["error"] == "HTTP 404"


def test_check_site_records_history(monkeypatch):
    """Checking a site records history and updates its last status."""
    site = uptime.add_site("Example", "https://example.com")
    monkeypatch.setattr(uptime, "check_url",
                        lambda url, timeout=10: {"status": 200, "ok": True,
                                                 "ms": 42, "error": None})
    entry = uptime.check_site(site["id"])
    assert entry["ok"] is True
    assert entry["ms"] == 42
    sites = uptime.list_sites()
    assert sites[0]["last_status"] == 200
    assert sites[0]["checks"] == 1
    assert sites[0]["uptime"] == 100.0
    assert len(uptime.site_history(site["id"])) == 1


def test_site_uptime_mixed_history(monkeypatch):
    """Uptime percentage reflects the mix of up and down checks."""
    site = uptime.add_site("Example", "https://example.com")
    results = iter([{"status": 200, "ok": True, "ms": 10, "error": None},
                    {"status": None, "ok": False, "ms": 5, "error": "boom"},
                    {"status": 200, "ok": True, "ms": 12, "error": None},
                    {"status": 500, "ok": False, "ms": 9, "error": "HTTP 500"}])
    monkeypatch.setattr(uptime, "check_url", lambda url, timeout=10: next(results))
    for _ in range(4):
        uptime.check_site(site["id"])
    assert uptime.list_sites()[0]["uptime"] == 50.0


def test_check_missing_site():
    """Checking a missing site is refused."""
    with pytest.raises(uptime.MonitorError, match="No monitored site"):
        uptime.check_site(99)


def test_delete_site_removes_history(monkeypatch):
    """Deleting a site removes it and its history entries."""
    site = uptime.add_site("Example", "https://example.com")
    monkeypatch.setattr(uptime, "check_url",
                        lambda url, timeout=10: {"status": 200, "ok": True,
                                                 "ms": 1, "error": None})
    uptime.check_site(site["id"])
    deleted = uptime.delete_site(site["id"])
    assert deleted["id"] == site["id"]
    assert uptime.load_sites() == []
    assert uptime.load_history() == []


def test_monitor_stats(monkeypatch):
    """Stats count sites, up/down and total checks."""
    uptime.add_site("A", "https://example.com")
    uptime.add_site("B", "https://example.org")
    monkeypatch.setattr(uptime, "check_url",
                        lambda url, timeout=10: {"status": 200, "ok": True,
                                                 "ms": 1, "error": None})
    uptime.check_all()
    stats = uptime.monitor_stats()
    assert stats == {"sites": 2, "up": 2, "down": 0, "checks": 2}


def test_load_sites_corrupt_file(tmp_path, monkeypatch):
    """A corrupt sites file falls back to an empty list."""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    monkeypatch.setattr(uptime, "SITES_FILE", str(bad))
    assert uptime.load_sites() == []
