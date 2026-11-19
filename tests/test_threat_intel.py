"""Tests for the threat-intel bundle pipeline (Scam Shield Phase 1).

Covers: URL canonicalisation vectors (shared with the desktop client),
feed parsing, bundle building + signature verification, the refresh
service's failure isolation, and the public endpoints.
"""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature

from app.config.settings import get_settings
from app.models.threat_intel import (
    ThreatIntelBundle,
    ThreatIntelIndicator,
    ThreatIntelSnapshot,
)
from app.threat_intel import builder, feeds, service
from app.threat_intel.canonical import (
    HASH_BYTES,
    canonical_url,
    host_digest,
    host_hash,
    host_key,
    url_digest,
    url_hash,
    url_lookup_digests,
)
from app.threat_intel.feeds import FeedError, FeedResult


# ── Canonicalisation vectors — MUST match the desktop implementation ──
# (avs_backend/threat_intel/domains.py runs the identical set.)

CANON_VECTORS = [
    # (input, canonical_full, canonical_no_query, host)
    ("example.com", "http://example.com/", "http://example.com/", "example.com"),
    ("HTTP://Example.COM/Path", "http://example.com/Path", "http://example.com/Path", "example.com"),
    ("https://example.com:443/x", "https://example.com/x", "https://example.com/x", "example.com"),
    ("http://example.com:8080/x", "http://example.com:8080/x", "http://example.com:8080/x", "example.com"),
    ("https://user:pass@example.com/x", "https://example.com/x", "https://example.com/x", "example.com"),
    ("example.com/x#frag", "http://example.com/x", "http://example.com/x", "example.com"),
    ("example.com./x", "http://example.com/x", "http://example.com/x", "example.com"),
    ("https://example.com/x?a=1&b=2", "https://example.com/x?a=1&b=2", "https://example.com/x", "example.com"),
    ("bücher.de/x", "http://xn--bcher-kva.de/x", "http://xn--bcher-kva.de/x", "xn--bcher-kva.de"),
    ("http://xn--bcher-kva.de/", "http://xn--bcher-kva.de/", "http://xn--bcher-kva.de/", "xn--bcher-kva.de"),
    ("//evil.com/path", "http://evil.com/path", "http://evil.com/path", "evil.com"),
]


class TestCanonicalisation:
    @pytest.mark.parametrize("raw,full,bare,host", CANON_VECTORS)
    def test_full(self, raw, full, bare, host):
        assert canonical_url(raw) == full

    @pytest.mark.parametrize("raw,full,bare,host", CANON_VECTORS)
    def test_no_query(self, raw, full, bare, host):
        assert canonical_url(raw, include_query=False) == bare

    @pytest.mark.parametrize("raw,full,bare,host", CANON_VECTORS)
    def test_host(self, raw, full, bare, host):
        assert host_key(full.split("//", 1)[1].split("/")[0]) == host

    def test_empty_and_invalid(self):
        assert canonical_url("") == ""
        assert canonical_url("   ") == ""
        assert canonical_url("http://") == ""

    def test_lookup_digests_cover_query_variants(self):
        digests = url_lookup_digests("https://evil.com/x?track=1")
        assert url_digest("https://evil.com/x?track=1") in digests
        assert url_digest("https://evil.com/x") in digests

    def test_host_hash_stable(self):
        assert host_hash("evil.com") == host_hash("EVIL.COM.")


class FakeFeed:
    """Stub feed adapter for service tests."""

    def __init__(self, name="fake", urls=None, hosts=None, fail=False):
        self.name = name
        self._urls = urls or []
        self._hosts = hosts or []
        self._fail = fail

    def fetch(self) -> FeedResult:
        if self._fail:
            raise FeedError("simulated upstream outage")
        return FeedResult(source=self.name, urls=list(self._urls), hosts=list(self._hosts))


