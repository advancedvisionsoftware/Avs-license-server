"""Threat-intel bundle pipeline for AVS Scam Shield.

Builds a compact, Ed25519-signed threat-intelligence bundle from upstream
feeds (Phishing.Database, manual indicators, future providers) and serves
it to AVS desktop clients over a public CDN-friendly endpoint.

The bundle format and canonicalisation scheme in ``canonical.py`` MUST stay
byte-identical with the desktop implementation in
``avs_backend.threat_intel.domains`` — the desktop verifies the signature
over the canonical JSON bytes.
"""
