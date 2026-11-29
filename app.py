import os

from flask import Flask, abort, g, jsonify, redirect, render_template, send_from_directory, url_for
from flask_wtf.csrf import CSRFProtect

from db import ping_database
from auth import init_auth, login_required
from households import get_household_for_user, households
from chores import chores


def create_app(test_config=None):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")

    if test_config:
        app.config.update(test_config)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be set in the environment")

    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = (
        os.environ.get("COOKIE_SECURE", "false").lower() == "true"
    )

    CSRFProtect(app)
    init_auth(app)
    app.register_blueprint(households)
    app.register_blueprint(chores)

    @app.context_processor
    def provide_current_user():
        return {"user": g.get("user")}

    @app.route("/")
    @login_required
    def index():
        try:
            household = get_household_for_user(g.user["id"])
        except PermissionError:
            abort(403)

        if household is None:
            return redirect(url_for("households.setup"))
        return render_template("household.html", household=household)

    @app.route("/health")
    def health():
        try:
            ping_database()
        except Exception:
            app.logger.exception("MongoDB health check failed")
            return jsonify(status="unavailable", database="unavailable"), 503

        return jsonify(status="ok", database="ok"), 200

    @app.route("/fonts/the-2k12.ttf")
    def font_file():
        return send_from_directory(
            os.path.join(app.root_path, "fonts"), "The 2K12.ttf", mimetype="font/ttf"
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
