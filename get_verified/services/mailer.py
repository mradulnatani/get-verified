"""SMTP email delivery with connection reuse, placeholders, and background jobs."""

from __future__ import annotations

import mimetypes
import re
import smtplib
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Any

from get_verified.services.storage import load_batch_meta, read_csv, save_batch_meta

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")

# In-memory job tracker keyed by batch_id
_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}


def is_valid_email(address: str) -> bool:
    return bool(address and _EMAIL_RE.match(address.strip()))


def render_template_text(template_str: str, row: dict[str, str]) -> str:
    """Substitute {column} placeholders safely without raising KeyError."""
    lower_map = {k.strip().lower(): v for k, v in row.items()}

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key in row:
            return row[key]
        if key.lower() in lower_map:
            return lower_map[key.lower()]
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, template_str or "")


def _validate_smtp_config(smtp_config: dict[str, Any]) -> None:
    missing = [
        name
        for name, val in (
            ("EMAIL_HOST", smtp_config.get("host")),
            ("EMAIL_PORT", smtp_config.get("port")),
            ("EMAIL_USER", smtp_config.get("user")),
            ("EMAIL_PASSWORD", smtp_config.get("password")),
        )
        if not val
    ]
    if missing:
        raise ValueError(f"Missing SMTP configuration in .env: {', '.join(missing)}")


def _connect_smtp(smtp_config: dict[str, Any]) -> smtplib.SMTP:
    host = smtp_config["host"]
    port = int(smtp_config["port"])
    use_tls = bool(smtp_config.get("use_tls", True))
    timeout = int(smtp_config.get("timeout", 20))

    if use_tls:
        client = smtplib.SMTP(host, port, timeout=timeout)
        client.ehlo()
        client.starttls()
        client.ehlo()
    else:
        client = smtplib.SMTP_SSL(host, port, timeout=timeout)

    client.login(smtp_config["user"], smtp_config["password"])
    return client


def _build_message(
    smtp_config: dict[str, Any],
    to_email: str,
    subject: str,
    body: str,
    attachment_path: Path,
    attachment_name: str,
) -> EmailMessage:
    msg = EmailMessage()
    from_addr = smtp_config["user"]
    from_name = smtp_config.get("from_name", "").strip()
    msg["From"] = formataddr((from_name, from_addr)) if from_name else from_addr
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    mime_type, _ = mimetypes.guess_type(attachment_path.name)
    maintype, subtype = (mime_type or "application/octet-stream").split("/", 1)
    msg.add_attachment(
        attachment_path.read_bytes(),
        maintype=maintype,
        subtype=subtype,
        filename=attachment_name,
    )
    return msg


def _clean_attachment_name(recipient_name: str, original_filename: str) -> str:
    ext = Path(original_filename).suffix.lower() or ".png"
    safe = re.sub(r"[^A-Za-z0-9]+", "_", (recipient_name or "").strip()).strip("_").lower()
    if safe:
        return f"{safe[:40]}_certificate{ext}"
    return f"certificate_{original_filename}"


def send_test_email(
    batch_dir: Path,
    meta: dict[str, Any],
    to_email: str,
    subject_tpl: str,
    body_tpl: str,
    smtp_config: dict[str, Any],
) -> None:
    """Send row 0 as a test email to verify layout and SMTP credentials."""
    if not is_valid_email(to_email):
        raise ValueError("Please provide a valid test email address.")
    _validate_smtp_config(smtp_config)

    items = meta.get("items") or []
    if not items:
        raise ValueError("Batch contains no generated certificates.")

    first = items[0]
    row: dict[str, str] = {}
    csv_path = batch_dir / "data.csv"
    if csv_path.exists():
        _, rows = read_csv(csv_path)
        if rows:
            row = rows[0]

    subject = "[TEST] " + render_template_text(subject_tpl, row)
    body = render_template_text(body_tpl, row)
    attachment_path = batch_dir / first["filename"]
    if not attachment_path.exists():
        raise ValueError("Generated file missing on disk.")

    msg = _build_message(
        smtp_config,
        to_email.strip(),
        subject,
        body,
        attachment_path,
        _clean_attachment_name(first.get("recipient_name", ""), first["filename"]),
    )

    client = _connect_smtp(smtp_config)
    try:
        client.send_message(msg)
    finally:
        try:
            client.quit()
        except Exception:
            pass


def get_job_status(batch_id: str) -> dict[str, Any] | None:
    with _JOBS_LOCK:
        job = _JOBS.get(batch_id)
        return dict(job) if job else None