@pytest.fixture()
def signing_key(monkeypatch):
    """Install a fresh Ed25519 key into settings for the test."""
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    settings = get_settings()
    monkeypatch.setattr(settings, "THREAT_INTEL_PRIVATE_KEY", pem)
    monkeypatch.setattr(settings, "THREAT_INTEL_ENABLED", True)
    monkeypatch.setattr(settings, "THREAT_INTEL_ADMIN_TOKEN", "test-admin-token")
    return key


@pytest.fixture()
def db(db_session):
    return db_session


class TestFeedParsing:
    def test_phishing_database_parses_lists(self, monkeypatch):
        domains = "# comment\n.evil.com\nphish.example.net\n\n"
        links = "# comment\nhttp://evil.com/login\n//another-bad.com/x?y=1\n"

        monkeypatch.setattr(
            feeds.PhishingDatabaseFeed, "_fetch_first",
            lambda self, fn: domains if "domains" in fn else links,
        )
        result = feeds.PhishingDatabaseFeed().fetch()
        assert "evil.com" in result.hosts
        assert "phish.example.net" in result.hosts
        assert "http://evil.com/login" in result.urls
        assert "http://another-bad.com/x?y=1" in result.urls

    def test_phishing_database_empty_raises(self, monkeypatch):
        monkeypatch.setattr(
            feeds.PhishingDatabaseFeed, "_fetch_first", lambda self, fn: "# only comments\n"
        )
        with pytest.raises(FeedError):
            feeds.PhishingDatabaseFeed().fetch()

    def test_phishtank_disabled_without_key(self):
        feed = feeds.PhishTankFeed(None)
        assert not feed.enabled
        with pytest.raises(FeedError):
            feed.fetch()


def _blob_members(b64: str) -> set[bytes]:
    import base64
    blob = base64.b64decode(b64)
    assert len(blob) % HASH_BYTES == 0
    return {blob[i:i + HASH_BYTES] for i in range(0, len(blob), HASH_BYTES)}


