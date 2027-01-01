from celery import Celery
from celery import Task
from flask import Flask
from flask import render_template
import logging
logger = logging.getLogger(__name__)


def create_app() -> Flask:
    logger.debug(">>> Entering create_app()", extra={"event.action": "create_app"})
    app = Flask(__name__)
    logger.debug("create_app(): app → <%s>", type(app).__name__, extra={"event.action": "create_app"})
    app.config.from_mapping(
        CELERY={
            "broker_url": "redis://localhost",
            "result_backend": "redis://localhost",
            "task_ignore_result": True,
        },
    )
    app.config.from_prefixed_env()
    celery_init_app(app)

    logger.debug("<<< Exiting create_app()", extra={"event.action": "create_app"})
    @app.route("/")
    def index() -> str:
        logger.debug(">>> Entering index()", extra={"event.action": "index"})
        result = render_template("index.html")
        logger.debug("<<< Exiting index()", extra={"event.action": "index"})
        return result

    from . import views

    app.register_blueprint(views.bp)
    return app


def celery_init_app(app: Flask) -> Celery:
    logger.debug(">>> Entering celery_init_app(app=<%s>)", type(app).__name__, extra={"event.action": "celery_init_app"})
    class FlaskTask(Task):
        def __call__(self, *args: object, **kwargs: object) -> object:
            logger.debug(">>> Entering __call__()", extra={"event.action": "__call__"})
            with app.app_context():
                result = self.run(*args, **kwargs)
                logger.debug("<<< Exiting __call__()", extra={"event.action": "__call__"})
                return result

    celery_app = Celery(app.name, task_cls=FlaskTask)
    celery_app.config_from_object(app.config["CELERY"])
    celery_app.set_default()
    app.extensions["celery"] = celery_app
    return celery_app
