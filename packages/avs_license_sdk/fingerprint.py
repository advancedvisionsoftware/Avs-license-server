"""Hardware fingerprint generation for the AVS License SDK.

Collects multiple hardware identifiers (Machine GUID, BIOS UUID, CPU ID,
Disk Serial, Motherboard Serial), hashes them with SHA-256, and returns
a stable, opaque fingerprint string. Raw hardware identifiers are never
transmitted.
"""

from __future__ import annotations

import hashlib
import logging
import platform
import subprocess
import uuid

logger = logging.getLogger("avs_license_sdk.fingerprint")


def _safe_run(cmd: list[str]) -> str:
    """Run a command and return stripped stdout, or empty string on failure."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=0x08000000 if platform.system() == "Windows" else 0,
        )
        return result.stdout.strip()
    except Exception:
        return ""


def _get_machine_guid() -> str:
    """Get Windows Machine GUID from registry."""
    if platform.system() != "Windows":
        return ""
    val = _safe_run([
        "reg", "query",
        r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Cryptography",
        "/v", "MachineGuid",
    ])
    if val:
        for line in val.splitlines():
            if "MachineGuid" in line:
                parts = line.split()
                if len(parts) >= 3:
                    return parts[-1]
    return ""


def _get_bios_uuid() -> str:
    """Get BIOS UUID via wmic (Windows) or dmidecode (Linux)."""
    if platform.system() == "Windows":
        return _safe_run(["wmic", "csproduct", "get", "UUID"]).replace("UUID", "").strip()
    return _safe_run(["dmidecode", "-s", "system-uuid"])


def _get_cpu_id() -> str:
    """Get CPU processor ID."""
    if platform.system() == "Windows":
        return _safe_run(["wmic", "cpu", "get", "ProcessorId"]).replace("ProcessorId", "").strip()
    return platform.processor()


def _get_disk_serial() -> str:
    """Get primary disk serial number."""
    if platform.system() == "Windows":
        return _safe_run(["wmic", "diskdrive", "get", "SerialNumber"]).replace("SerialNumber", "").strip().splitlines()[0] if _safe_run(["wmic", "diskdrive", "get", "SerialNumber"]) else ""
    return ""


def _get_motherboard_serial() -> str:
    """Get motherboard serial number."""
    if platform.system() == "Windows":
        return _safe_run(["wmic", "baseboard", "get", "SerialNumber"]).replace("SerialNumber", "").strip()
    return ""


def _get_mac_address() -> str:
    """Get MAC address as a fallback identifier."""
    return str(uuid.getnode())


def generate_fingerprint() -> str:
    """Generate a stable SHA-256 hardware fingerprint.

    Collects available hardware identifiers, concatenates them, and
    returns a hex digest. The raw identifiers are never exposed.

    Returns:
        A 64-character hex string fingerprint.
    """
    components: list[str] = []

    guid = _get_machine_guid()
    if guid:
        components.append(f"guid={guid}")
        logger.debug("Collected Machine GUID")

    bios = _get_bios_uuid()
    if bios:
        components.append(f"bios={bios}")
        logger.debug("Collected BIOS UUID")

    cpu = _get_cpu_id()
    if cpu:
        components.append(f"cpu={cpu}")
        logger.debug("Collected CPU ID")

    disk = _get_disk_serial()
    if disk:
        components.append(f"disk={disk}")
        logger.debug("Collected Disk Serial")

    mb = _get_motherboard_serial()
    if mb:
        components.append(f"mb={mb}")
        logger.debug("Collected Motherboard Serial")

    mac = _get_mac_address()
    components.append(f"mac={mac}")

    raw = "|".join(sorted(components))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_fingerprint_for_testing(components: dict[str, str]) -> str:
    """Generate a fingerprint from explicit components (for testing).

    Args:
        components: Dict of identifier name to value.

    Returns:
        A 64-character hex string fingerprint.
    """
    parts = [f"{k}={v}" for k, v in sorted(components.items())]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
