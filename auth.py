from datetime import datetime, timedelta, timezone
from functools import wraps
import time

from bson import ObjectId
from bson.errors import InvalidId
from flask import Blueprint, flash, g, redirect, render_template, session, url_for
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_users_collection
from forms import LoginForm, RegisterForm


auth = Blueprint("auth", __name__)
DEFAULT_LOGIN_LIFETIME = timedelta(hours=2)
REMEMBER_LOGIN_LIFETIME = timedelta(weeks=2)


def _start_session(user_id, remember=False):
    session.clear()
    session.permanent = remember
    lifetime = REMEMBER_LOGIN_LIFETIME if remember else DEFAULT_LOGIN_LIFETIME
    session["user_id"] = str(user_id)
    session["login_expires_at"] = (datetime.now(timezone.utc) + lifetime).timestamp()


def init_auth(app):
    app.register_blueprint(auth)

    @app.before_request
    def load_current_user():
        g.user = None
        user_id = session.get("user_id")
        if not user_id:
            return

        expires_at = session.get("login_expires_at")
        if not isinstance(expires_at, (int, float)) or time.time() >= expires_at:
            session.clear()
            return

        try:
            user = get_users_collection().find_one({"_id": ObjectId(user_id)})
        except (InvalidId, TypeError, ValueError):
            user = None

        if user is None:
            session.clear()
            return

        # Expose only fields needed by pages; never pass the password hash to Jinja.
        g.user = {"id": str(user["_id"]), "username": user["username"]}


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped_view


@auth.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("index"))

    form = RegisterForm()
    if form.validate_on_submit():
        username = form.username.data.strip().lower()
        user = {
            "username": username,
            "password_hash": generate_password_hash(form.password.data),
        }
        try:
            result = get_users_collection().insert_one(user)
        except DuplicateKeyError:
            form.username.errors.append("That username is already registered.")
        else:
            _start_session(result.inserted_id)
            flash("Your account has been created.", "success")
            return redirect(url_for("index"))

    return render_template("register.html", form=form)


@auth.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("index"))

    form = LoginForm()
    if form.validate_on_submit():
        username = form.username.data.strip().lower()
        user = get_users_collection().find_one({"username": username})
        if user is None or not check_password_hash(user["password_hash"], form.password.data):
            flash("Invalid username or password.", "error")
        else:
            _start_session(user["_id"], remember=form.remember_me.data)
            flash("You are logged in.", "success")
            return redirect(url_for("index"))

    return render_template("login.html", form=form)


@auth.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You are logged out.", "success")
    return redirect(url_for("auth.login"))
