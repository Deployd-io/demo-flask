"""A failed-login shape that names the value the QA logging rule captures (user_id)."""
import logging
logger = logging.getLogger(__name__)


def login(user_id, password):
    logger.debug(">>> Entering login(user_id=%s,password=<redacted>)", user_id, extra={"event.action": "login", "user.name": str(user_id)})
    if password != "s3cret":
        return {"ok": False, "user_id": user_id}
    logger.debug("<<< Exiting login(user_id=%s,password=<redacted>)", user_id, extra={"event.action": "login", "user.name": str(user_id)})
    return {"ok": True, "user_id": user_id}


def login_without_the_capture(username, password):
    logger.debug(">>> Entering login_without_the_capture(username=<%s>,password=<redacted>)", type(username).__name__, extra={"event.action": "login_without_the_capture"})
    if password != "s3cret":
        return {"ok": False, "username": username}
    logger.debug("<<< Exiting login_without_the_capture(username=<%s>,password=<redacted>)", type(username).__name__, extra={"event.action": "login_without_the_capture"})
    return {"ok": True, "username": username}
