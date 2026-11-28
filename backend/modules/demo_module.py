"""Seeded demo users for local development (created by seed_service).

Login UI no longer shows one-touch CTS/TCS buttons — use email + password
(and Super Admin SSO when configured).
"""
from __future__ import annotations

# (email, name, password, role, org slug)
DEMO_ACCOUNTS: list[tuple[str, str, str, str, str | None]] = [
    ("super@hexaware.com", "Hexaware Platform Admin", "Hexaware@123", "SUPER_ADMIN", None),
    ("admin@tcs.com", "Meera Krishnan", "Tcs@12345", "ORG_ADMIN", "tcs"),
    ("admin@cts.com", "Arjun Rao", "Cts@12345", "ORG_ADMIN", "cts"),
]

# Kept for seed tooling; not shown on the login page.
QUICK_ACCESS: dict[str, tuple[str, str]] = {
    "super@hexaware.com": ("Super Admin", "Hexaware platform console"),
    "admin@tcs.com": ("Org Admin · TCS", "Hexaware-managed AI"),
    "admin@cts.com": ("Org Admin · CTS", "Bring your own model"),
}
