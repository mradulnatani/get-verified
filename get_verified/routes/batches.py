"""Batch generation, history dashboard, preview, and ZIP download routes."""

from __future__ import annotations

import shutil
import time
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    url_for,
)

from get_verified.services.renderer import build_batch_zip, render_batch
from get_verified.services.storage import (
    StorageError,
    create_batch_dir,
    delete_batch,
    detect_email_column,
    detect_name_column,
    get_batch_dir,
    get_latest_batch_id,
    list_batches,
    load_batch_meta,
    load_template,
    read_csv,
    resolve_safe_path,
    save_batch_meta,
)

batches_bp = Blueprint("batches", __name__)


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


@batches_bp.route("/batches")
def batches_list():
    items = list_batches(current_app.config["GENERATED_DIR"])
    for item in items:
        item["created_label"] = _fmt_ts(item.get("created_at"))
    return render_template("batches.html", batches=items)


@batches_bp.route("/batches/<batch_id>/delete", methods=["POST"])
def delete_batch_view(batch_id: str):
    try:
        delete_batch(current_app.config["GENERATED_DIR"], batch_id)
        flash("Batch deleted.", "success")
    except StorageError as exc:
        flash(str(exc), "error")
    return redirect(url_for("batches.batches_list"))


@batches_bp.route("/preview")
def preview_latest():
    latest_id = get_latest_batch_id(current_app.config["GENERATED_DIR"])
    if not latest_id:
        flash("No generated batches yet. Create one in the editor.", "info")
        return redirect(url_for("batches.batches_list"))
    return redirect(url_for("batches.preview_batch", batch_id=latest_id))


@batches_bp.route("/preview/<batch_id>")
def preview_batch(batch_id: str):
    try:
        meta = load_batch_meta(current_app.config["GENERATED_DIR"], batch_id)
    except StorageError as exc:
        abort(404, description=str(exc))

    items = meta.get("items") or []
    counts = {
        "total": len(items),
        "sent": sum(1 for i in items if i.get("status") == "sent"),
        "failed": sum(1 for i in items if i.get("status") == "failed"),
        "pending": sum(1 for i in items if i.get("status", "pending") == "pending"),
    }
    smtp_configured = bool(
        current_app.config.get("EMAIL_HOST")
        and current_app.config.get("EMAIL_USER")
        and current_app.config.get("EMAIL_PASSWORD")
    )

    return render_template(
        "preview.html",
        meta=meta,
        batch_id=batch_id,
        counts=counts,
        smtp_configured=smtp_configured,
        default_subject=meta.get("last_subject") or current_app.config["DEFAULT_EMAIL_SUBJECT"],
        default_body=meta.get("last_body") or current_app.config["DEFAULT_EMAIL_BODY"],
        created_label=_fmt_ts(meta.get("created_at")),
    )


@batches_bp.route("/generated/<batch_id>/<path:filename>")
def serve_generated(batch_id: str, filename: str):
    try:
        batch_dir = get_batch_dir(current_app.config["GENERATED_DIR"], batch_id)
        target = resolve_safe_path(batch_dir, filename)
    except StorageError:
        abort(400, description="Invalid file request.")
    if not target.exists() or not target.is_file():
        abort(404, description="Generated file not found.")
    return send_from_directory(batch_dir, target.name)


@batches_bp.route("/batches/<batch_id>/file/<path:filename>")
def download_single(batch_id: str, filename: str):
    try:
        batch_dir = get_batch_dir(current_app.config["GENERATED_DIR"], batch_id)
        target = resolve_safe_path(batch_dir, filename)
    except StorageError:
        abort(400, description="Invalid file request.")
    if not target.exists() or not target.is_file():
        abort(404, description="Generated file not found.")
    return send_from_directory(batch_dir, target.name, as_attachment=True)


