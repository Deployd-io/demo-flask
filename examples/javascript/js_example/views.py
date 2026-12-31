from flask import jsonify
from flask import render_template
from flask import request

from . import app
import logging
logger = logging.getLogger(__name__)


@app.route("/", defaults={"js": "fetch"})
@app.route("/<any(xhr, jquery, fetch):js>")
def index(js):
    logger.debug(">>> Entering index(js=<%s>)", type(js).__name__, extra={"event.action": "index"})
    result = render_template(f"{js}.html", js=js)
    logger.debug("<<< Exiting index(js=<%s>)", type(js).__name__, extra={"event.action": "index"})
    return result


@app.route("/add", methods=["POST"])
def add():
    logger.debug(">>> Entering add()", extra={"event.action": "add"})
    a = request.form.get("a", 0, type=float)
    logger.debug("add(): a → <%s>", type(a).__name__, extra={"event.action": "add"})
    b = request.form.get("b", 0, type=float)
    logger.debug("add(): b → <%s>", type(b).__name__, extra={"event.action": "add"})
    _logrite_result = jsonify(result=a + b)
    logger.debug("<<< Exiting add()", extra={"event.action": "add"})
    return _logrite_result
