from __future__ import annotations

import importlib.metadata
import typing as t
from contextlib import contextmanager
from contextlib import ExitStack
from copy import copy
from types import TracebackType
from urllib.parse import urlsplit

import werkzeug.test
from click.testing import CliRunner
from click.testing import Result
from werkzeug.test import Client
from werkzeug.wrappers import Request as BaseRequest

from .cli import ScriptInfo
from .sessions import SessionMixin
import logging
logger = logging.getLogger(__name__)

if t.TYPE_CHECKING:  # pragma: no cover
    from _typeshed.wsgi import WSGIEnvironment
    from werkzeug.test import TestResponse

    from .app import Flask


class EnvironBuilder(werkzeug.test.EnvironBuilder):
    """An :class:`~werkzeug.test.EnvironBuilder`, that takes defaults from the
    application.

    :param app: The Flask application to configure the environment from.
    :param path: URL path being requested.
    :param base_url: Base URL where the app is being served, which
        ``path`` is relative to. If not given, built from
        :data:`PREFERRED_URL_SCHEME`, ``subdomain``,
        :data:`SERVER_NAME`, and :data:`APPLICATION_ROOT`.
    :param subdomain: Subdomain name to append to :data:`SERVER_NAME`.
    :param url_scheme: Scheme to use instead of
        :data:`PREFERRED_URL_SCHEME`.
    :param json: If given, this is serialized as JSON and passed as
        ``data``. Also defaults ``content_type`` to
        ``application/json``.
    :param args: other positional arguments passed to
        :class:`~werkzeug.test.EnvironBuilder`.
    :param kwargs: other keyword arguments passed to
        :class:`~werkzeug.test.EnvironBuilder`.
    """

    def __init__(
        self,
        app: Flask,
        path: str = "/",
        base_url: str | None = None,
        subdomain: str | None = None,
        url_scheme: str | None = None,
        *args: t.Any,
        **kwargs: t.Any,
    ) -> None:
        logger.debug(">>> Entering __init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>)", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, extra={"event.action": "__init__"})
        assert not (base_url or subdomain or url_scheme) or (
            base_url is not None
        ) != bool(subdomain or url_scheme), (
            'Cannot pass "subdomain" or "url_scheme" with "base_url".'
        )

        if base_url is None:
            http_host = app.config.get("SERVER_NAME") or "localhost"
            logger.debug("__init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>): http_host → <%s>", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, type(http_host).__name__, extra={"event.action": "__init__"})
            app_root = app.config["APPLICATION_ROOT"]
            logger.debug("__init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>): app_root → <%s>", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, type(app_root).__name__, extra={"event.action": "__init__"})

            if subdomain:
                http_host = f"{subdomain}.{http_host}"

            if url_scheme is None:
                url_scheme = app.config["PREFERRED_URL_SCHEME"]
                logger.debug("__init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>): url_scheme → <%s>", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, type(url_scheme).__name__, extra={"event.action": "__init__"})

            url = urlsplit(path)
            logger.debug("__init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>): url → <%s>", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, type(url).__name__, extra={"event.action": "__init__"})
            base_url = (
                f"{url.scheme or url_scheme}://{url.netloc or http_host}"
                f"/{app_root.lstrip('/')}"
            )
            path = url.path
            logger.debug("__init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>): path → <%s>", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, type(path).__name__, extra={"event.action": "__init__"})

            if url.query:
                path = f"{path}?{url.query}"

        self.app = app
        super().__init__(path, base_url, *args, **kwargs)
        logger.debug("__init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>): self.app → <%s>", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, type(app).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__(app=<%s>,path=<%s>,base_url=<%s>,subdomain=<%s>,url_scheme=<%s>)", type(app).__name__, type(path).__name__, type(base_url).__name__, type(subdomain).__name__, type(url_scheme).__name__, extra={"event.action": "__init__"})

    def json_dumps(self, obj: t.Any, **kwargs: t.Any) -> str:
        """Serialize ``obj`` to a JSON-formatted string.

        The serialization will be configured according to the config associated
        with this EnvironBuilder's ``app``.
        """
        logger.debug(">>> Entering json_dumps(obj=<%s>)", type(obj).__name__, extra={"event.action": "json_dumps"})
        result = self.app.json.dumps(obj, **kwargs)
        logger.debug("<<< Exiting json_dumps(obj=<%s>)", type(obj).__name__, extra={"event.action": "json_dumps"})
        return result


_werkzeug_version = ""


def _get_werkzeug_version() -> str:
    logger.debug(">>> Entering _get_werkzeug_version()", extra={"event.action": "_get_werkzeug_version"})
    global _werkzeug_version

    if not _werkzeug_version:
        _werkzeug_version = importlib.metadata.version("werkzeug")
    logger.debug("_get_werkzeug_version(): _werkzeug_version → %s", _werkzeug_version, extra={"event.action": "_get_werkzeug_version"})

    logger.debug("<<< Exiting _get_werkzeug_version()", extra={"event.action": "_get_werkzeug_version"})
    return _werkzeug_version


class FlaskClient(Client):
    """Works like a regular Werkzeug test client, with additional behavior for
    Flask. Can defer the cleanup of the request context until the end of a
    ``with`` block. For general information about how to use this class refer to
    :class:`werkzeug.test.Client`.

    .. versionchanged:: 0.12
       `app.test_client()` includes preset default environment, which can be
       set after instantiation of the `app.test_client()` object in
       `client.environ_base`.

    Basic usage is outlined in the :doc:`/testing` chapter.
    """

    application: Flask

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(">>> Entering __init__()", extra={"event.action": "__init__"})
        self.preserve_context = False
        logger.debug("__init__(): self.preserve_context → %s", False, extra={"event.action": "__init__"})
        self._new_contexts: list[t.ContextManager[t.Any]] = []
        self._context_stack = ExitStack()
        logger.debug("__init__(): self._context_stack → <%s>", type(self._context_stack).__name__, extra={"event.action": "__init__"})
        self.environ_base = {
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_USER_AGENT": f"Werkzeug/{_get_werkzeug_version()}",
        }
        logger.debug("__init__(): self.environ_base → <%s>", type(self.environ_base).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__()", extra={"event.action": "__init__"})

    @contextmanager
    def session_transaction(
        self, *args: t.Any, **kwargs: t.Any
    ) -> t.Iterator[SessionMixin]:
        logger.debug(">>> Entering session_transaction()", extra={"event.action": "session_transaction"})
        """When used in combination with a ``with`` statement this opens a
        session transaction.  This can be used to modify the session that
        the test client uses.  Once the ``with`` block is left the session is
        stored back.

        ::

            with client.session_transaction() as session:
                session['value'] = 42

        Internally this is implemented by going through a temporary test
        request context and since session handling could depend on
        request variables this function accepts the same arguments as
        :meth:`~flask.Flask.test_request_context` which are directly
        passed through.
        """
        if self._cookies is None:
            raise TypeError(
                "Cookies are disabled. Create a client with 'use_cookies=True'."
            )

        app = self.application
        ctx = app.test_request_context(*args, **kwargs)
        logger.debug("session_transaction(): ctx → <%s>", type(ctx).__name__, extra={"event.action": "session_transaction"})
        self._add_cookies_to_wsgi(ctx.request.environ)

        with ctx:
            sess = app.session_interface.open_session(app, ctx.request)
            logger.debug("session_transaction(): sess → <%s>", type(sess).__name__, extra={"event.action": "session_transaction"})

        if sess is None:
            raise RuntimeError("Session backend did not open a session.")

        yield sess
        resp = app.response_class()
        logger.debug("session_transaction(): resp → <%s>", type(resp).__name__, extra={"event.action": "session_transaction"})

        if app.session_interface.is_null_session(sess):
            logger.debug("<<< Exiting session_transaction()", extra={"event.action": "session_transaction"})
            return

        with ctx:
            app.session_interface.save_session(app, sess, resp)

        self._update_cookies_from_response(
            urlsplit(ctx.request.host_url).hostname or "localhost",
            ctx.request.path,
            resp.headers.getlist("Set-Cookie"),
        )

    def _copy_environ(self, other: WSGIEnvironment) -> WSGIEnvironment:
        logger.debug(">>> Entering _copy_environ(other=<%s>)", type(other).__name__, extra={"event.action": "_copy_environ"})
        out = {**self.environ_base, **other}

        if self.preserve_context:
            out["werkzeug.debug.preserve_context"] = self._new_contexts.append

        logger.debug("<<< Exiting _copy_environ(other=<%s>)", type(other).__name__, extra={"event.action": "_copy_environ"})
        return out

    def _request_from_builder_args(
        self, args: tuple[t.Any, ...], kwargs: dict[str, t.Any]
    ) -> BaseRequest:
        logger.debug(">>> Entering _request_from_builder_args(args=<%s>,kwargs=<%s>)", type(args).__name__, type(kwargs).__name__, extra={"event.action": "_request_from_builder_args"})
        kwargs["environ_base"] = self._copy_environ(kwargs.get("environ_base", {}))
        builder = EnvironBuilder(self.application, *args, **kwargs)
        logger.debug("_request_from_builder_args(args=<%s>,kwargs=<%s>): builder → <%s>", type(args).__name__, type(kwargs).__name__, type(builder).__name__, extra={"event.action": "_request_from_builder_args"})

        try:
            result = builder.get_request()
            logger.debug("<<< Exiting _request_from_builder_args(args=<%s>,kwargs=<%s>)", type(args).__name__, type(kwargs).__name__, extra={"event.action": "_request_from_builder_args"})
            return result
        finally:
            builder.close()

    def open(
        self,
        *args: t.Any,
        buffered: bool = False,
        follow_redirects: bool = False,
        **kwargs: t.Any,
    ) -> TestResponse:
        logger.debug(">>> Entering open(buffered=%s,follow_redirects=%s)", buffered, follow_redirects, extra={"event.action": "open", "logrite.buffered": buffered, "logrite.follow_redirects": follow_redirects})
        if args and isinstance(
            args[0], (werkzeug.test.EnvironBuilder, dict, BaseRequest)
        ):
            if isinstance(args[0], werkzeug.test.EnvironBuilder):
                builder = copy(args[0])
                logger.debug("open(buffered=%s,follow_redirects=%s): builder → <%s>", buffered, follow_redirects, type(builder).__name__, extra={"event.action": "open", "logrite.buffered": buffered, "logrite.follow_redirects": follow_redirects})
                builder.environ_base = self._copy_environ(builder.environ_base or {})  # type: ignore[arg-type]
                request = builder.get_request()
                logger.debug("open(buffered=%s,follow_redirects=%s): request → <%s>", buffered, follow_redirects, type(request).__name__, extra={"event.action": "open", "logrite.buffered": buffered, "logrite.follow_redirects": follow_redirects})
            elif isinstance(args[0], dict):
                request = EnvironBuilder.from_environ(
                    args[0], app=self.application, environ_base=self._copy_environ({})
                ).get_request()
            else:
                # isinstance(args[0], BaseRequest)
                request = copy(args[0])
                request.environ = self._copy_environ(request.environ)
        else:
            # request is None
            request = self._request_from_builder_args(args, kwargs)

        # Pop any previously preserved contexts. This prevents contexts
        # from being preserved across redirects or multiple requests
        # within a single block.
        self._context_stack.close()

        response = super().open(
            request,
            buffered=buffered,
            follow_redirects=follow_redirects,
        )
        logger.debug("open(buffered=%s,follow_redirects=%s): response → <%s>", buffered, follow_redirects, type(response).__name__, extra={"event.action": "open", "logrite.buffered": buffered, "logrite.follow_redirects": follow_redirects})
        response.json_module = self.application.json  # type: ignore[assignment]
        logger.debug("open(buffered=%s,follow_redirects=%s): response.json_module → <%s>", buffered, follow_redirects, type(response.json_module).__name__, extra={"event.action": "open", "logrite.buffered": buffered, "logrite.follow_redirects": follow_redirects})

        # Re-push contexts that were preserved during the request.
        for cm in self._new_contexts:
            self._context_stack.enter_context(cm)

        self._new_contexts.clear()
        logger.debug("<<< Exiting open(buffered=%s,follow_redirects=%s)", buffered, follow_redirects, extra={"event.action": "open", "logrite.buffered": buffered, "logrite.follow_redirects": follow_redirects})
        return response

    def __enter__(self) -> FlaskClient:
        logger.debug(">>> Entering __enter__()", extra={"event.action": "__enter__"})
        if self.preserve_context:
            raise RuntimeError("Cannot nest client invocations")
        self.preserve_context = True
        logger.debug("__enter__(): self.preserve_context → %s", True, extra={"event.action": "__enter__"})
        logger.debug("<<< Exiting __enter__()", extra={"event.action": "__enter__"})
        return self

    def __exit__(
        self,
        exc_type: type | None,
        exc_value: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        logger.debug(">>> Entering __exit__(exc_type=<%s>,exc_value=<%s>,tb=<%s>)", type(exc_type).__name__, type(exc_value).__name__, type(tb).__name__, extra={"event.action": "__exit__"})
        self.preserve_context = False
        logger.debug("__exit__(exc_type=<%s>,exc_value=<%s>,tb=<%s>): self.preserve_context → %s", type(exc_type).__name__, type(exc_value).__name__, type(tb).__name__, False, extra={"event.action": "__exit__"})
        self._context_stack.close()
        logger.debug("<<< Exiting __exit__(exc_type=<%s>,exc_value=<%s>,tb=<%s>)", type(exc_type).__name__, type(exc_value).__name__, type(tb).__name__, extra={"event.action": "__exit__"})


class FlaskCliRunner(CliRunner):
    """A :class:`~click.testing.CliRunner` for testing a Flask app's
    CLI commands. Typically created using
    :meth:`~flask.Flask.test_cli_runner`. See :ref:`testing-cli`.
    """

    def __init__(self, app: Flask, **kwargs: t.Any) -> None:
        logger.debug(">>> Entering __init__(app=<%s>)", type(app).__name__, extra={"event.action": "__init__"})
        self.app = app
        super().__init__(**kwargs)
        logger.debug("__init__(app=<%s>): self.app → <%s>", type(app).__name__, type(app).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__(app=<%s>)", type(app).__name__, extra={"event.action": "__init__"})

    def invoke(  # type: ignore
        self, cli: t.Any = None, args: t.Any = None, **kwargs: t.Any
    ) -> Result:
        logger.debug(">>> Entering invoke(cli=<%s>,args=<%s>)", type(cli).__name__, type(args).__name__, extra={"event.action": "invoke"})
        """Invokes a CLI command in an isolated environment. See
        :meth:`CliRunner.invoke <click.testing.CliRunner.invoke>` for
        full method documentation. See :ref:`testing-cli` for examples.

        If the ``obj`` argument is not given, passes an instance of
        :class:`~flask.cli.ScriptInfo` that knows how to load the Flask
        app being tested.

        :param cli: Command object to invoke. Default is the app's
            :attr:`~flask.app.Flask.cli` group.
        :param args: List of strings to invoke the command with.

        :return: a :class:`~click.testing.Result` object.
        """
        if cli is None:
            cli = self.app.cli

        if "obj" not in kwargs:
            kwargs["obj"] = ScriptInfo(create_app=lambda: self.app)

        result = super().invoke(cli, args, **kwargs)
        logger.debug("<<< Exiting invoke(cli=<%s>,args=<%s>)", type(cli).__name__, type(args).__name__, extra={"event.action": "invoke"})
        return result
