"""Shared URL canonicalisation + hashing for AVS threat-intel bundles.

This module is mirrored, byte-for-byte in behaviour, by the desktop
implementation in ``avs_backend/threat_intel/domains.py``. Any change here
must be ported there (and vice-versa) or clients will compute different
hashes and silently stop matching feed entries.

Canonical URL rules (v1):
  1. Strip whitespace. If no ``scheme://`` prefix, assume ``http://``.
  2. Lowercase scheme and host; strip a trailing dot from the host.
  3. IDN-encode the host to punycode (stdlib ``idna`` codec).
  4. Drop default ports (http:80, https:443); keep any other port.
  5. Drop user-info (``user:pass@``) and the fragment.
  6. Empty path normalises to ``/``; the path itself is left untouched.
  7. The query string is kept verbatim for the full form; a second,
     query-stripped variant is produced for tracking-param-tolerant matching.

Hashes are ``base64url(sha256(tag + value)[:16])`` where ``tag`` is
``b"u:"`` for URLs and ``b"h:"`` for hosts — 16 bytes gives ~96 bits of
collision resistance, far beyond what a ~1M-entry dataset needs, while
keeping the bundle small.
"""

from __future__ import annotations

import base64
import hashlib
import re
from urllib.parse import urlsplit

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")

_DEFAULT_PORTS = {"http": 80, "https": 443, "ftp": 21}

# Prefixes mixed into the digest so a host hash can never collide with a
# URL hash even if the inputs coincide.
_URL_TAG = b"u:"
_HOST_TAG = b"h:"

# 6-byte digest prefix (48 bits, base64-encodes to exactly 8 chars).
# At ~1M entries the expected collision rate is ~1 in 10^9 checks —
# the same prefix-matching approach Google Safe Browsing uses.
HASH_BYTES = 6


def _idna(host: str) -> str:
    """Encode a Unicode host to punycode labels. Best-effort per label."""
    if not host:
        return host
    try:
        return host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        # Encode label-by-label; drop labels that fail.
        out = []
        for label in host.split("."):
            try:
                out.append(label.encode("idna").decode("ascii"))
            except UnicodeError:
                continue
        return ".".join(out).lower()


def host_key(host: str) -> str:
    """Canonical host key: lowercase, no trailing dot, punycode, no port."""
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return ""
    # Bracketed IPv6 and "host:port" forms — urlsplit already strips the
    # port when callers pass a URL through canonical_url; for raw strings
    # we only split on ':' when there is exactly one (not IPv6).
    if host.count(":") == 1 and not host.startswith("["):
        maybe_host, _, maybe_port = host.partition(":")
        if maybe_port.isdigit():
            host = maybe_host
    return _idna(host)


def canonical_url(raw: str, include_query: bool = True) -> str:
    """Return the canonical URL string, or ``""`` if unparseable."""
    u = (raw or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        u = "http:" + u  # scheme-relative URL
    elif not _SCHEME_RE.match(u):
        u = "http://" + u
    try:
        sp = urlsplit(u)
        scheme = (sp.scheme or "http").lower()
        host = host_key(sp.hostname or "")
        if not host:
            return ""
        try:
            port = sp.port
        except ValueError:
            port = None
        netloc = host
        if port is not None and port != _DEFAULT_PORTS.get(scheme):
            netloc = f"{host}:{port}"
        path = sp.path or "/"
        out = f"{scheme}://{netloc}{path}"
        if include_query and sp.query:
            out += f"?{sp.query}"
        return out
    except Exception:
        return ""


def url_digest(canonical: str) -> bytes:
    """Raw 6-byte digest of a canonical URL (bundle wire format)."""
    return hashlib.sha256(_URL_TAG + canonical.encode("utf-8")).digest()[:HASH_BYTES]


def host_digest(host: str) -> bytes:
    """Raw 6-byte digest of a host (input normalised via host_key)."""
    host = host_key(host)
    return hashlib.sha256(_HOST_TAG + host.encode("utf-8")).digest()[:HASH_BYTES]


def url_hash(canonical: str) -> str:
    """base64url of :func:`url_digest` — convenience for tests/debug."""
    return base64.urlsafe_b64encode(url_digest(canonical)).decode("ascii")


def host_hash(host: str) -> str:
    """base64url of :func:`host_digest` — convenience for tests/debug."""
    return base64.urlsafe_b64encode(host_digest(host)).decode("ascii")


def pack_digests(digests) -> str:
    """Sort raw digests and base64-encode the concatenation.

    Sorted binary packing lets clients bisect a flat blob (~6 bytes per
    entry) instead of holding ~60 MB of Python strings.
    """
    blob = b"".join(sorted(digests))
    return base64.b64encode(blob).decode("ascii")


def urlsplit_host(canonical: str) -> str:
    """Extract the host key from an already-canonical URL."""
    try:
        return host_key(urlsplit(canonical).hostname or "")
    except Exception:
        return ""


def url_lookup_digests(raw: str) -> set[bytes]:
    """All URL-digest variants to check for a user-supplied URL.

    The full canonical form (with query) plus the query-stripped form,
    so tracking parameters added by the attacker don't evade a match.
    """
    digests: set[bytes] = set()
    full = canonical_url(raw, include_query=True)
    if full:
        digests.add(url_digest(full))
        bare = canonical_url(raw, include_query=False)
        if bare != full:
            digests.add(url_digest(bare))
    return digests
