"""AVS License SDK — Desktop Demo Application (Tkinter).

A simple reference implementation showing how to integrate the
AVS License SDK into a desktop application.

Run:
    python -m packages.avs_license_sdk.demo

    or

    python packages/avs_license_sdk/demo.py
"""

from __future__ import annotations

import logging
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .client import LicenseClient
from .exceptions import LicenseError, NetworkUnavailableError, ValidationError
from .models import LicenseStatus


class LicenseDemoApp:
    """Tkinter demo application for the AVS License SDK."""

    def __init__(self, server_url: str = "http://localhost:8000") -> None:
        self._server_url = server_url
        self._client: LicenseClient | None = None
        self._root = tk.Tk()
        self._root.title("AVS License SDK — Demo")
        self._root.geometry("600x520")
        self._root.resizable(False, False)
        self._build_ui()

    def _build_ui(self) -> None:
        # ── Server URL ──────────────────────────────────────
        server_frame = ttk.LabelFrame(self._root, text="Server", padding=10)
        server_frame.pack(fill="x", padx=10, pady=5)

        ttk.Label(server_frame, text="URL:").grid(row=0, column=0, sticky="w")
        self._server_var = tk.StringVar(value=self._server_url)
        ttk.Entry(server_frame, textvariable=self._server_var, width=40).grid(row=0, column=1, padx=5)

        # ── Activation ──────────────────────────────────────
        activate_frame = ttk.LabelFrame(self._root, text="Activate License", padding=10)
        activate_frame.pack(fill="x", padx=10, pady=5)

        ttk.Label(activate_frame, text="License Key:").grid(row=0, column=0, sticky="w", pady=2)
        self._key_var = tk.StringVar()
        ttk.Entry(activate_frame, textvariable=self._key_var, width=40).grid(row=0, column=1, padx=5, pady=2)

        ttk.Label(activate_frame, text="Email:").grid(row=1, column=0, sticky="w", pady=2)
        self._email_var = tk.StringVar()
        ttk.Entry(activate_frame, textvariable=self._email_var, width=40).grid(row=1, column=1, padx=5, pady=2)

        ttk.Label(activate_frame, text="Device Name:").grid(row=2, column=0, sticky="w", pady=2)
        self._device_var = tk.StringVar()
        ttk.Entry(activate_frame, textvariable=self._device_var, width=40).grid(row=2, column=1, padx=5, pady=2)

        self._activate_btn = ttk.Button(activate_frame, text="Activate", command=self._on_activate)
        self._activate_btn.grid(row=3, column=0, columnspan=2, pady=10)

        # ── Status ──────────────────────────────────────────
        status_frame = ttk.LabelFrame(self._root, text="License Status", padding=10)
        status_frame.pack(fill="x", padx=10, pady=5)

        self._status_label = ttk.Label(status_frame, text="No license activated", font=("TkDefaultFont", 10, "bold"))
        self._status_label.pack(anchor="w")

        self._details_text = tk.Text(status_frame, height=8, width=60, state="disabled")
        self._details_text.pack(pady=5)

        # ── Actions ─────────────────────────────────────────
        actions_frame = ttk.Frame(self._root, padding=10)
        actions_frame.pack(fill="x", padx=10, pady=5)

        self._validate_btn = ttk.Button(actions_frame, text="Validate", command=self._on_validate, state="disabled")
        self._validate_btn.pack(side="left", padx=5)

        self._refresh_btn = ttk.Button(actions_frame, text="Refresh", command=self._on_refresh, state="disabled")
        self._refresh_btn.pack(side="left", padx=5)

        self._deactivate_btn = ttk.Button(actions_frame, text="Deactivate", command=self._on_deactivate, state="disabled")
        self._deactivate_btn.pack(side="left", padx=5)

        self._status_btn = ttk.Button(actions_frame, text="Get Status", command=self._on_get_status, state="disabled")
        self._status_btn.pack(side="left", padx=5)

    def _get_or_create_client(self) -> LicenseClient:
        if self._client is None:
            self._server_url = self._server_var.get().rstrip("/")
            self._client = LicenseClient(
                server_url=self._server_url,
                storage_dir=None,
                grace_days=7,
                log_level=logging.WARNING,
            )
        return self._client

    def _run_async(self, func: callable) -> None:
        """Run a function in a background thread to avoid blocking the UI."""
        self._root.config(cursor="watch")
        threading.Thread(target=self._run_async_wrapper, args=(func,), daemon=True).start()

    def _run_async_wrapper(self, func: callable) -> None:
        try:
            func()
        except Exception as exc:
            self._root.after(0, lambda: messagebox.showerror("Error", str(exc)))
        finally:
            self._root.after(0, lambda: self._root.config(cursor=""))

    def _on_activate(self) -> None:
        key = self._key_var.get().strip()
        email = self._email_var.get().strip()
        if not key or not email:
            messagebox.showwarning("Missing Data", "Please enter license key and email.")
            return

        def do_activate() -> None:
            client = self._get_or_create_client()
            info = client.activate(
                license_key=key,
                email=email,
                device_name=self._device_var.get().strip() or None,
            )
            self._root.after(0, lambda: self._update_status_ui(info))

        self._run_async(do_activate)

    def _on_validate(self) -> None:
        def do_validate() -> None:
            client = self._get_or_create_client()
            result = client.validate()
            self._root.after(0, lambda: self._update_status_from_result(result))

        self._run_async(do_validate)

    def _on_refresh(self) -> None:
        def do_refresh() -> None:
            client = self._get_or_create_client()
            info = client.refresh()
            self._root.after(0, lambda: self._update_status_ui(info))

        self._run_async(do_refresh)

    def _on_deactivate(self) -> None:
        if not messagebox.askyesno("Confirm", "Deactivate this license?"):
            return

        def do_deactivate() -> None:
            client = self._get_or_create_client()
            client.deactivate()
            self._root.after(0, self._clear_status_ui)

        self._run_async(do_deactivate)

    def _on_get_status(self) -> None:
        def do_status() -> None:
            client = self._get_or_create_client()
            result = client.get_status()
            self._root.after(0, lambda: self._update_status_from_result(result))

        self._run_async(do_status)

    def _update_status_ui(self, info) -> None:
        status_text = f"Status: {info.status.upper()}"
        self._status_label.config(text=status_text)

        details = (
            f"Edition:        {info.edition}\n"
            f"Expiry:         {info.expiry or 'Lifetime'}\n"
            f"Days Remaining: {info.days_remaining() or 'Unlimited'}\n"
            f"Devices Left:   {info.remaining_devices}\n"
            f"Last Validated: {info.last_validated or '—'}\n"
            f"Fingerprint:    {info.device_fingerprint[:16]}...\n"
        )
        self._details_text.config(state="normal")
        self._details_text.delete("1.0", tk.END)
        self._details_text.insert("1.0", details)
        self._details_text.config(state="disabled")

        self._enable_action_buttons()

    def _update_status_from_result(self, result) -> None:
        status_text = f"Status: {result.status.value.upper()}"
        if result.is_offline:
            status_text += " (OFFLINE)"
        self._status_label.config(text=status_text)

        details = (
            f"Edition:        {result.edition}\n"
            f"Expiry:         {result.expiry or 'Lifetime'}\n"
            f"Days Remaining: {result.days_remaining or 'Unlimited'}\n"
            f"Devices Left:   {result.remaining_devices}\n"
            f"Last Validated: {result.last_validated or '—'}\n"
            f"Offline:        {'Yes' if result.is_offline else 'No'}\n"
            f"Message:        {result.message}\n"
        )
        self._details_text.config(state="normal")
        self._details_text.delete("1.0", tk.END)
        self._details_text.insert("1.0", details)
        self._details_text.config(state="disabled")

        self._enable_action_buttons()

    def _clear_status_ui(self) -> None:
        self._status_label.config(text="No license activated")
        self._details_text.config(state="normal")
        self._details_text.delete("1.0", tk.END)
        self._details_text.config(state="disabled")
        self._disable_action_buttons()

    def _enable_action_buttons(self) -> None:
        self._validate_btn.config(state="normal")
        self._refresh_btn.config(state="normal")
        self._deactivate_btn.config(state="normal")
        self._status_btn.config(state="normal")

    def _disable_action_buttons(self) -> None:
        self._validate_btn.config(state="disabled")
        self._refresh_btn.config(state="disabled")
        self._deactivate_btn.config(state="disabled")
        self._status_btn.config(state="disabled")

    def run(self) -> None:
        # Try to load existing license on startup
        try:
            client = self._get_or_create_client()
            status = client.startup()
            if status.status in (LicenseStatus.ACTIVE, LicenseStatus.OFFLINE_GRACE):
                info = client._storage.load()
                if info:
                    self._key_var.set(info.license_key)
                    self._email_var.set(info.email)
                    self._device_var.set(info.device_name or "")
                    self._update_status_ui(info)
        except Exception:
            pass

        self._root.mainloop()

    def close(self) -> None:
        if self._client:
            self._client.close()


def main() -> None:
    server_url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
    app = LicenseDemoApp(server_url=server_url)
    try:
        app.run()
    finally:
        app.close()


if __name__ == "__main__":
    main()