def start_batch_email_job(
    generated_dir: Path,
    batch_id: str,
    smtp_config: dict[str, Any],
    subject_tpl: str,
    body_tpl: str,
    email_column: str = "",
    retry_only_failed: bool = False,
) -> dict[str, Any]:
    """Kick off batch email delivery in a background thread."""
    _validate_smtp_config(smtp_config)

    with _JOBS_LOCK:
        existing = _JOBS.get(batch_id)
        if existing and existing.get("running"):
            raise RuntimeError("Email delivery is already running for this batch.")

        meta = load_batch_meta(generated_dir, batch_id)
        targets = [
            item
            for item in meta.get("items", [])
            if (retry_only_failed and item.get("status") == "failed")
            or (not retry_only_failed and item.get("status") != "sent")
        ]
        if not targets:
            raise ValueError("No eligible recipients to send (all already sent or none failed).")

        job_state = {
            "running": True,
            "total": len(targets),
            "processed": 0,
            "sent": 0,
            "failed": 0,
            "started_at": int(time.time()),
            "finished_at": None,
            "error": None,
        }
        _JOBS[batch_id] = job_state

    worker = threading.Thread(
        target=_run_batch_email_worker,
        args=(generated_dir, batch_id, smtp_config, subject_tpl, body_tpl, email_column, retry_only_failed),
        daemon=True,
    )
    worker.start()
    return dict(job_state)


def _run_batch_email_worker(
    generated_dir: Path,
    batch_id: str,
    smtp_config: dict[str, Any],
    subject_tpl: str,
    body_tpl: str,
    email_column: str,
    retry_only_failed: bool,
) -> None:
    batch_dir = generated_dir / batch_id
    meta = load_batch_meta(generated_dir, batch_id)
    csv_path = batch_dir / "data.csv"
    rows: list[dict[str, str]] = []
    if csv_path.exists():
        _, rows = read_csv(csv_path)

    effective_email_col = email_column or meta.get("email_column", "")
    if effective_email_col:
        meta["email_column"] = effective_email_col
    meta["last_subject"] = subject_tpl
    meta["last_body"] = body_tpl

    smtp_client: smtplib.SMTP | None = None
    try:
        smtp_client = _connect_smtp(smtp_config)

        for item in meta.get("items", []):
            status = item.get("status", "pending")
            if retry_only_failed and status != "failed":
                continue
            if not retry_only_failed and status == "sent":
                continue

            idx = item["index"]
            row = rows[idx] if idx < len(rows) else {}
            recipient = (row.get(effective_email_col) or item.get("email") or "").strip()
            item["email"] = recipient

            if not is_valid_email(recipient):
                item["status"] = "failed"
                item["error"] = "Invalid or missing email address"
                _bump_job(batch_id, failed=1)
                save_batch_meta(batch_dir, meta)
                continue

            attachment_path = batch_dir / item["filename"]
            if not attachment_path.exists():
                item["status"] = "failed"
                item["error"] = "Generated certificate file not found"
                _bump_job(batch_id, failed=1)
                save_batch_meta(batch_dir, meta)
                continue

            subject = render_template_text(subject_tpl, row)
            body = render_template_text(body_tpl, row)
            msg = _build_message(
                smtp_config,
                recipient,
                subject,
                body,
                attachment_path,
                _clean_attachment_name(item.get("recipient_name", ""), item["filename"]),
            )

            try:
                smtp_client.send_message(msg)
                item["status"] = "sent"
                item["sent_at"] = int(time.time())
                item["error"] = None
                _bump_job(batch_id, sent=1)
            except (smtplib.SMTPServerDisconnected, smtplib.SMTPException) as exc:
                # Attempt one reconnect on dropped connection
                if isinstance(exc, smtplib.SMTPServerDisconnected):
                    try:
                        smtp_client = _connect_smtp(smtp_config)
                        smtp_client.send_message(msg)
                        item["status"] = "sent"
                        item["sent_at"] = int(time.time())
                        item["error"] = None
                        _bump_job(batch_id, sent=1)
                    except Exception as retry_exc:
                        item["status"] = "failed"
                        item["error"] = str(retry_exc)
                        _bump_job(batch_id, failed=1)
                else:
                    item["status"] = "failed"
                    item["error"] = str(exc)
                    _bump_job(batch_id, failed=1)

            save_batch_meta(batch_dir, meta)

    except Exception as fatal:
        with _JOBS_LOCK:
            if batch_id in _JOBS:
                _JOBS[batch_id]["error"] = str(fatal)
    finally:
        if smtp_client is not None:
            try:
                smtp_client.quit()
            except Exception:
                pass
        with _JOBS_LOCK:
            if batch_id in _JOBS:
                _JOBS[batch_id]["running"] = False
                _JOBS[batch_id]["finished_at"] = int(time.time())


def _bump_job(batch_id: str, sent: int = 0, failed: int = 0) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(batch_id)
        if not job:
            return
        job["processed"] += sent + failed
        job["sent"] += sent
        job["failed"] += failed
