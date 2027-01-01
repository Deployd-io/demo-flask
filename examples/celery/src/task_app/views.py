from celery.result import AsyncResult
from flask import Blueprint
from flask import request

from . import tasks
import time
import logging
logger = logging.getLogger(__name__)

bp = Blueprint("tasks", __name__, url_prefix="/tasks")


@bp.get("/result/<id>")
def result(id: str) -> dict[str, object]:
    logger.debug(">>> Entering result(id=%s)", id, extra={"event.action": "result", "logrite.id": id})
    result = AsyncResult(id)
    logger.debug("result(id=%s): result → <%s>", id, type(result).__name__, extra={"event.action": "result", "logrite.id": id})
    ready = result.ready()
    logger.debug("result(id=%s): ready → <%s>", id, type(ready).__name__, extra={"event.action": "result", "logrite.id": id})
    return {
        "ready": ready,
        "successful": result.successful() if ready else None,
        "value": result.get() if ready else result.result,
    }
    logger.debug("<<< Exiting result(id=%s)", id, extra={"event.action": "result", "logrite.id": id})


@bp.post("/add")
def add() -> dict[str, object]:
    logger.debug(">>> Entering add()", extra={"event.action": "add"})
    __log_start = time.time()
    a = request.form.get("a", type=int)
    b = request.form.get("b", type=int)
    logger.debug("add(): a → <%s>", type(a).__name__, extra={"event.action": "add"})
    logger.debug("add(): b → <%s>", type(b).__name__, extra={"event.action": "add"})
    logger.info("add()=: external service call took %s ms", int((time.time() - __log_start) * 1000), extra={"event.action": "add", "event.category": "network"})
    result = tasks.add.delay(a, b)
    logger.debug("<<< Exiting add()", extra={"event.action": "add"})
    logger.debug("add(): result → <%s>", type(result).__name__, extra={"event.action": "add"})
    return {"result_id": result.id}


@bp.post("/block")
def block() -> dict[str, object]:
    logger.debug(">>> Entering block()", extra={"event.action": "block"})
    __log_start = time.time()
    result = tasks.block.delay()
    logger.debug("block(): result → <%s>", type(result).__name__, extra={"event.action": "block"})
    logger.info("block()=: external service call took %s ms", int((time.time() - __log_start) * 1000), extra={"event.action": "block", "event.category": "network"})
    logger.debug("<<< Exiting block()", extra={"event.action": "block"})
    return {"result_id": result.id}


@bp.post("/process")
def process() -> dict[str, object]:
    logger.debug(">>> Entering process()", extra={"event.action": "process"})
    __log_start = time.time()
    result = tasks.process.delay(total=request.form.get("total", type=int))
    logger.debug("process(): result → <%s>", type(result).__name__, extra={"event.action": "process"})
    logger.debug("<<< Exiting process()", extra={"event.action": "process"})
    return {"result_id": result.id}