class TestBuilder:
    def test_signed_bundle_verifies(self, signing_key):
        url_d, host_d, sources = builder.collect_digests(
            [("src", datetime.now(timezone.utc),
              ["http://clean-host.com/x"], ["evil.com"])],
            [],
        )
        bundle, canonical, gz, sig_hex = builder.build_bundle(
            version=1, url_digests=url_d, host_digests=host_d,
            sources=sources, private_key=signing_key,
        )
        pub = signing_key.public_key()
        pub.verify(bytes.fromhex(sig_hex), canonical)  # raises on failure

        assert bundle["format"] == "avs-threat-intel"
        assert bundle["version"] == 1
        # clean-host.com isn't a flagged host → URL digest is kept.
        assert url_digest("http://clean-host.com/x") in _blob_members(bundle["url_hashes_b64"])
        assert host_digest("evil.com") in _blob_members(bundle["host_hashes_b64"])
        # gzip payload must contain the canonical bytes
        assert gzip.decompress(gz) == canonical

    def test_url_digests_dropped_for_flagged_hosts(self, signing_key):
        url_d, host_d, _ = builder.collect_digests(
            [("src", datetime.now(timezone.utc), ["http://evil.com/x"], ["evil.com"])],
            [],
        )
        # evil.com is already host-flagged → the URL digest is redundant.
        assert url_digest("http://evil.com/x") not in url_d
        assert host_digest("evil.com") in host_d

    def test_tampered_signature_rejected(self, signing_key):
        url_d, host_d, sources = builder.collect_digests([], [])
        _, canonical, _, sig_hex = builder.build_bundle(
            version=1, url_digests=url_d, host_digests=host_d,
            sources=sources, private_key=signing_key,
        )
        tampered = canonical + b" "
        with pytest.raises(InvalidSignature):
            signing_key.public_key().verify(bytes.fromhex(sig_hex), tampered)

    def test_rejects_non_ed25519_key(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        rsa_key = rsa.generate_private_key(65537, 2048)
        pem = rsa_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        with pytest.raises(ValueError):
            builder.load_signing_key(pem)


class TestRefreshService:
    def test_publish_first_bundle(self, signing_key, db, monkeypatch):
        monkeypatch.setattr(
            feeds, "default_feeds",
            lambda s: [FakeFeed(urls=["http://clean-host.com/x"], hosts=["evil.com"])],
        )
        result = service.refresh(db)
        assert result["ok"] and result["reason"] == "published"
        bundle = service.latest_bundle(db)
        assert bundle.version == 1
        assert bundle.url_count >= 1 and bundle.host_count >= 1

        # Verify the stored payload end-to-end.
        canonical = gzip.decompress(bundle.payload_gz)
        parsed = json.loads(canonical)
        assert parsed["version"] == 1
        signing_key.public_key().verify(bytes.fromhex(bundle.signature_hex), canonical)

    def test_skip_when_fresh(self, signing_key, db, monkeypatch):
        monkeypatch.setattr(feeds, "default_feeds", lambda s: [FakeFeed(urls=["u.com/a"], hosts=["u.com"])])
        assert service.refresh(db)["reason"] == "published"
        assert service.refresh(db)["reason"] == "fresh"

    def test_failed_feed_keeps_last_good_snapshot(self, signing_key, db, monkeypatch):
        monkeypatch.setattr(
            feeds, "default_feeds",
            lambda s: [FakeFeed(urls=["http://evil.com/x"], hosts=["evil.com"])],
        )
        service.refresh(db)

        # Now fail the feed — the snapshot (and thus the merged set) keeps
        # old data, so no new bundle is published.
        monkeypatch.setattr(
            feeds, "default_feeds",
            lambda s: [FakeFeed(fail=True)],
        )
        result = service.refresh(db, force=True)
        assert result["ok"] and result["reason"] == "unchanged"
        assert result["feeds"]["fake"]["ok"] is False
        snap = db.query(ThreatIntelSnapshot).filter_by(source="fake").one()
        assert snap.last_error is not None
        assert snap.url_count == 1  # last-good data preserved

    def test_refuses_empty_bundle(self, signing_key, db, monkeypatch):
        # Publish one good bundle first.
        monkeypatch.setattr(
            feeds, "default_feeds",
            lambda s: [FakeFeed(urls=["http://evil.com/x"], hosts=["evil.com"])],
        )
        service.refresh(db)
        # Wipe the snapshot store, then force a refresh where ALL feeds fail.
        db.query(ThreatIntelSnapshot).delete()
        db.commit()
        monkeypatch.setattr(feeds, "default_feeds", lambda s: [FakeFeed(fail=True)])
        result = service.refresh(db, force=True)
        assert result["ok"] is False and result["reason"] == "refusing_empty_bundle"
        assert service.latest_bundle(db).version == 1

    def test_no_signing_key_blocks_publish(self, db, monkeypatch):
        monkeypatch.setattr(get_settings(), "THREAT_INTEL_PRIVATE_KEY", None)
        result = service.refresh(db, force=True)
        assert result["ok"] is False and result["reason"] == "signing_key_not_configured"

    def test_manual_indicators_merged(self, signing_key, db, monkeypatch):
        db.add(ThreatIntelIndicator(kind="host", value="manual-bad.com"))
        db.add(ThreatIntelIndicator(kind="url", value="http://manual-evil.com/x"))
        db.add(ThreatIntelIndicator(kind="host", value="disabled-bad.com", enabled=False))
        db.commit()
        monkeypatch.setattr(feeds, "default_feeds", lambda s: [])
        result = service.refresh(db, force=True)
        assert result["ok"]
        canonical = gzip.decompress(service.latest_bundle(db).payload_gz)
        parsed = json.loads(canonical)
        host_blob = _blob_members(parsed["host_hashes_b64"])
        url_blob = _blob_members(parsed["url_hashes_b64"])
        assert host_digest("manual-bad.com") in host_blob
        assert url_digest("http://manual-evil.com/x") in url_blob
        assert host_digest("disabled-bad.com") not in host_blob


class TestEndpoints:
    def test_bundle_503_when_empty(self, api_client):
        resp = api_client.get("/api/threat-intel/bundle")
        assert resp.status_code == 503

    def test_status_shape(self, api_client):
        resp = api_client.get("/api/threat-intel/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "latest_version" in data and "sources" in data

    def test_refresh_requires_token(self, api_client, signing_key):
        assert api_client.post("/api/threat-intel/refresh").status_code == 401
        assert api_client.post(
            "/api/threat-intel/refresh", headers={"X-Admin-Token": "wrong"}
        ).status_code == 401

    def test_bundle_end_to_end(self, api_client, db, signing_key, monkeypatch):
        monkeypatch.setattr(
            feeds, "default_feeds",
            lambda s: [FakeFeed(urls=["http://evil.com/x"], hosts=["evil.com"])],
        )
        resp = api_client.post(
            "/api/threat-intel/refresh", headers={"X-Admin-Token": "test-admin-token"}
        )
        assert resp.status_code == 200 and resp.json()["ok"]

        resp = api_client.get("/api/threat-intel/bundle")
        assert resp.status_code == 200
        assert resp.headers["X-AVS-Bundle-Version"] == "1"
        assert "X-AVS-Signature" in resp.headers

        parsed = json.loads(gzip.decompress(resp.content))
        signing_key.public_key().verify(
            bytes.fromhex(resp.headers["X-AVS-Signature"]),
            gzip.decompress(resp.content),
        )
        assert host_digest("evil.com") in _blob_members(parsed["host_hashes_b64"])

        # ETag → 304
        etag = resp.headers["ETag"]
        resp2 = api_client.get("/api/threat-intel/bundle", headers={"If-None-Match": etag})
        assert resp2.status_code == 304


class TestCommunityMerge:
    """Phase 5 free item — high-confidence community reports merge into
    the signed bundle as host indicators."""

    def _seed_reports(self, db, host, devices, verdict="scam"):
        from app.models.scam_reports import ScamReport
        now = datetime.now(timezone.utc)
        for fp in devices:
            db.add(ScamReport(
                host=host, verdict=verdict, category="phishing",
                device_fingerprint=fp, reported_at=now, received_at=now,
            ))
        db.commit()

    def test_community_host_merged(self, signing_key, db, monkeypatch):
        monkeypatch.setattr(feeds, "default_feeds", lambda s: [
            FakeFeed(urls=["http://ok.com/a"], hosts=["feedbad.com"])])
        self._seed_reports(db, "community-scam.com", ["d1", "d2", "d3", "d4", "d5"])
        result = service.refresh(db)
        assert result["ok"]
        bundle = service.latest_bundle(db)
        parsed = json.loads(gzip.decompress(bundle.payload_gz))
        assert host_digest("community-scam.com") in _blob_members(parsed["host_hashes_b64"])

    def test_below_device_threshold_excluded(self, signing_key, db, monkeypatch):
        monkeypatch.setattr(feeds, "default_feeds", lambda s: [
            FakeFeed(urls=["http://ok.com/a"], hosts=["feedbad.com"])])
        # 5 reports but only 2 distinct devices — not enough.
        self._seed_reports(db, "spammy.com", ["d1", "d1", "d1", "d2", "d2"])
        service.refresh(db)
        bundle = service.latest_bundle(db)
        parsed = json.loads(gzip.decompress(bundle.payload_gz))
        assert host_digest("spammy.com") not in _blob_members(parsed["host_hashes_b64"])

    def test_not_scam_verdicts_excluded(self, signing_key, db, monkeypatch):
        monkeypatch.setattr(feeds, "default_feeds", lambda s: [
            FakeFeed(urls=["http://ok.com/a"], hosts=["feedbad.com"])])
        self._seed_reports(db, "cleared-site.com",
                           ["d1", "d2", "d3", "d4", "d5"], verdict="not_scam")
        service.refresh(db)
        bundle = service.latest_bundle(db)
        parsed = json.loads(gzip.decompress(bundle.payload_gz))
        assert host_digest("cleared-site.com") not in _blob_members(parsed["host_hashes_b64"])
