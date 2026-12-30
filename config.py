"""Application configuration.

Every value can be overridden with an environment variable (see .env.example),
so the same code runs on your laptop (SQLite) and on a server (PostgreSQL + SMTP).
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    # --- Core Flask ---
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'elibrary.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- Library business rules ---
    LOAN_PERIOD_DAYS = int(os.environ.get("LOAN_PERIOD_DAYS", 14))
    MAX_LOANS_PER_MEMBER = int(os.environ.get("MAX_LOANS_PER_MEMBER", 3))
    MAX_RENEWALS = int(os.environ.get("MAX_RENEWALS", 1))
    FINE_PER_DAY = float(os.environ.get("FINE_PER_DAY", 5))          # rupees per day
    RESERVATION_HOLD_DAYS = int(os.environ.get("RESERVATION_HOLD_DAYS", 2))
    REMIND_BEFORE_DAYS = int(os.environ.get("REMIND_BEFORE_DAYS", 2))  # "due soon" email

    # --- Email (SMTP). Leave MAIL_SERVER empty to log emails to the console
    #     instead of sending them - handy while developing / demoing.
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", 587))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "1") == "1"
    MAIL_FROM = os.environ.get("MAIL_FROM", "library@example.com")
    MAIL_SUPPRESS_SEND = os.environ.get("MAIL_SUPPRESS_SEND", "1") == "1"

    # --- Generated artefacts (QR codes, barcodes) ---
    GENERATED_DIR = BASE_DIR / "library" / "static" / "generated"
