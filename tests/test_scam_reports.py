"""Scam reports + scam waves endpoint tests."""

from __future__ import annotations


def _report(host="evil-bank.com", verdict="scam", **kw):
    r = {
        "host": host,
        "verdict": verdict,
        "category": "phishing",
        "note": "fake login",
        "reported_at": "2026-11-19T12:00:00Z",
    }
    r.update(kw)
    return r


class TestSubmitReports:
    def test_accepts_batch(self, api_client):
        r = api_client.post("/api/scam-reports", json={
            "device_fingerprint": "fp1",
            "reports": [_report(), _report("scam-shop.top")],
        })
        assert r.status_code == 200
        assert r.json()["accepted"] == 2

    def test_rejects_bad_verdict(self, api_client):
        r = api_client.post("/api/scam-reports", json={
            "reports": [_report(verdict="maybe")],
        })
        assert r.status_code == 422

    def test_skips_invalid_hosts(self, api_client):
        r = api_client.post("/api/scam-reports", json={
            "reports": [_report(host="not a host!!"), _report()],
        })
        assert r.status_code == 200
        assert r.json()["accepted"] == 1

    def test_all_invalid_422(self, api_client):
        r = api_client.post("/api/scam-reports", json={
            "reports": [_report(host="!!!")],
        })
        assert r.status_code == 422


class TestScamWaves:
    def test_empty_waves(self, api_client):
        r = api_client.get("/api/scam-waves")
        assert r.status_code == 200
        assert r.json()["waves"] == []

    def test_wave_appears_at_threshold(self, api_client):
        # Threshold is 3 scam reports for the same host.
        api_client.post("/api/scam-reports", json={
            "device_fingerprint": "fp1",
            "reports": [_report("wave-site.com"), _report("wave-site.com")],
        })
        api_client.post("/api/scam-reports", json={
            "device_fingerprint": "fp2",
            "reports": [_report("wave-site.com")],
        })
        r = api_client.get("/api/scam-waves")
        waves = r.json()["waves"]
        assert any(w["type"] == "host" and w["value"] == "wave-site.com"
                   and w["reports"] == 3 for w in waves)
        assert any(w["type"] == "category" and w["value"] == "phishing"
                   for w in waves)

    def test_not_scam_excluded(self, api_client):
        for _ in range(4):
            api_client.post("/api/scam-reports", json={
                "reports": [_report("legit-site.com", verdict="not_scam")],
            })
        r = api_client.get("/api/scam-waves")
        assert not any(w["value"] == "legit-site.com" for w in r.json()["waves"])

    def test_below_threshold_hidden(self, api_client):
        api_client.post("/api/scam-reports", json={
            "reports": [_report("minor-site.com")],
        })
        r = api_client.get("/api/scam-waves?min_reports=2")
        assert not any(w["value"] == "minor-site.com" for w in r.json()["waves"])
