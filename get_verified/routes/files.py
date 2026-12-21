"""File upload, image gallery, CSV gallery, preview, and selection routes."""

from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from get_verified.services.mailer import is_valid_email
from get_verified.services.storage import (
    StorageError,
    delete_uploaded_file,
    detect_email_column,
    list_csvs,
    list_images,
    read_csv,
    resolve_safe_path,
    save_uploaded_csv,
    save_uploaded_image,
)

files_bp = Blueprint("files", __name__)


@files_bp.route("/")
def index():
    return render_template("upload.html")


@files_bp.route("/upload", methods=["POST"])
def upload():
    upload_dir = current_app.config["UPLOAD_DIR"]
    img_exts = current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
    csv_exts = current_app.config["ALLOWED_CSV_EXTENSIONS"]

    csv_file = request.files.get("csvFile")
    image_file = request.files.get("imageFile")

    has_csv = bool(csv_file and csv_file.filename)
    has_img = bool(image_file and image_file.filename)

    if not has_csv and not has_img:
        flash("Please choose at least a CSV file or an image template to upload.", "error")
        return redirect(url_for("files.index"))

    saved_csv = None
    saved_img = None
    try:
        if has_csv:
            saved_csv = save_uploaded_csv(csv_file, upload_dir, csv_exts)
        if has_img:
            saved_img = save_uploaded_image(image_file, upload_dir, img_exts)
    except StorageError as exc:
        if saved_csv:
            try:
                delete_uploaded_file(upload_dir, saved_csv)
            except StorageError:
                pass
        flash(str(exc), "error")
        return redirect(url_for("files.index"))

    if saved_img and saved_csv:
        flash(f"Uploaded '{saved_img}' and '{saved_csv}'.", "success")
        return redirect(url_for("templates_bp.editor", image=saved_img, csv=saved_csv))
    if saved_img:
        flash(f"Uploaded image '{saved_img}'. Select a CSV to continue.", "success")
        return redirect(url_for("files.select_csv", image=saved_img))

    flash(f"Uploaded CSV '{saved_csv}'.", "success")
    return redirect(url_for("files.csv_gallery"))


@files_bp.route("/uploads/<path:filename>")
def serve_upload(filename: str):
    upload_dir = current_app.config["UPLOAD_DIR"]
    try:
        target = resolve_safe_path(upload_dir, filename)
    except StorageError:
        abort(400, description="Invalid filename.")
    if not target.exists() or not target.is_file():
        abort(404, description="Uploaded file not found.")
    return send_from_directory(upload_dir, target.name)


@files_bp.route("/gallery")
def gallery():
    images = list_images(
        current_app.config["UPLOAD_DIR"],
        current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
    )
    return render_template("gallery.html", images=images)


@files_bp.route("/gallery/<path:filename>/delete", methods=["POST"])
def delete_image(filename: str):
    try:
        delete_uploaded_file(current_app.config["UPLOAD_DIR"], filename)
        flash(f"Deleted '{filename}'.", "success")
    except StorageError as exc:
        flash(str(exc), "error")
    return redirect(url_for("files.gallery"))


@files_bp.route("/csvs")
def csv_gallery():
    upload_dir = current_app.config["UPLOAD_DIR"]
    csv_files = list_csvs(upload_dir)
    summaries = []
    for name in csv_files:
        try:
            headers, rows = read_csv(resolve_safe_path(upload_dir, name))
            summaries.append(
                {
                    "name": name,
                    "columns": len(headers),
                    "rows": len(rows),
                    "email_col": detect_email_column(headers),
                }
            )
        except StorageError:
            summaries.append({"name": name, "columns": 0, "rows": 0, "email_col": None})
    return render_template("csv_gallery.html", csv_files=summaries)


@files_bp.route("/csvs/<path:filename>")
def csv_preview(filename: str):
    upload_dir = current_app.config["UPLOAD_DIR"]
    try:
        path = resolve_safe_path(upload_dir, filename)
        headers, rows = read_csv(path)
    except StorageError as exc:
        abort(404, description=str(exc))

    email_col = detect_email_column(headers)
    invalid_emails = 0
    if email_col:
        for row in rows:
            if not is_valid_email(row.get(email_col, "")):
                invalid_emails += 1

    return render_template(
        "csv_preview.html",
        filename=path.name,
        headers=headers,
        rows=rows[:100],
        total_rows=len(rows),
        email_col=email_col,
        invalid_emails=invalid_emails,
    )


@files_bp.route("/csvs/<path:filename>/delete", methods=["POST"])
def delete_csv(filename: str):
    try:
        delete_uploaded_file(current_app.config["UPLOAD_DIR"], filename)
        flash(f"Deleted '{filename}'.", "success")
    except StorageError as exc:
        flash(str(exc), "error")
    return redirect(url_for("files.csv_gallery"))


@files_bp.route("/select-image")
def select_image():
    images = list_images(
        current_app.config["UPLOAD_DIR"],
        current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
    )
    return render_template("select_image.html", images=images)


@files_bp.route("/select-csv")
def select_csv():
    image = request.args.get("image", "").strip()
    if not image:
        flash("Please choose an image first.", "error")
        return redirect(url_for("files.select_image"))
    try:
        img_path = resolve_safe_path(current_app.config["UPLOAD_DIR"], image)
    except StorageError:
        abort(400, description="Invalid image name.")
    if not img_path.exists():
        abort(404, description="Selected image not found.")

    csv_files = list_csvs(current_app.config["UPLOAD_DIR"])
    return render_template("select_csv.html", image=img_path.name, csv_files=csv_files)


@files_bp.route("/edit/<path:image_name>")
def legacy_edit_redirect(image_name: str):
    """Redirect legacy /edit/<image> links cleanly into the working flow."""
    return redirect(url_for("files.select_csv", image=image_name))
