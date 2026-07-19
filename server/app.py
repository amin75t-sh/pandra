"""Flask app factory: CORS, error handling, blueprint registration, DB init.

Run with ``python -m server`` (port 8000 by default — the frontend's
``VITE_API_BASE`` already points there) or ``flask --app server.app run``.
"""
from __future__ import annotations

from flask import Flask, jsonify
from flask_cors import CORS

from .config import settings
from .db import init_db
from .errors import ApiError, error_response
from .routes.auth_routes import bp as auth_bp
from .routes.home_routes import bp as home_bp
from .routes.roadmap_routes import bp as roadmaps_bp
from .routes.tutor_routes import bp as tutor_bp
from .routes.quiz_routes import bp as quiz_bp
from .routes.focus_routes import bp as focus_bp
from .routes.profile_routes import bp as profile_bp
from .routes.notif_routes import bp as notif_bp


def create_app() -> Flask:
    app = Flask(__name__)
    app.url_map.strict_slashes = False

    CORS(app, resources={r"/*": {"origins": settings.cors_origin_list}}, supports_credentials=False)

    app.register_blueprint(auth_bp)
    app.register_blueprint(home_bp)
    app.register_blueprint(roadmaps_bp)
    app.register_blueprint(tutor_bp)
    app.register_blueprint(quiz_bp)
    app.register_blueprint(focus_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(notif_bp)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.errorhandler(ApiError)
    def _handle_api_error(err: ApiError):
        return error_response(err)

    @app.errorhandler(404)
    def _handle_404(_err):
        return jsonify({"error": {"code": "NOT_FOUND", "message": "مسیر یافت نشد.", "details": {}}}), 404

    @app.errorhandler(500)
    def _handle_500(err):
        return jsonify({"error": {"code": "INTERNAL", "message": "خطای سرور.", "details": {}}}), 500

    # Ensure tables exist on first request (cheap with SQLite + create_all).
    @app.before_request
    def _ensure_db():
        init_db()

    return app


app = create_app()


def main() -> None:
    init_db()
    app.run(host=settings.flask_host, port=settings.flask_port, debug=settings.flask_debug)


if __name__ == "__main__":
    main()
