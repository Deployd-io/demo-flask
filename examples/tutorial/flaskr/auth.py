import functools

from flask import Blueprint
from flask import flash
from flask import g
from flask import redirect
from flask import render_template
from flask import request
from flask import session
from flask import url_for
from werkzeug.security import check_password_hash
from werkzeug.security import generate_password_hash

from .db import get_db
import time
import logging
logger = logging.getLogger(__name__)

bp = Blueprint("auth", __name__, url_prefix="/auth")


def login_required(view):
    """View decorator that redirects anonymous users to the login page."""
    logger.debug(">>> Entering login_required(view=<%s>)", type(view).__name__, extra={"event.action": "login_required"})

    logger.debug("<<< Exiting login_required(view=<%s>)", type(view).__name__, extra={"event.action": "login_required"})
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        logger.debug(">>> Entering wrapped_view()", extra={"event.action": "wrapped_view"})
        if g.user is None:
            return redirect(url_for("auth.login"))

        result = view(**kwargs)
        logger.debug("<<< Exiting wrapped_view()", extra={"event.action": "wrapped_view"})
        return result

    return wrapped_view


@bp.before_app_request
def load_logged_in_user():
    """If a user id is stored in the session, load the user object from
    the database into ``g.user``."""
    logger.debug(">>> Entering load_logged_in_user()", extra={"event.action": "load_logged_in_user"})
    user_id = session.get("user_id")
    logger.debug("load_logged_in_user(): user_id → %s", user_id, extra={"event.action": "load_logged_in_user"})

    if user_id is None:
        g.user = None
        logger.debug("load_logged_in_user(): g.user → <%s>", type(g.user).__name__, extra={"event.action": "load_logged_in_user"})
    else:
        g.user = (
            get_db().execute("SELECT * FROM user WHERE id = ?", (user_id,)).fetchone()
        )

        logger.debug("<<< Exiting load_logged_in_user()", extra={"event.action": "load_logged_in_user"})

@bp.route("/register", methods=("GET", "POST"))
def register():
    """Register a new user.

    Validates that the username is not already taken. Hashes the
    password for security.
    """
    logger.debug(">>> Entering register()", extra={"event.action": "register"})
    if request.method == "POST":
        username = request.form["username"]
        logger.debug("register(): username → <%s>", type(username).__name__, extra={"event.action": "register"})
        password = request.form["password"]
        logger.warning("register(): password → <redacted>", extra={"event.action": "register"})
        db = get_db()
        logger.debug("register(): db → <%s>", type(db).__name__, extra={"event.action": "register"})
        error = None
        logger.debug("register(): error → <%s>", type(error).__name__, extra={"event.action": "register"})

        if not username:
            error = "Username is required."
        elif not password:
            error = "Password is required."

        if error is None:
            try:
                db.execute(
                    "INSERT INTO user (username, password) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                db.commit()
            except db.IntegrityError:
                logger.error("Exception in register(): db.IntegrityError", extra={"event.action": "register", "event.category": "process"})
                # The username was already taken, which caused the
                # commit to fail. Show a validation error.
                error = f"User {username} is already registered."
            else:
                # Success, go to the login page.
                return redirect(url_for("auth.login"))

        flash(error)

    result = render_template("auth/register.html")
    logger.debug("<<< Exiting register()", extra={"event.action": "register"})
    return result


@bp.route("/login", methods=("GET", "POST"))
def login():
    """Log in a registered user by adding the user id to the session."""
    logger.debug(">>> Entering login()", extra={"event.action": "login"})
    if request.method == "POST":
        username = request.form["username"]
        logger.debug("login(): username → <%s>", type(username).__name__, extra={"event.action": "login"})
        __log_start = time.time()
        password = request.form["password"]
        logger.warning("login(): password → <redacted>", extra={"event.action": "login"})
        db = get_db()
        error = None
        logger.debug("login(): db → <%s>", type(db).__name__, extra={"event.action": "login"})
        user = db.execute(
            "SELECT * FROM user WHERE username = ?", (username,)
        ).fetchone()
        logger.debug("login(): error → <%s>", type(error).__name__, extra={"event.action": "login"})
        logger.info("login()=: find operation took %s ms", int((time.time() - __log_start) * 1000), extra={"event.action": "login", "event.category": "database"})

        if user is None:
            error = "Incorrect username."
        elif not check_password_hash(user["password"], password):
            error = "Incorrect password."

        if error is None:
            # store the user id in a new session and return to the index
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("index"))

        flash(error)

    result = render_template("auth/login.html")
    logger.debug("<<< Exiting login()", extra={"event.action": "login"})
    return result


@bp.route("/logout")
def logout():
    """Clear the current session, including the stored user id."""
    logger.debug(">>> Entering logout()", extra={"event.action": "logout"})
    session.clear()
    result = redirect(url_for("index"))
    logger.debug("<<< Exiting logout()", extra={"event.action": "logout"})
    return result
