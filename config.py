"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    DEBUG = os.getenv("FLASK_DEBUG", "false").strip().lower() in ("1", "true", "yes")

    UPLOAD_DIR = BASE_DIR / os.getenv("UPLOAD_DIR", "uploads")
    TEMPLATE_DIR = BASE_DIR / os.getenv("TEMPLATE_DIR", "templates_json")
    GENERATED_DIR = BASE_DIR / os.getenv("GENERATED_DIR", "generated")
    FONTS_DIR = BASE_DIR / "get_verified" / "static" / "fonts"

    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "20")) * 1024 * 1024

    ALLOWED_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
    ALLOWED_CSV_EXTENSIONS = frozenset({".csv"})

    # SMTP defaults
    EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587") or "587")
    EMAIL_USER = os.getenv("EMAIL_USER", "").strip()
    EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
    EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "true").strip().lower() in ("1", "true", "yes")
    EMAIL_FROM_NAME = os.getenv("EMAIL_FROM_NAME", "Get Verified").strip()

    DEFAULT_EMAIL_SUBJECT = "Your Certificate"
    DEFAULT_EMAIL_BODY = (
        "Hello {name},\n\n"
        "Please find your certificate attached.\n\n"
        "Best regards,\n"
        "Get Verified"
    )