@batches_bp.route("/batches/<batch_id>/download")
def download_zip(batch_id: str):
    try:
        generated_dir = current_app.config["GENERATED_DIR"]
        batch_dir = get_batch_dir(generated_dir, batch_id)
        meta = load_batch_meta(generated_dir, batch_id)
    except StorageError as exc:
        abort(404, description=str(exc))

    filenames = [item["filename"] for item in meta.get("items", []) if item.get("filename")]
    if not filenames:
        abort(404, description="No files found in this batch.")

    buf = build_batch_zip(batch_dir, filenames)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"{batch_id}.zip",
    )


# ---------------------------------------------------------------------------
# JSON API
# ---------------------------------------------------------------------------

@batches_bp.route("/api/batches", methods=["POST"])
def api_generate_batch():
    payload = request.get_json(silent=True) or {}
    template_id = str(payload.get("template_id") or "").strip()
    csv_override = str(payload.get("csv") or "").strip()
    output_format = str(payload.get("output_format") or "png").strip().lower()
    if output_format not in ("png", "pdf"):
        output_format = "png"

    if not template_id:
        return jsonify({"status": "error", "message": "template_id is required."}), 400

    upload_dir = current_app.config["UPLOAD_DIR"]
    template_dir = current_app.config["TEMPLATE_DIR"]
    generated_dir = current_app.config["GENERATED_DIR"]

    try:
        template = load_template(template_dir, template_id)
        image_file = template.get("image", "")
        csv_file = csv_override or template.get("csv", "")
        if not image_file or not csv_file:
            raise StorageError("Template must specify both an image and a CSV file.")

        image_path = resolve_safe_path(upload_dir, image_file)
        csv_path = resolve_safe_path(upload_dir, csv_file)
        if not image_path.exists():
            raise StorageError(f"Base image not found: {image_file}")
        columns, rows = read_csv(csv_path)
        if not rows:
            raise StorageError("CSV file has no data rows.")
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    email_col = detect_email_column(columns)
    name_col = detect_name_column(columns)
    batch_id, batch_dir = create_batch_dir(generated_dir, template_id)

    try:
        # Snapshot inputs so batch stays self-contained even if uploads change
        shutil.copy2(csv_path, batch_dir / "data.csv")
        src_tpl_path = resolve_safe_path(template_dir, f"{template_id}.json")
        if src_tpl_path.exists():
            shutil.copy2(src_tpl_path, batch_dir / "template.json")

        items = render_batch(
            image_path=image_path,
            placements=template.get("placements") or [],
            rows=rows,
            out_dir=batch_dir,
            fonts_dir=current_app.config["FONTS_DIR"],
            output_format=output_format,
            name_column=name_col,
            email_column=email_col,
        )
    except Exception as exc:
        shutil.rmtree(batch_dir, ignore_errors=True)
        return jsonify({"status": "error", "message": f"Generation failed: {exc}"}), 500

    meta = {
        "id": batch_id,
        "template_id": template_id,
        "template_name": template.get("name", template_id),
        "image": image_file,
        "csv": csv_file,
        "output_format": output_format,
        "columns": columns,
        "email_column": email_col or "",
        "name_column": name_col or "",
        "created_at": int(time.time()),
        "items": items,
    }
    save_batch_meta(batch_dir, meta)

    return (
        jsonify(
            {
                "status": "ok",
                "batch_id": batch_id,
                "count": len(items),
                "preview_url": url_for("batches.preview_batch", batch_id=batch_id),
            }
        ),
        201,
    )


@batches_bp.route("/api/batches/<batch_id>", methods=["GET"])
def api_get_batch(batch_id: str):
    try:
        meta = load_batch_meta(current_app.config["GENERATED_DIR"], batch_id)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    return jsonify({"status": "ok", "batch": meta})


@batches_bp.route("/api/batches/<batch_id>", methods=["DELETE"])
def api_delete_batch(batch_id: str):
    try:
        delete_batch(current_app.config["GENERATED_DIR"], batch_id)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    return jsonify({"status": "ok"})
