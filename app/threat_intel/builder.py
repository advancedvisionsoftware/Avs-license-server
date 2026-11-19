"""Bundle builder — merges feed snapshots + manual indicators into a
canonical, Ed25519-signed JSON bundle for AVS desktop clients.

Bundle format v1 (the signed bytes are ``dumps_canonical`` output)::

    {
      "format": "avs-threat-intel",
      "format_version": 1,
      "version": <monotonic int>,
      "issued_at": "<iso>",
      "expires_at": "<iso>",
      "sources": {"<name>": {"fetched_at": str, "url_count": n, "host_count": m}},
      "url_hashes": ["<b64url>", ...],   // sorted, unique
      "host_hashes": ["<b64url>", ...]   // sorted, unique
    }

Signature: Ed25519 over the canonical JSON bytes (sorted keys, compact
separators, UTF-8). The payload is gzip-compressed for transport and
storage; the signature always covers the UNCOMPRESSED bytes.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.threat_intel.canonical import (
    canonical_url,
    host_digest,
    host_key,
    pack_digests,
    url_digest,
    urlsplit_host,
)

BUNDLE_FORMAT = "avs-threat-intel"
BUNDLE_FORMAT_VERSION = 1
BUNDLE_TTL = timedelta(hours=48)


def dumps_canonical(bundle: dict) -> bytes:
    """Serialise the bundle to its canonical signed-byte form."""
    return json.dumps(bundle, sort_keys=True, separators=(",", ":")).encode("utf-8")


def load_signing_key(pem: str) -> Ed25519PrivateKey:
    """Load an Ed25519 private key from PEM text (env-var friendly)."""
    raw = pem.strip()
    # Allow env values that stored the PEM with literal \n sequences.
    if "\\n" in raw:
        raw = raw.replace("\\n", "\n")
    key = serialization.load_pem_private_key(raw.encode("utf-8"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("THREAT_INTEL_PRIVATE_KEY must be an Ed25519 private key")
    return key


def collect_digests(
    snapshots: list[tuple[str, datetime, list[str], list[str]]],
    indicators: list[tuple[str, str]],
) -> tuple[set[bytes], set[bytes], dict[str, dict]]:
    """Merge all sources into digest sets.

    ``snapshots``  — (source_name, fetched_at, urls, hosts) tuples
    ``indicators`` — (kind, value) where kind is 'url' or 'host'

    Returns ``(url_digests, host_digests, sources_meta)``.
    """
    url_digests: set[bytes] = set()
    host_digests: set[bytes] = set()
    sources: dict[str, dict] = {}

    # Pass 1 — all host indicators first, so pass 2 can drop URL entries
    # whose host is already covered (host-level match flags them anyway).
    pending_urls: list[str] = []
    for name, fetched_at, urls, hosts in snapshots:
        for h in hosts:
            hk = host_key(h)
            if hk:
                host_digests.add(host_digest(hk))
        for u in urls:
            canon = canonical_url(u)
            if canon:
                pending_urls.append(canon)
        sources[name] = {
            "fetched_at": fetched_at.isoformat(),
            "url_count": len(urls),
            "host_count": len(hosts),
        }

    # Pass 2 — URL digests only where the host isn't already flagged.
    # This keeps the bundle small: phishing links on dedicated-bad hosts
    # are covered by the host match; what remains is high-value precision
    # for phishing pages hosted on clean/shared infrastructure.
    for canon in pending_urls:
        url_host = urlsplit_host(canon)
        if url_host and host_digest(url_host) in host_digests:
            continue
        url_digests.add(url_digest(canon))
        bare = canon.split("?", 1)[0]
        if bare != canon:
            url_digests.add(url_digest(bare))

    for kind, value in indicators:
        if kind == "url":
            canon = canonical_url(value)
            if canon:
                url_digests.add(url_digest(canon))
        elif kind == "host":
            hk = host_key(value)
            if hk:
                host_digests.add(host_digest(hk))

    return url_digests, host_digests, sources


def indicator_sha256(url_digests: set[bytes], host_digests: set[bytes]) -> str:
    """Content hash of the merged indicator set — used to detect
    unchanged feeds and skip redundant publishes."""
    h = hashlib.sha256()
    h.update(b"".join(sorted(url_digests)))
    h.update(b"|")
    h.update(b"".join(sorted(host_digests)))
    return h.hexdigest()


def build_bundle(
    *,
    version: int,
    url_digests: set[bytes],
    host_digests: set[bytes],
    sources: dict[str, dict],
    private_key: Ed25519PrivateKey,
    now: datetime | None = None,
) -> tuple[dict, bytes, bytes, str]:
    """Serialise + sign a bundle from pre-collected digest sets.

    Returns ``(bundle_dict, canonical_json, gzipped_json, signature_hex)``.
    """
    now = now or datetime.now(timezone.utc)

    bundle = {
        "format": BUNDLE_FORMAT,
        "format_version": BUNDLE_FORMAT_VERSION,
        "version": version,
        "issued_at": now.isoformat(),
        "expires_at": (now + BUNDLE_TTL).isoformat(),
        "sources": dict(sorted(sources.items())),
        "url_count": len(url_digests),
        "host_count": len(host_digests),
        "url_hashes_b64": pack_digests(url_digests),
        "host_hashes_b64": pack_digests(host_digests),
    }

    canonical = dumps_canonical(bundle)
    signature_hex = private_key.sign(canonical).hex()
    gz = gzip.compress(canonical, compresslevel=9)
    return bundle, canonical, gz, signature_hex


def bundle_sha256(gz: bytes) -> str:
    """SHA-256 of the gzipped payload — used for the ETag."""
    return hashlib.sha256(gz).hexdigest()
