"""Email dispatch, progress tracking, test-email, and retry routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from get_verified.services.mailer import (
    get_job_status,
    send_test_email,
    start_batch_email_job,
)
from get_verified.services.storage import (
    StorageError,
    get_batch_dir,
    load_batch_meta,
)

emails_bp = Blueprint("emails", __name__)


def _smtp_config() -> dict:
    cfg = current_app.config
    return {
        "host": cfg.get("EMAIL_HOST", ""),
        "port": cfg.get("EMAIL_PORT", 587),
        "user": cfg.get("EMAIL_USER", ""),
        "password": cfg.get("EMAIL_PASSWORD", ""),
        "use_tls": cfg.get("EMAIL_USE_TLS", True),
        "from_name": cfg.get("EMAIL_FROM_NAME", "Get Verified"),
    }


@emails_bp.route("/api/batches/<batch_id>/send-emails", methods=["POST"])
def api_send_batch_emails(batch_id: str):
    payload = request.get_json(silent=True) or {}
    subject = str(payload.get("subject") or current_app.config["DEFAULT_EMAIL_SUBJECT"]).strip()
    body = str(payload.get("body") or current_app.config["DEFAULT_EMAIL_BODY"])
    email_column = str(payload.get("email_column") or "").strip()
    retry_failed = bool(payload.get("retry_failed", False))

    generated_dir = current_app.config["GENERATED_DIR"]
    try:
        # Validate batch exists before starting background job
        get_batch_dir(generated_dir, batch_id)
        job = start_batch_email_job(
            generated_dir=generated_dir,
            batch_id=batch_id,
            smtp_config=_smtp_config(),
            subject_tpl=subject,
            body_tpl=body,
            email_column=email_column,
            retry_only_failed=retry_failed,
        )
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    except RuntimeError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    return jsonify({"status": "ok", "job": job}), 202


@emails_bp.route("/api/batches/<batch_id>/email-status", methods=["GET"])
def api_email_status(batch_id: str):
    try:
        meta = load_batch_meta(current_app.config["GENERATED_DIR"], batch_id)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404

    items = meta.get("items") or []
    counts = {
        "total": len(items),
        "sent": sum(1 for i in items if i.get("status") == "sent"),
        "failed": sum(1 for i in items if i.get("status") == "failed"),
        "pending": sum(1 for i in items if i.get("status", "pending") == "pending"),
    }
    return jsonify(
        {
            "status": "ok",
            "job": get_job_status(batch_id),
            "counts": counts,
            "items": [
                {
                    "index": i.get("index"),
                    "status": i.get("status", "pending"),
                    "email": i.get("email", ""),
                    "error": i.get("error"),
                }
                for i in items
            ],
        }
    )


@emails_bp.route("/api/batches/<batch_id>/test-email", methods=["POST"])
def api_test_email(batch_id: str):
    payload = request.get_json(silent=True) or {}
    to_email = str(payload.get("to_email") or "").strip()
    subject = str(payload.get("subject") or current_app.config["DEFAULT_EMAIL_SUBJECT"]).strip()
    body = str(payload.get("body") or current_app.config["DEFAULT_EMAIL_BODY"])

    generated_dir = current_app.config["GENERATED_DIR"]
    try:
        batch_dir = get_batch_dir(generated_dir, batch_id)
        meta = load_batch_meta(generated_dir, batch_id)
        send_test_email(batch_dir, meta, to_email, subject, body, _smtp_config())
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"status": "error", "message": f"SMTP error: {exc}"}), 502

    return jsonify({"status": "ok", "message": f"Test email sent to {to_email}."})
