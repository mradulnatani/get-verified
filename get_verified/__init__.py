"""Application factory for Get Verified."""

from __future__ import annotations

from urllib.parse import quote

from flask import Flask, jsonify, render_template, request

from config import Config


def create_app(config_override: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(Config)
    if config_override:
        app.config.update(config_override)

    # Ensure required runtime directories exist
    for key in ("UPLOAD_DIR", "TEMPLATE_DIR", "GENERATED_DIR"):
        path = app.config[key]
        path.mkdir(parents=True, exist_ok=True)

    # Register Jinja filter for safe URL-encoding of filenames with spaces/symbols
    app.jinja_env.filters["urlencode"] = lambda value: quote(str(value), safe="")

    # Register blueprints
    from get_verified.routes.batches import batches_bp
    from get_verified.routes.emails import emails_bp
    from get_verified.routes.files import files_bp
    from get_verified.routes.templates_bp import templates_bp

    app.register_blueprint(files_bp)
    app.register_blueprint(templates_bp)
    app.register_blueprint(batches_bp)
    app.register_blueprint(emails_bp)

    _register_error_handlers(app)
    return app


def _register_error_handlers(app: Flask) -> None:
    def _wants_json() -> bool:
        return (
            request.path.startswith("/api/")
            or request.accept_mimetypes.best == "application/json"
        )

    @app.errorhandler(400)
    def bad_request(err):
        msg = getattr(err, "description", "Bad request.")
        if _wants_json():
            return jsonify({"status": "error", "message": msg}), 400
        return render_template("error.html", code=400, title="Bad Request", message=msg), 400

    @app.errorhandler(404)
    def not_found(err):
        msg = getattr(err, "description", "The requested resource was not found.")
        if _wants_json():
            return jsonify({"status": "error", "message": msg}), 404
        return render_template("error.html", code=404, title="Not Found", message=msg), 404

    @app.errorhandler(413)
    def too_large(_err):
        limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        msg = f"Uploaded file exceeds the {limit_mb} MB limit."
        if _wants_json():
            return jsonify({"status": "error", "message": msg}), 413
        return render_template("error.html", code=413, title="File Too Large", message=msg), 413

    @app.errorhandler(500)
    def server_error(_err):
        msg = "An unexpected server error occurred."
        if _wants_json():
            return jsonify({"status": "error", "message": msg}), 500
        return render_template("error.html", code=500, title="Server Error", message=msg), 500
