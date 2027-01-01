from flask import Blueprint
from flask import flash
from flask import g
from flask import redirect
from flask import render_template
from flask import request
from flask import url_for
from werkzeug.exceptions import abort

from .auth import login_required
from .db import get_db
import time
import logging
logger = logging.getLogger(__name__)

bp = Blueprint("blog", __name__)


@bp.route("/")
def index():
    """Show all the posts, most recent first."""
    logger.debug(">>> Entering index()", extra={"event.action": "index"})
    __log_start = time.time()
    db = get_db()
    posts = db.execute(
        "SELECT p.id, title, body, created, author_id, username"
        " FROM post p JOIN user u ON p.author_id = u.id"
        " ORDER BY created DESC"
    ).fetchall()
    logger.debug("index(): db → <%s>", type(db).__name__, extra={"event.action": "index"})
    logger.info("index()=: query operation took %s ms", int((time.time() - __log_start) * 1000), extra={"event.action": "index", "event.category": "database"})
    result = render_template("blog/index.html", posts=posts)
    logger.debug("<<< Exiting index()", extra={"event.action": "index"})
    return result


def get_post(id, check_author=True):
    """Get a post and its author by id.

    Checks that the id exists and optionally that the current user is
    the author.

    :param id: id of post to get
    :param check_author: require the current user to be the author
    :return: the post with author information
    :raise 404: if a post with the given id doesn't exist
    :raise 403: if the current user isn't the author
    """
    logger.debug(">>> Entering get_post(id=%s,check_author=<%s>)", id, type(check_author).__name__, extra={"event.action": "get_post", "logrite.id": id})
    post = (
        get_db()
        .execute(
            "SELECT p.id, title, body, created, author_id, username"
            " FROM post p JOIN user u ON p.author_id = u.id"
            " WHERE p.id = ?",
            (id,),
        )
        .fetchone()
    )

    if post is None:
        abort(404, f"Post id {id} doesn't exist.")

    if check_author and post["author_id"] != g.user["id"]:
        abort(403)

    logger.debug("<<< Exiting get_post(id=%s,check_author=<%s>)", id, type(check_author).__name__, extra={"event.action": "get_post", "logrite.id": id})
    return post


@bp.route("/create", methods=("GET", "POST"))
@login_required
def create():
    """Create a new post for the current user."""
    logger.debug(">>> Entering create()", extra={"event.action": "create"})
    if request.method == "POST":
        title = request.form["title"]
        logger.debug("create(): title → <%s>", type(title).__name__, extra={"event.action": "create"})
        body = request.form["body"]
        logger.debug("create(): body → <%s>", type(body).__name__, extra={"event.action": "create"})
        error = None
        logger.debug("create(): error → <%s>", type(error).__name__, extra={"event.action": "create"})

        if not title:
            error = "Title is required."

        if error is not None:
            flash(error)
        else:
            db = get_db()
            logger.debug("create(): db → <%s>", type(db).__name__, extra={"event.action": "create"})
            db.execute(
                "INSERT INTO post (title, body, author_id) VALUES (?, ?, ?)",
                (title, body, g.user["id"]),
            )
            db.commit()
            return redirect(url_for("blog.index"))

    result = render_template("blog/create.html")
    logger.debug("<<< Exiting create()", extra={"event.action": "create"})
    return result


@bp.route("/<int:id>/update", methods=("GET", "POST"))
@login_required
def update(id):
    """Update a post if the current user is the author."""
    logger.debug(">>> Entering update(id=%s)", id, extra={"event.action": "update", "logrite.id": id})
    post = get_post(id)
    logger.debug("update(id=%s): post → <%s>", id, type(post).__name__, extra={"event.action": "update", "logrite.id": id})

    if request.method == "POST":
        title = request.form["title"]
        logger.debug("update(id=%s): title → <%s>", id, type(title).__name__, extra={"event.action": "update", "logrite.id": id})
        body = request.form["body"]
        logger.debug("update(id=%s): body → <%s>", id, type(body).__name__, extra={"event.action": "update", "logrite.id": id})
        error = None
        logger.debug("update(id=%s): error → <%s>", id, type(error).__name__, extra={"event.action": "update", "logrite.id": id})

        if not title:
            error = "Title is required."

        if error is not None:
            flash(error)
        else:
            db = get_db()
            logger.debug("update(id=%s): db → <%s>", id, type(db).__name__, extra={"event.action": "update", "logrite.id": id})
            db.execute(
                "UPDATE post SET title = ?, body = ? WHERE id = ?", (title, body, id)
            )
            db.commit()
            return redirect(url_for("blog.index"))

    result = render_template("blog/update.html", post=post)
    logger.debug("<<< Exiting update(id=%s)", id, extra={"event.action": "update", "logrite.id": id})
    return result


@bp.route("/<int:id>/delete", methods=("POST",))
@login_required
def delete(id):
    """Delete a post.

    Ensures that the post exists and that the logged in user is the
    author of the post.
    """
    logger.debug(">>> Entering delete(id=%s)", id, extra={"event.action": "delete", "logrite.id": id})
    __log_start = time.time()
    get_post(id)
    db = get_db()
    logger.debug("delete(id=%s): db → <%s>", id, type(db).__name__, extra={"event.action": "delete", "logrite.id": id})
    db.execute("DELETE FROM post WHERE id = ?", (id,))
    logger.info("delete(id)=%s: delete operation took %s ms", id, int((time.time() - __log_start) * 1000), extra={"event.action": "delete", "event.category": "database", "logrite.id": id})
    db.commit()
    result = redirect(url_for("blog.index"))
    logger.debug("<<< Exiting delete(id=%s)", id, extra={"event.action": "delete", "logrite.id": id})
    return result
