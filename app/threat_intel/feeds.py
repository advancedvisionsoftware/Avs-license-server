"""Feed adapters for the AVS threat-intel pipeline.

Each adapter fetches one upstream source and returns ``FeedResult`` —
canonicalised URL + host lists ready for the bundle builder. Adapters must
be failure-isolated: a failing feed raises ``FeedError`` and the service
keeps that source's last-good snapshot instead of degrading the bundle.

Licensing notes (Phase 1, free-first):
  * Phishing.Database — MIT licence, explicitly free for commercial use.
    Primary source. https://github.com/Phishing-Database/Phishing.Database
  * PhishTank — commercial use allowed by its terms, but the bulk feed
    requires an API key and registration is currently closed. Adapter is
    included but disabled unless ``THREAT_INTEL_PHISHTANK_API_KEY`` is set.
  * URLhaus / OpenPhish-community / Google Safe Browsing are intentionally
    NOT implemented: their terms restrict or charge for commercial use.
"""

from __future__ import annotations

import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.threat_intel.canonical import canonical_url, host_key

log = logging.getLogger("avs.threat_intel.feeds")

_USER_AGENT = "AVS-Shield-ThreatIntel/1.0 (+https://avsshield.com)"
# The ACTIVE links list runs ~65 MB today; cap at 120 MiB as a sanity bound.
_MAX_FEED_BYTES = 120 * 1024 * 1024
_FETCH_TIMEOUT = 120

# Phishing.Database hosts data on phish.co.za with the GitHub repo as the
# canonical mirror. GitHub is tried first — phish.co.za has proven
# unreliable (frequent 503s); both are attempted in order anyway.
_PHISHING_DB_BASE_URLS = (
    "https://raw.githubusercontent.com/Phishing-Database/Phishing.Database/master",
    "https://phish.co.za/latest",
)


class FeedError(Exception):
    """Raised when a feed cannot be fetched or parsed."""


@dataclass
class FeedResult:
    """Canonicalised indicators from one upstream source."""

    source: str
    urls: list[str] = field(default_factory=list)   # canonical URLs
    hosts: list[str] = field(default_factory=list)  # canonical host keys
    fetched_at: str = ""
    raw_lines: int = 0

    def __post_init__(self) -> None:
        if not self.fetched_at:
            self.fetched_at = datetime.now(timezone.utc).isoformat()


def _fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=_FETCH_TIMEOUT) as resp:
            body = resp.read(_MAX_FEED_BYTES + 1)
    except urllib.error.URLError as exc:
        raise FeedError(f"fetch failed {url}: {exc}") from exc
    if len(body) > _MAX_FEED_BYTES:
        raise FeedError(f"feed too large (> {_MAX_FEED_BYTES} bytes): {url}")
    return body.decode("utf-8", errors="replace")


def _iter_clean_lines(text: str):
    for line in text.splitlines():
        line = line.strip()
        # '#' marks comments in feed lists; '//' may be a scheme-relative
        # URL (phishing-links lists contain them) so it is NOT a comment.
        if not line or line.startswith("#"):
            continue
        yield line


class PhishingDatabaseFeed:
    """Mitchell Krog / Phishing.Database ACTIVE lists (MIT licence)."""

    name = "phishing_database"

    def __init__(self, base_urls: tuple[str, ...] = _PHISHING_DB_BASE_URLS) -> None:
        self.base_urls = base_urls

    def _fetch_first(self, filename: str) -> str:
        last_err: Exception | None = None
        for base in self.base_urls:
            try:
                return _fetch_text(f"{base}/{filename}")
            except FeedError as exc:
                last_err = exc
                log.warning("%s mirror failed for %s: %s", base, filename, exc)
        raise FeedError(f"all mirrors failed for {filename}: {last_err}")

    def fetch(self) -> FeedResult:
        result = FeedResult(source=self.name)
        seen_urls: set[str] = set()
        seen_hosts: set[str] = set()

        # Active phishing domains (one host per line, some with leading dots).
        domains_text = self._fetch_first("phishing-domains-ACTIVE.txt")
        for line in _iter_clean_lines(domains_text):
            result.raw_lines += 1
            host = host_key(line.lstrip("."))
            if host and host not in seen_hosts:
                seen_hosts.add(host)
                result.hosts.append(host)

        # Active phishing links (URL per line; some lines are bare "//host/x").
        # NOTE: link hosts are deliberately NOT merged into result.hosts —
        # a link on a clean shared host (docs.google.com/forms/x) must flag
        # the URL only, never the whole host. The builder keeps URL hashes
        # for links whose host isn't covered by the domains list.
        links_text = self._fetch_first("phishing-links-ACTIVE.txt")
        for line in _iter_clean_lines(links_text):
            result.raw_lines += 1
            canon = canonical_url(line)
            if canon and canon not in seen_urls:
                seen_urls.add(canon)
                result.urls.append(canon)

        if not result.urls and not result.hosts:
            raise FeedError("Phishing.Database feed returned zero indicators")
        return result


class PhishTankFeed:
    """PhishTank bulk dump — requires an API key; disabled without one.

    Registration for new PhishTank API keys is currently closed, so this
    adapter exists for forward-compatibility only.
    """

    name = "phishtank"

    def __init__(self, api_key: str | None) -> None:
        self.api_key = api_key

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def fetch(self) -> FeedResult:
        if not self.api_key:
            raise FeedError("PhishTank API key not configured")
        # The bulk dump endpoint requires a registered application key and
        # is heavily rate-limited; fetch gzip CSV when a key exists.
        url = "https://data.phishtank.com/data/%s/online-valid.csv.gz" % self.api_key
        import gzip as _gzip
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=_FETCH_TIMEOUT) as resp:
                raw = resp.read(_MAX_FEED_BYTES + 1)
        except urllib.error.URLError as exc:
            raise FeedError(f"PhishTank fetch failed: {exc}") from exc
        if len(raw) > _MAX_FEED_BYTES:
            raise FeedError("PhishTank feed too large")
        try:
            text = _gzip.decompress(raw).decode("utf-8", errors="replace")
        except OSError:
            text = raw.decode("utf-8", errors="replace")

        result = FeedResult(source=self.name)
        seen: set[str] = set()
        import csv as _csv
        import io
        for row in _csv.reader(io.StringIO(text)):
            if not row or row[0] == "phish_id" or len(row) < 2:
                continue
            result.raw_lines += 1
            canon = canonical_url(row[1])
            if canon and canon not in seen:
                seen.add(canon)
                result.urls.append(canon)
        return result


def default_feeds(settings) -> list:
    """Instantiate the enabled feed adapters from settings."""
    feeds: list = [PhishingDatabaseFeed()]
    phishtank = PhishTankFeed(getattr(settings, "THREAT_INTEL_PHISHTANK_API_KEY", None))
    if phishtank.enabled:
        feeds.append(phishtank)
    return feeds


def now_monotonic() -> float:
    return time.monotonic()
