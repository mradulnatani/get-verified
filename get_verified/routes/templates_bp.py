"""Template CRUD and visual certificate editor routes."""

from __future__ import annotations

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
    Response,
    url_for,
)

from get_verified.services.renderer import render_preview_png_bytes
from get_verified.services.storage import (
    StorageError,
    delete_template,
    duplicate_template,
    list_csvs,
    list_templates,
    load_template,
    normalize_placement,
    read_csv,
    resolve_safe_path,
    save_template,
)

templates_bp = Blueprint("templates_bp", __name__)


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


@templates_bp.route("/templates")
def templates_list():
    items = list_templates(current_app.config["TEMPLATE_DIR"])
    for item in items:
        item["updated_label"] = _fmt_ts(item.get("updated_at"))
    csv_files = list_csvs(current_app.config["UPLOAD_DIR"])
    return render_template("templates_list.html", templates=items, csv_files=csv_files)


@templates_bp.route("/templates/<template_id>/delete", methods=["POST"])
def delete_template_view(template_id: str):
    try:
        delete_template(current_app.config["TEMPLATE_DIR"], template_id)
        flash("Template deleted.", "success")
    except StorageError as exc:
        flash(str(exc), "error")
    return redirect(url_for("templates_bp.templates_list"))


@templates_bp.route("/templates/<template_id>/duplicate", methods=["POST"])
def duplicate_template_view(template_id: str):
    try:
        copy = duplicate_template(current_app.config["TEMPLATE_DIR"], template_id)
        flash(f"Duplicated template as '{copy['name']}'.", "success")
    except StorageError as exc:
        flash(str(exc), "error")
    return redirect(url_for("templates_bp.templates_list"))


@templates_bp.route("/editor")
def editor():
    upload_dir = current_app.config["UPLOAD_DIR"]
    template_dir = current_app.config["TEMPLATE_DIR"]

    template_id = request.args.get("template", "").strip()
    image = request.args.get("image", "").strip()
    csv_file = request.args.get("csv", "").strip()

    loaded_template = None
    if template_id:
        try:
            loaded_template = load_template(template_dir, template_id)
        except StorageError as exc:
            abort(404, description=str(exc))
        image = image or loaded_template.get("image", "")
        csv_file = csv_file or loaded_template.get("csv", "")

    if not image or not csv_file:
        flash("Please select both an image and a CSV file to open the editor.", "error")
        return redirect(url_for("files.select_image"))

    try:
        img_path = resolve_safe_path(upload_dir, image)
        csv_path = resolve_safe_path(upload_dir, csv_file)
        if not img_path.exists():
            raise StorageError(f"Image not found: {image}")
        columns, rows = read_csv(csv_path)
    except StorageError as exc:
        flash(str(exc), "error")
        return redirect(url_for("files.select_image"))

    csv_files = list_csvs(upload_dir)
    initial_data = {
        "template_id": loaded_template["id"] if loaded_template else None,
        "template_name": loaded_template["name"] if loaded_template else img_path.stem,
        "image": img_path.name,
        "csv": csv_path.name,
        "columns": columns,
        "sample_rows": rows[:50],
        "total_rows": len(rows),
        "placements": loaded_template["placements"] if loaded_template else [],
    }

    return render_template(
        "editor.html",
        image=img_path.name,
        csv_file=csv_path.name,
        columns=columns,
        csv_files=csv_files,
        initial_data=initial_data,
    )


# ---------------------------------------------------------------------------
# JSON API
# ---------------------------------------------------------------------------

@templates_bp.route("/api/templates", methods=["GET"])
def api_list_templates():
    return jsonify({"status": "ok", "templates": list_templates(current_app.config["TEMPLATE_DIR"])})


@templates_bp.route("/api/templates", methods=["POST"])
def api_create_template():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "Expected JSON body."}), 400
    try:
        record = save_template(current_app.config["TEMPLATE_DIR"], payload, template_id=None)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify({"status": "ok", "template": record}), 201


@templates_bp.route("/api/templates/<template_id>", methods=["GET"])
def api_get_template(template_id: str):
    try:
        record = load_template(current_app.config["TEMPLATE_DIR"], template_id)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    return jsonify({"status": "ok", "template": record})


@templates_bp.route("/api/templates/<template_id>", methods=["PUT"])
def api_update_template(template_id: str):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "Expected JSON body."}), 400
    try:
        # Ensure template exists before updating
        load_template(current_app.config["TEMPLATE_DIR"], template_id)
        record = save_template(current_app.config["TEMPLATE_DIR"], payload, template_id=template_id)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify({"status": "ok", "template": record})


@templates_bp.route("/api/templates/<template_id>", methods=["DELETE"])
def api_delete_template(template_id: str):
    try:
        delete_template(current_app.config["TEMPLATE_DIR"], template_id)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    return jsonify({"status": "ok"})


@templates_bp.route("/api/preview-row", methods=["POST"])
def api_preview_row():
    """Render a live server-side Pillow preview of one CSV row."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "Expected JSON body."}), 400

    image = str(payload.get("image") or "").strip()
    csv_file = str(payload.get("csv") or "").strip()
    row_index = int(payload.get("row_index", 0) or 0)
    raw_placements = payload.get("placements") or []

    try:
        img_path = resolve_safe_path(current_app.config["UPLOAD_DIR"], image)
        csv_path = resolve_safe_path(current_app.config["UPLOAD_DIR"], csv_file)
        if not img_path.exists():
            raise StorageError(f"Image not found: {image}")
        _, rows = read_csv(csv_path)
    except StorageError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    row = rows[row_index] if 0 <= row_index < len(rows) else (rows[0] if rows else {})
    placements = [normalize_placement(p, i) for i, p in enumerate(raw_placements)]
    png_bytes = render_preview_png_bytes(img_path, placements, row, current_app.config["FONTS_DIR"])
    return Response(png_bytes, mimetype="image/png")
