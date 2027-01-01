from __future__ import annotations

import ast
import collections.abc as cabc
import importlib.metadata
import inspect
import os
import platform
import re
import sys
import traceback
import typing as t
from functools import update_wrapper
from operator import itemgetter
from types import ModuleType

import click
from click.core import ParameterSource
from werkzeug import run_simple
from werkzeug.serving import is_running_from_reloader
from werkzeug.utils import import_string

from .globals import current_app
from .helpers import get_debug_flag
from .helpers import get_load_dotenv
import logging
logger = logging.getLogger(__name__)

if t.TYPE_CHECKING:
    import ssl

    from _typeshed.wsgi import StartResponse
    from _typeshed.wsgi import WSGIApplication
    from _typeshed.wsgi import WSGIEnvironment

    from .app import Flask


class NoAppException(click.UsageError):
    """Raised if an application cannot be found or loaded."""


def find_best_app(module: ModuleType) -> Flask:
    """Given a module instance this tries to find the best possible
    application in the module or raises an exception.
    """
    logger.debug(">>> Entering find_best_app(module=<%s>)", type(module).__name__, extra={"event.action": "find_best_app"})
    from . import Flask

    # Search for the most common names first.
    for attr_name in ("app", "application"):
        app = getattr(module, attr_name, None)
        logger.debug("find_best_app(module=<%s>): app → <%s>", type(module).__name__, type(app).__name__, extra={"event.action": "find_best_app"})

        if isinstance(app, Flask):
            return app

    # Otherwise find the only object that is a Flask instance.
    matches = [v for v in module.__dict__.values() if isinstance(v, Flask)]

    if len(matches) == 1:
        return matches[0]
    elif len(matches) > 1:
        raise NoAppException(
            "Detected multiple Flask applications in module"
            f" '{module.__name__}'. Use '{module.__name__}:name'"
            " to specify the correct one."
        )

    # Search for app factory functions.
    for attr_name in ("create_app", "make_app"):
        app_factory = getattr(module, attr_name, None)

        if inspect.isfunction(app_factory):
            try:
                app = app_factory()

                if isinstance(app, Flask):
                    logger.debug("<<< Exiting find_best_app(module=<%s>)", type(module).__name__, extra={"event.action": "find_best_app"})
                    return app
            except TypeError as e:
                logger.error("Exception in find_best_app(module=<%s>): <%s>", type(module).__name__, type(e).__name__, extra={"event.action": "find_best_app", "event.category": "process"})
                if not _called_with_wrong_args(app_factory):
                    raise

                raise NoAppException(
                    f"Detected factory '{attr_name}' in module '{module.__name__}',"
                    " but could not call it without arguments. Use"
                    f" '{module.__name__}:{attr_name}(args)'"
                    " to specify arguments."
                ) from e

    raise NoAppException(
        "Failed to find Flask application or factory in module"
        f" '{module.__name__}'. Use '{module.__name__}:name'"
        " to specify one."
    )


def _called_with_wrong_args(f: t.Callable[..., Flask]) -> bool:
    """Check whether calling a function raised a ``TypeError`` because
    the call failed or because something in the factory raised the
    error.

    :param f: The function that was called.
    :return: ``True`` if the call failed.
    """
    logger.debug(">>> Entering _called_with_wrong_args(f=<%s>)", type(f).__name__, extra={"event.action": "_called_with_wrong_args"})
    tb = sys.exc_info()[2]

    try:
        while tb is not None:
            if tb.tb_frame.f_code is f.__code__:
                # In the function, it was called successfully.
                return False

            tb = tb.tb_next

        # Didn't reach the function.
        logger.debug("<<< Exiting _called_with_wrong_args(f=<%s>)", type(f).__name__, extra={"event.action": "_called_with_wrong_args"})
        return True
    finally:
        # Delete tb to break a circular reference.
        # https://docs.python.org/2/library/sys.html#sys.exc_info
        del tb


def find_app_by_string(module: ModuleType, app_name: str) -> Flask:
    """Check if the given string is a variable name or a function. Call
    a function to get the app instance, or return the variable directly.
    """
    logger.debug(">>> Entering find_app_by_string(module=<%s>,app_name=<%s>)", type(module).__name__, type(app_name).__name__, extra={"event.action": "find_app_by_string"})
    from . import Flask

    # Parse app_name as a single expression to determine if it's a valid
    # attribute name or function call.
    try:
        expr = ast.parse(app_name.strip(), mode="eval").body
    except SyntaxError:
        logger.error("Exception in find_app_by_string(module=<%s>,app_name=<%s>): SyntaxError", type(module).__name__, type(app_name).__name__, extra={"event.action": "find_app_by_string", "event.category": "process"})
        raise NoAppException(
            f"Failed to parse {app_name!r} as an attribute name or function call."
        ) from None

    if isinstance(expr, ast.Name):
        name = expr.id
        logger.debug("find_app_by_string(module=<%s>,app_name=<%s>): name → <%s>", type(module).__name__, type(app_name).__name__, type(name).__name__, extra={"event.action": "find_app_by_string"})
        args = []
        logger.debug("find_app_by_string(module=<%s>,app_name=<%s>): args → <%s>", type(module).__name__, type(app_name).__name__, type(args).__name__, extra={"event.action": "find_app_by_string"})
        kwargs = {}
    elif isinstance(expr, ast.Call):
        # Ensure the function name is an attribute name only.
        if not isinstance(expr.func, ast.Name):
            raise NoAppException(
                f"Function reference must be a simple name: {app_name!r}."
            )

        name = expr.func.id

        # Parse the positional and keyword arguments as literals.
        try:
            args = [ast.literal_eval(arg) for arg in expr.args]
            kwargs = {
                kw.arg: ast.literal_eval(kw.value)
                for kw in expr.keywords
                if kw.arg is not None
            }
        except ValueError:
            logger.error("Exception in find_app_by_string(module=<%s>,app_name=<%s>): ValueError", type(module).__name__, type(app_name).__name__, extra={"event.action": "find_app_by_string", "event.category": "process"})
            # literal_eval gives cryptic error messages, show a generic
            # message with the full expression instead.
            raise NoAppException(
                f"Failed to parse arguments as literal values: {app_name!r}."
            ) from None
    else:
        raise NoAppException(
            f"Failed to parse {app_name!r} as an attribute name or function call."
        )

    try:
        attr = getattr(module, name)
    except AttributeError as e:
        logger.error("Exception in find_app_by_string(module=<%s>,app_name=<%s>): <%s>", type(module).__name__, type(app_name).__name__, type(e).__name__, extra={"event.action": "find_app_by_string", "event.category": "process"})
        raise NoAppException(
            f"Failed to find attribute {name!r} in {module.__name__!r}."
        ) from e

    # If the attribute is a function, call it with any args and kwargs
    # to get the real application.
    if inspect.isfunction(attr):
        try:
            app = attr(*args, **kwargs)
        except TypeError as e:
            if not _called_with_wrong_args(attr):
                raise

            raise NoAppException(
                f"The factory {app_name!r} in module"
                f" {module.__name__!r} could not be called with the"
                " specified arguments."
            ) from e
    else:
        app = attr

    if isinstance(app, Flask):
        logger.debug("<<< Exiting find_app_by_string(module=<%s>,app_name=<%s>)", type(module).__name__, type(app_name).__name__, extra={"event.action": "find_app_by_string"})
        return app

    raise NoAppException(
        "A valid Flask application was not obtained from"
        f" '{module.__name__}:{app_name}'."
    )


def prepare_import(path: str) -> str:
    """Given a filename this will try to calculate the python path, add it
    to the search path and return the actual module name that is expected.
    """
    logger.debug(">>> Entering prepare_import(path=<%s>)", type(path).__name__, extra={"event.action": "prepare_import"})
    path = os.path.realpath(path)
    logger.debug("prepare_import(path=<%s>): path → <%s>", type(path).__name__, type(path).__name__, extra={"event.action": "prepare_import"})

    fname, ext = os.path.splitext(path)
    if ext == ".py":
        path = fname

    if os.path.basename(path) == "__init__":
        path = os.path.dirname(path)

    module_name = []

    # move up until outside package structure (no __init__.py)
    while True:
        path, name = os.path.split(path)
        module_name.append(name)

        if not os.path.exists(os.path.join(path, "__init__.py")):
            break

    if sys.path[0] != path:
        sys.path.insert(0, path)

    result = ".".join(module_name[::-1])
    logger.debug("<<< Exiting prepare_import(path=<%s>)", type(path).__name__, extra={"event.action": "prepare_import"})
    return result


@t.overload
def locate_app(
    module_name: str, app_name: str | None, raise_if_not_found: t.Literal[True] = True
) -> Flask: ...


@t.overload
def locate_app(
    module_name: str, app_name: str | None, raise_if_not_found: t.Literal[False] = ...
) -> Flask | None: ...


def locate_app(
    module_name: str, app_name: str | None, raise_if_not_found: bool = True
) -> Flask | None:
    logger.debug(">>> Entering locate_app(module_name=<%s>,app_name=<%s>,raise_if_not_found=%s)", type(module_name).__name__, type(app_name).__name__, raise_if_not_found, extra={"event.action": "locate_app", "logrite.raise_if_not_found": raise_if_not_found})
    try:
        __import__(module_name)
    except ImportError:
        logger.error("Exception in locate_app(module_name=<%s>,app_name=<%s>,raise_if_not_found=%s): ImportError", type(module_name).__name__, type(app_name).__name__, raise_if_not_found, extra={"event.action": "locate_app", "event.category": "process", "logrite.raise_if_not_found": raise_if_not_found})
        # Reraise the ImportError if it occurred within the imported module.
        # Determine this by checking whether the trace has a depth > 1.
        if sys.exc_info()[2].tb_next:  # type: ignore[union-attr]
            raise NoAppException(
                f"While importing {module_name!r}, an ImportError was"
                f" raised:\n\n{traceback.format_exc()}"
            ) from None
        elif raise_if_not_found:
            raise NoAppException(f"Could not import {module_name!r}.") from None
        else:
            return None

    module = sys.modules[module_name]

    if app_name is None:
        return find_best_app(module)
    else:
        result = find_app_by_string(module, app_name)
        logger.debug("<<< Exiting locate_app(module_name=<%s>,app_name=<%s>,raise_if_not_found=%s)", type(module_name).__name__, type(app_name).__name__, raise_if_not_found, extra={"event.action": "locate_app", "logrite.raise_if_not_found": raise_if_not_found})
        return result


def get_version(ctx: click.Context, param: click.Parameter, value: t.Any) -> None:
    logger.debug(">>> Entering get_version(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "get_version"})
    if not value or ctx.resilient_parsing:
        logger.debug("<<< Exiting get_version(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "get_version"})
        return

    flask_version = importlib.metadata.version("flask")
    werkzeug_version = importlib.metadata.version("werkzeug")

    click.echo(
        f"Python {platform.python_version()}\n"
        f"Flask {flask_version}\n"
        f"Werkzeug {werkzeug_version}",
        color=ctx.color,
    )
    ctx.exit()


version_option = click.Option(
    ["--version"],
    help="Show the Flask version.",
    expose_value=False,
    callback=get_version,
    is_flag=True,
    is_eager=True,
)


class ScriptInfo:
    """Helper object to deal with Flask applications.  This is usually not
    necessary to interface with as it's used internally in the dispatching
    to click.  In future versions of Flask this object will most likely play
    a bigger role.  Typically it's created automatically by the
    :class:`FlaskGroup` but you can also manually create it and pass it
    onwards as click object.

    .. versionchanged:: 3.1
        Added the ``load_dotenv_defaults`` parameter and attribute.
    """

    def __init__(
        self,
        app_import_path: str | None = None,
        create_app: t.Callable[..., Flask] | None = None,
        set_debug_flag: bool = True,
        load_dotenv_defaults: bool = True,
    ) -> None:
        logger.debug(">>> Entering __init__(app_import_path=<%s>,create_app=<%s>,set_debug_flag=%s,load_dotenv_defaults=%s)", type(app_import_path).__name__, type(create_app).__name__, set_debug_flag, load_dotenv_defaults, extra={"event.action": "__init__", "logrite.set_debug_flag": set_debug_flag, "logrite.load_dotenv_defaults": load_dotenv_defaults})
        logger.debug("__init__(app_import_path=<%s>,create_app=<%s>,set_debug_flag=%s,load_dotenv_defaults=%s): load_dotenv_defaults → %s", type(app_import_path).__name__, type(create_app).__name__, set_debug_flag, load_dotenv_defaults, load_dotenv_defaults, extra={"event.action": "__init__", "logrite.set_debug_flag": set_debug_flag, "logrite.load_dotenv_defaults": load_dotenv_defaults})
        #: Optionally the import path for the Flask application.
        self.app_import_path = app_import_path
        logger.debug("__init__(app_import_path=<%s>,create_app=<%s>,set_debug_flag=%s,load_dotenv_defaults=%s): self.app_import_path → <%s>", type(app_import_path).__name__, type(create_app).__name__, set_debug_flag, load_dotenv_defaults, type(app_import_path).__name__, extra={"event.action": "__init__", "logrite.set_debug_flag": set_debug_flag, "logrite.load_dotenv_defaults": load_dotenv_defaults})
        #: Optionally a function that is passed the script info to create
        #: the instance of the application.
        self.create_app = create_app
        logger.debug("__init__(app_import_path=<%s>,create_app=<%s>,set_debug_flag=%s,load_dotenv_defaults=%s): self.create_app → <%s>", type(app_import_path).__name__, type(create_app).__name__, set_debug_flag, load_dotenv_defaults, type(create_app).__name__, extra={"event.action": "__init__", "logrite.set_debug_flag": set_debug_flag, "logrite.load_dotenv_defaults": load_dotenv_defaults})
        #: A dictionary with arbitrary data that can be associated with
        #: this script info.
        self.data: dict[t.Any, t.Any] = {}
        self.set_debug_flag = set_debug_flag
        logger.debug("__init__(app_import_path=<%s>,create_app=<%s>,set_debug_flag=%s,load_dotenv_defaults=%s): self.set_debug_flag → %s", type(app_import_path).__name__, type(create_app).__name__, set_debug_flag, load_dotenv_defaults, set_debug_flag, extra={"event.action": "__init__", "logrite.set_debug_flag": set_debug_flag, "logrite.load_dotenv_defaults": load_dotenv_defaults})

        self.load_dotenv_defaults = get_load_dotenv(load_dotenv_defaults)
        """Whether default ``.flaskenv`` and ``.env`` files should be loaded.

        ``ScriptInfo`` doesn't load anything, this is for reference when doing
        the load elsewhere during processing.

        .. versionadded:: 3.1
        """

        self._loaded_app: Flask | None = None
        logger.debug("<<< Exiting __init__(app_import_path=<%s>,create_app=<%s>,set_debug_flag=%s,load_dotenv_defaults=%s)", type(app_import_path).__name__, type(create_app).__name__, set_debug_flag, load_dotenv_defaults, extra={"event.action": "__init__", "logrite.set_debug_flag": set_debug_flag, "logrite.load_dotenv_defaults": load_dotenv_defaults})

    def load_app(self) -> Flask:
        """Loads the Flask app (if not yet loaded) and returns it.  Calling
        this multiple times will just result in the already loaded app to
        be returned.
        """
        logger.debug(">>> Entering load_app()", extra={"event.action": "load_app"})
        if self._loaded_app is not None:
            return self._loaded_app
        app: Flask | None = None
        if self.create_app is not None:
            app = self.create_app()
        else:
            if self.app_import_path:
                path, name = (
                    re.split(r":(?![\\/])", self.app_import_path, maxsplit=1) + [None]
                )[:2]
                import_name = prepare_import(path)
                app = locate_app(import_name, name)
            else:
                for path in ("wsgi.py", "app.py"):
                    import_name = prepare_import(path)
                    app = locate_app(import_name, None, raise_if_not_found=False)

                    if app is not None:
                        break

        if app is None:
            raise NoAppException(
                "Could not locate a Flask application. Use the"
                " 'flask --app' option, 'FLASK_APP' environment"
                " variable, or a 'wsgi.py' or 'app.py' file in the"
                " current directory."
            )

        if self.set_debug_flag:
            # Update the app's debug flag through the descriptor so that
            # other values repopulate as well.
            app.debug = get_debug_flag()

        self._loaded_app = app
        logger.debug("load_app(): self._loaded_app → <%s>", type(app).__name__, extra={"event.action": "load_app"})
        logger.debug("<<< Exiting load_app()", extra={"event.action": "load_app"})
        return app


pass_script_info = click.make_pass_decorator(ScriptInfo, ensure=True)

F = t.TypeVar("F", bound=t.Callable[..., t.Any])


def with_appcontext(f: F) -> F:
    """Wraps a callback so that it's guaranteed to be executed with the
    script's application context.

    Custom commands (and their options) registered under ``app.cli`` or
    ``blueprint.cli`` will always have an app context available, this
    decorator is not required in that case.

    .. versionchanged:: 2.2
        The app context is active for subcommands as well as the
        decorated callback. The app context is always available to
        ``app.cli`` command and parameter callbacks.
    """
    logger.debug(">>> Entering with_appcontext(f=<%s>)", type(f).__name__, extra={"event.action": "with_appcontext"})

    logger.debug("<<< Exiting with_appcontext(f=<%s>)", type(f).__name__, extra={"event.action": "with_appcontext"})
    @click.pass_context
    def decorator(ctx: click.Context, /, *args: t.Any, **kwargs: t.Any) -> t.Any:
        logger.debug(">>> Entering decorator(ctx=<%s>)", type(ctx).__name__, extra={"event.action": "decorator"})
        if not current_app:
            app = ctx.ensure_object(ScriptInfo).load_app()
            logger.debug("decorator(ctx=<%s>): app → <%s>", type(ctx).__name__, type(app).__name__, extra={"event.action": "decorator"})
            ctx.with_resource(app.app_context())

        result = ctx.invoke(f, *args, **kwargs)
        logger.debug("<<< Exiting decorator(ctx=<%s>)", type(ctx).__name__, extra={"event.action": "decorator"})
        return result

    return update_wrapper(decorator, f)  # type: ignore[return-value]


class AppGroup(click.Group):
    """This works similar to a regular click :class:`~click.Group` but it
    changes the behavior of the :meth:`command` decorator so that it
    automatically wraps the functions in :func:`with_appcontext`.

    Not to be confused with :class:`FlaskGroup`.
    """

    def command(  # type: ignore[override]
        self, *args: t.Any, **kwargs: t.Any
    ) -> t.Callable[[t.Callable[..., t.Any]], click.Command]:
        logger.debug(">>> Entering command()", extra={"event.action": "command"})
        """This works exactly like the method of the same name on a regular
        :class:`click.Group` but it wraps callbacks in :func:`with_appcontext`
        unless it's disabled by passing ``with_appcontext=False``.
        """
        logger.debug("<<< Exiting command()", extra={"event.action": "command"})
        wrap_for_ctx = kwargs.pop("with_appcontext", True)
        logger.debug("command(): wrap_for_ctx → <%s>", type(wrap_for_ctx).__name__, extra={"event.action": "command"})

        def decorator(f: t.Callable[..., t.Any]) -> click.Command:
            logger.debug(">>> Entering decorator(f=<%s>)", type(f).__name__, extra={"event.action": "decorator"})
            if wrap_for_ctx:
                f = with_appcontext(f)
            logger.debug("decorator(f=<%s>): f → <%s>", type(f).__name__, type(f).__name__, extra={"event.action": "decorator"})
            result = super(AppGroup, self).command(*args, **kwargs)(f)  # type: ignore[no-any-return]
            logger.debug("<<< Exiting decorator(f=<%s>)", type(f).__name__, extra={"event.action": "decorator"})
            return result

        return decorator

    def group(  # type: ignore[override]
        self, *args: t.Any, **kwargs: t.Any
    ) -> t.Callable[[t.Callable[..., t.Any]], click.Group]:
        logger.debug(">>> Entering group()", extra={"event.action": "group"})
        """This works exactly like the method of the same name on a regular
        :class:`click.Group` but it defaults the group class to
        :class:`AppGroup`.
        """
        kwargs.setdefault("cls", AppGroup)
        logger.debug("group(): kwargs → <%s>", type(kwargs).__name__, extra={"event.action": "group"})
        result = super().group(*args, **kwargs)  # type: ignore[no-any-return]
        logger.debug("<<< Exiting group()", extra={"event.action": "group"})
        return result


def _set_app(ctx: click.Context, param: click.Option, value: str | None) -> str | None:
    logger.debug(">>> Entering _set_app(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_set_app"})
    if value is None:
        return None

    info = ctx.ensure_object(ScriptInfo)
    info.app_import_path = value
    logger.debug("_set_app(ctx=<%s>,param=<%s>,value=<%s>): info.app_import_path → <%s>", type(ctx).__name__, type(param).__name__, type(value).__name__, type(info.app_import_path).__name__, extra={"event.action": "_set_app"})
    logger.debug("<<< Exiting _set_app(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_set_app"})
    return value


# This option is eager so the app will be available if --help is given.
# --help is also eager, so --app must be before it in the param list.
# no_args_is_help bypasses eager processing, so this option must be
# processed manually in that case to ensure FLASK_APP gets picked up.
_app_option = click.Option(
    ["-A", "--app"],
    metavar="IMPORT",
    help=(
        "The Flask application or factory function to load, in the form 'module:name'."
        " Module can be a dotted import or file path. Name is not required if it is"
        " 'app', 'application', 'create_app', or 'make_app', and can be 'name(args)' to"
        " pass arguments."
    ),
    is_eager=True,
    expose_value=False,
    callback=_set_app,
)


def _set_debug(ctx: click.Context, param: click.Option, value: bool) -> bool | None:
    logger.debug(">>> Entering _set_debug(ctx=<%s>,param=<%s>,value=%s)", type(ctx).__name__, type(param).__name__, value, extra={"event.action": "_set_debug", "logrite.value": value})
    # If the flag isn't provided, it will default to False. Don't use
    # that, let debug be set by env in that case.
    source = ctx.get_parameter_source(param.name)
    logger.debug("_set_debug(ctx=<%s>,param=<%s>,value=%s): source → <%s>", type(ctx).__name__, type(param).__name__, value, type(source).__name__, extra={"event.action": "_set_debug", "logrite.value": value})

    if source is not None and source in (
        ParameterSource.DEFAULT,
        ParameterSource.DEFAULT_MAP,
    ):
        return None

    # Set with env var instead of ScriptInfo.load so that it can be
    # accessed early during a factory function.
    os.environ["FLASK_DEBUG"] = "1" if value else "0"
    logger.debug("<<< Exiting _set_debug(ctx=<%s>,param=<%s>,value=%s)", type(ctx).__name__, type(param).__name__, value, extra={"event.action": "_set_debug", "logrite.value": value})
    return value


_debug_option = click.Option(
    ["--debug/--no-debug"],
    help="Set debug mode.",
    expose_value=False,
    callback=_set_debug,
)


def _env_file_callback(
    ctx: click.Context, param: click.Option, value: str | None
) -> str | None:
    logger.debug(">>> Entering _env_file_callback(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_env_file_callback"})
    try:
        import dotenv  # noqa: F401
    except ImportError:
        logger.error("Exception in _env_file_callback(ctx=<%s>,param=<%s>,value=<%s>): ImportError", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_env_file_callback", "event.category": "process"})
        # Only show an error if a value was passed, otherwise we still want to
        # call load_dotenv and show a message without exiting.
        if value is not None:
            raise click.BadParameter(
                "python-dotenv must be installed to load an env file.",
                ctx=ctx,
                param=param,
            ) from None

    # Load if a value was passed, or we want to load default files, or both.
    if value is not None or ctx.obj.load_dotenv_defaults:
        load_dotenv(value, load_defaults=ctx.obj.load_dotenv_defaults)

    logger.debug("<<< Exiting _env_file_callback(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_env_file_callback"})
    return value


# This option is eager so env vars are loaded as early as possible to be
# used by other options.
_env_file_option = click.Option(
    ["-e", "--env-file"],
    type=click.Path(exists=True, dir_okay=False),
    help=(
        "Load environment variables from this file, taking precedence over"
        " those set by '.env' and '.flaskenv'. Variables set directly in the"
        " environment take highest precedence. python-dotenv must be installed."
    ),
    is_eager=True,
    expose_value=False,
    callback=_env_file_callback,
)


class FlaskGroup(AppGroup):
    """Special subclass of the :class:`AppGroup` group that supports
    loading more commands from the configured Flask app.  Normally a
    developer does not have to interface with this class but there are
    some very advanced use cases for which it makes sense to create an
    instance of this. see :ref:`custom-scripts`.

    :param add_default_commands: if this is True then the default run and
        shell commands will be added.
    :param add_version_option: adds the ``--version`` option.
    :param create_app: an optional callback that is passed the script info and
        returns the loaded app.
    :param load_dotenv: Load the nearest :file:`.env` and :file:`.flaskenv`
        files to set environment variables. Will also change the working
        directory to the directory containing the first file found.
    :param set_debug_flag: Set the app's debug flag.

    .. versionchanged:: 3.1
        ``-e path`` takes precedence over default ``.env`` and ``.flaskenv`` files.

    .. versionchanged:: 2.2
        Added the ``-A/--app``, ``--debug/--no-debug``, ``-e/--env-file`` options.

    .. versionchanged:: 2.2
        An app context is pushed when running ``app.cli`` commands, so
        ``@with_appcontext`` is no longer required for those commands.

    .. versionchanged:: 1.0
        If installed, python-dotenv will be used to load environment variables
        from :file:`.env` and :file:`.flaskenv` files.
    """

    def __init__(
        self,
        add_default_commands: bool = True,
        create_app: t.Callable[..., Flask] | None = None,
        add_version_option: bool = True,
        load_dotenv: bool = True,
        set_debug_flag: bool = True,
        **extra: t.Any,
    ) -> None:
        logger.debug(">>> Entering __init__(add_default_commands=%s,create_app=<%s>,add_version_option=%s,load_dotenv=%s,set_debug_flag=%s)", add_default_commands, type(create_app).__name__, add_version_option, load_dotenv, set_debug_flag, extra={"event.action": "__init__", "logrite.add_default_commands": add_default_commands, "logrite.add_version_option": add_version_option, "logrite.load_dotenv": load_dotenv, "logrite.set_debug_flag": set_debug_flag})
        params: list[click.Parameter] = list(extra.pop("params", None) or ())
        # Processing is done with option callbacks instead of a group
        # callback. This allows users to make a custom group callback
        # without losing the behavior. --env-file must come first so
        # that it is eagerly evaluated before --app.
        params.extend((_env_file_option, _app_option, _debug_option))

        if add_version_option:
            params.append(version_option)

        if "context_settings" not in extra:
            extra["context_settings"] = {}

        extra["context_settings"].setdefault("auto_envvar_prefix", "FLASK")

        super().__init__(params=params, **extra)

        self.create_app = create_app
        logger.debug("__init__(add_default_commands=%s,create_app=<%s>,add_version_option=%s,load_dotenv=%s,set_debug_flag=%s): self.create_app → <%s>", add_default_commands, type(create_app).__name__, add_version_option, load_dotenv, set_debug_flag, type(create_app).__name__, extra={"event.action": "__init__", "logrite.add_default_commands": add_default_commands, "logrite.add_version_option": add_version_option, "logrite.load_dotenv": load_dotenv, "logrite.set_debug_flag": set_debug_flag})
        self.load_dotenv = load_dotenv
        logger.debug("__init__(add_default_commands=%s,create_app=<%s>,add_version_option=%s,load_dotenv=%s,set_debug_flag=%s): self.load_dotenv → %s", add_default_commands, type(create_app).__name__, add_version_option, load_dotenv, set_debug_flag, load_dotenv, extra={"event.action": "__init__", "logrite.add_default_commands": add_default_commands, "logrite.add_version_option": add_version_option, "logrite.load_dotenv": load_dotenv, "logrite.set_debug_flag": set_debug_flag})
        self.set_debug_flag = set_debug_flag
        logger.debug("__init__(add_default_commands=%s,create_app=<%s>,add_version_option=%s,load_dotenv=%s,set_debug_flag=%s): self.set_debug_flag → %s", add_default_commands, type(create_app).__name__, add_version_option, load_dotenv, set_debug_flag, set_debug_flag, extra={"event.action": "__init__", "logrite.add_default_commands": add_default_commands, "logrite.add_version_option": add_version_option, "logrite.load_dotenv": load_dotenv, "logrite.set_debug_flag": set_debug_flag})

        if add_default_commands:
            self.add_command(run_command)
            self.add_command(shell_command)
            self.add_command(routes_command)

        self._loaded_plugin_commands = False
        logger.debug("__init__(add_default_commands=%s,create_app=<%s>,add_version_option=%s,load_dotenv=%s,set_debug_flag=%s): self._loaded_plugin_commands → %s", add_default_commands, type(create_app).__name__, add_version_option, load_dotenv, set_debug_flag, False, extra={"event.action": "__init__", "logrite.add_default_commands": add_default_commands, "logrite.add_version_option": add_version_option, "logrite.load_dotenv": load_dotenv, "logrite.set_debug_flag": set_debug_flag})
        logger.debug("<<< Exiting __init__(add_default_commands=%s,create_app=<%s>,add_version_option=%s,load_dotenv=%s,set_debug_flag=%s)", add_default_commands, type(create_app).__name__, add_version_option, load_dotenv, set_debug_flag, extra={"event.action": "__init__", "logrite.add_default_commands": add_default_commands, "logrite.add_version_option": add_version_option, "logrite.load_dotenv": load_dotenv, "logrite.set_debug_flag": set_debug_flag})

    def _load_plugin_commands(self) -> None:
        logger.debug(">>> Entering _load_plugin_commands()", extra={"event.action": "_load_plugin_commands"})
        if self._loaded_plugin_commands:
            logger.debug("<<< Exiting _load_plugin_commands()", extra={"event.action": "_load_plugin_commands"})
            return

        for ep in importlib.metadata.entry_points(group="flask.commands"):
            self.add_command(ep.load(), ep.name)

        self._loaded_plugin_commands = True
        logger.debug("_load_plugin_commands(): self._loaded_plugin_commands → %s", True, extra={"event.action": "_load_plugin_commands"})

    def get_command(self, ctx: click.Context, name: str) -> click.Command | None:
        logger.debug(">>> Entering get_command(ctx=<%s>,name=<%s>)", type(ctx).__name__, type(name).__name__, extra={"event.action": "get_command"})
        self._load_plugin_commands()
        # Look up built-in and plugin commands, which should be
        # available even if the app fails to load.
        rv = super().get_command(ctx, name)
        logger.debug("get_command(ctx=<%s>,name=<%s>): rv → <%s>", type(ctx).__name__, type(name).__name__, type(rv).__name__, extra={"event.action": "get_command"})

        if rv is not None:
            return rv

        info = ctx.ensure_object(ScriptInfo)

        # Look up commands provided by the app, showing an error and
        # continuing if the app couldn't be loaded.
        try:
            app = info.load_app()
        except NoAppException as e:
            logger.error("Exception in get_command(ctx=<%s>,name=<%s>): <%s>", type(ctx).__name__, type(name).__name__, type(e).__name__, extra={"event.action": "get_command", "event.category": "process"})
            click.secho(f"Error: {e.format_message()}\n", err=True, fg="red")
            return None

        # Push an app context for the loaded app unless it is already
        # active somehow. This makes the context available to parameter
        # and command callbacks without needing @with_appcontext.
        if not current_app or current_app._get_current_object() is not app:
            ctx.with_resource(app.app_context())

        result = app.cli.get_command(ctx, name)
        logger.debug("<<< Exiting get_command(ctx=<%s>,name=<%s>)", type(ctx).__name__, type(name).__name__, extra={"event.action": "get_command"})
        return result

    def list_commands(self, ctx: click.Context) -> list[str]:
        logger.debug(">>> Entering list_commands(ctx=<%s>)", type(ctx).__name__, extra={"event.action": "list_commands"})
        self._load_plugin_commands()
        # Start with the built-in and plugin commands.
        rv = set(super().list_commands(ctx))
        logger.debug("list_commands(ctx=<%s>): rv → <%s>", type(ctx).__name__, type(rv).__name__, extra={"event.action": "list_commands"})
        info = ctx.ensure_object(ScriptInfo)
        logger.debug("list_commands(ctx=<%s>): info → <%s>", type(ctx).__name__, type(info).__name__, extra={"event.action": "list_commands"})

        # Add commands provided by the app, showing an error and
        # continuing if the app couldn't be loaded.
        try:
            rv.update(info.load_app().cli.list_commands(ctx))
        except NoAppException as e:
            logger.error("Exception in list_commands(ctx=<%s>): <%s>", type(ctx).__name__, type(e).__name__, extra={"event.action": "list_commands", "event.category": "process"})
            # When an app couldn't be loaded, show the error message
            # without the traceback.
            click.secho(f"Error: {e.format_message()}\n", err=True, fg="red")
        except Exception:
            # When any other errors occurred during loading, show the
            # full traceback.
            click.secho(f"{traceback.format_exc()}\n", err=True, fg="red")

        result = sorted(rv)
        logger.debug("<<< Exiting list_commands(ctx=<%s>)", type(ctx).__name__, extra={"event.action": "list_commands"})
        return result

    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: click.Context | None = None,
        **extra: t.Any,
    ) -> click.Context:
        logger.debug(">>> Entering make_context(info_name=<%s>,args=<%s>,parent=<%s>)", type(info_name).__name__, type(args).__name__, type(parent).__name__, extra={"event.action": "make_context"})
        # Set a flag to tell app.run to become a no-op. If app.run was
        # not in a __name__ == __main__ guard, it would start the server
        # when importing, blocking whatever command is being called.
        os.environ["FLASK_RUN_FROM_CLI"] = "true"

        if "obj" not in extra and "obj" not in self.context_settings:
            extra["obj"] = ScriptInfo(
                create_app=self.create_app,
                set_debug_flag=self.set_debug_flag,
                load_dotenv_defaults=self.load_dotenv,
            )

        result = super().make_context(info_name, args, parent=parent, **extra)
        logger.debug("<<< Exiting make_context(info_name=<%s>,args=<%s>,parent=<%s>)", type(info_name).__name__, type(args).__name__, type(parent).__name__, extra={"event.action": "make_context"})
        return result

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        logger.debug(">>> Entering parse_args(ctx=<%s>,args=<%s>)", type(ctx).__name__, type(args).__name__, extra={"event.action": "parse_args"})
        if (not args and self.no_args_is_help) or (
            len(args) == 1 and args[0] in self.get_help_option_names(ctx)
        ):
            # Attempt to load --env-file and --app early in case they
            # were given as env vars. Otherwise no_args_is_help will not
            # see commands from app.cli.
            _env_file_option.handle_parse_result(ctx, {}, [])
            _app_option.handle_parse_result(ctx, {}, [])

        result = super().parse_args(ctx, args)
        logger.debug("<<< Exiting parse_args(ctx=<%s>,args=<%s>)", type(ctx).__name__, type(args).__name__, extra={"event.action": "parse_args"})
        return result


def _path_is_ancestor(path: str, other: str) -> bool:
    """Take ``other`` and remove the length of ``path`` from it. Then join it
    to ``path``. If it is the original value, ``path`` is an ancestor of
    ``other``."""
    logger.debug(">>> Entering _path_is_ancestor(path=<%s>,other=<%s>)", type(path).__name__, type(other).__name__, extra={"event.action": "_path_is_ancestor"})
    result = os.path.join(path, other[len(path) :].lstrip(os.sep)) == other
    logger.debug("<<< Exiting _path_is_ancestor(path=<%s>,other=<%s>)", type(path).__name__, type(other).__name__, extra={"event.action": "_path_is_ancestor"})
    return result


def load_dotenv(
    path: str | os.PathLike[str] | None = None, load_defaults: bool = True
) -> bool:
    logger.debug(">>> Entering load_dotenv(path=<%s>,load_defaults=%s)", type(path).__name__, load_defaults, extra={"event.action": "load_dotenv", "logrite.load_defaults": load_defaults})
    """Load "dotenv" files to set environment variables. A given path takes
    precedence over ``.env``, which takes precedence over ``.flaskenv``. After
    loading and combining these files, values are only set if the key is not
    already set in ``os.environ``.

    This is a no-op if `python-dotenv`_ is not installed.

    .. _python-dotenv: https://github.com/theskumar/python-dotenv#readme

    :param path: Load the file at this location.
    :param load_defaults: Search for and load the default ``.flaskenv`` and
        ``.env`` files.
    :return: ``True`` if at least one env var was loaded.

    .. versionchanged:: 3.1
        Added the ``load_defaults`` parameter. A given path takes precedence
        over default files.

    .. versionchanged:: 2.0
        The current directory is not changed to the location of the
        loaded file.

    .. versionchanged:: 2.0
        When loading the env files, set the default encoding to UTF-8.

    .. versionchanged:: 1.1.0
        Returns ``False`` when python-dotenv is not installed, or when
        the given path isn't a file.

    .. versionadded:: 1.0
    """
    try:
        import dotenv
    except ImportError:
        logger.error("Exception in load_dotenv(path=<%s>,load_defaults=%s): ImportError", type(path).__name__, load_defaults, extra={"event.action": "load_dotenv", "event.category": "process", "logrite.load_defaults": load_defaults})
        if path or os.path.isfile(".env") or os.path.isfile(".flaskenv"):
            click.secho(
                " * Tip: There are .env files present. Install python-dotenv"
                " to use them.",
                fg="yellow",
                err=True,
            )

        return False

    data: dict[str, str | None] = {}

    if load_defaults:
        for default_name in (".flaskenv", ".env"):
            if not (default_path := dotenv.find_dotenv(default_name, usecwd=True)):
                continue

            data |= dotenv.dotenv_values(default_path, encoding="utf-8")

    if path is not None and os.path.isfile(path):
        data |= dotenv.dotenv_values(path, encoding="utf-8")

    for key, value in data.items():
        if key in os.environ or value is None:
            continue

        os.environ[key] = value

    result = bool(data)  # True if at least one env var was loaded.
    logger.debug("<<< Exiting load_dotenv(path=<%s>,load_defaults=%s)", type(path).__name__, load_defaults, extra={"event.action": "load_dotenv", "logrite.load_defaults": load_defaults})
    return result


def show_server_banner(debug: bool, app_import_path: str | None) -> None:
    """Show extra startup messages the first time the server is run,
    ignoring the reloader.
    """
    logger.debug(">>> Entering show_server_banner(debug=%s,app_import_path=<%s>)", debug, type(app_import_path).__name__, extra={"event.action": "show_server_banner", "logrite.debug": debug})
    if is_running_from_reloader():
        logger.debug("<<< Exiting show_server_banner(debug=%s,app_import_path=<%s>)", debug, type(app_import_path).__name__, extra={"event.action": "show_server_banner", "logrite.debug": debug})
        return

    if app_import_path is not None:
        click.echo(f" * Serving Flask app '{app_import_path}'")

    if debug is not None:
        click.echo(f" * Debug mode: {'on' if debug else 'off'}")


class CertParamType(click.ParamType):  # type: ignore[type-arg]
    """Click option type for the ``--cert`` option. Allows either an
    existing file, the string ``'adhoc'``, or an import for a
    :class:`~ssl.SSLContext` object.
    """

    name = "path"

    def __init__(self) -> None:
        logger.debug(">>> Entering __init__()", extra={"event.action": "__init__"})
        self.path_type = click.Path(exists=True, dir_okay=False, resolve_path=True)
        logger.debug("__init__(): self.path_type → %s", self.path_type, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__()", extra={"event.action": "__init__"})

    def convert(
        self, value: t.Any, param: click.Parameter | None, ctx: click.Context | None
    ) -> t.Any:
        logger.debug(">>> Entering convert(value=<%s>,param=<%s>,ctx=<%s>)", type(value).__name__, type(param).__name__, type(ctx).__name__, extra={"event.action": "convert"})
        try:
            import ssl
        except ImportError:
            logger.error("Exception in convert(value=<%s>,param=<%s>,ctx=<%s>): ImportError", type(value).__name__, type(param).__name__, type(ctx).__name__, extra={"event.action": "convert", "event.category": "process"})
            raise click.BadParameter(
                'Using "--cert" requires Python to be compiled with SSL support.',
                ctx,
                param,
            ) from None

        try:
            result = self.path_type(value, param, ctx)
            logger.debug("<<< Exiting convert(value=<%s>,param=<%s>,ctx=<%s>)", type(value).__name__, type(param).__name__, type(ctx).__name__, extra={"event.action": "convert"})
            return result
        except click.BadParameter:
            logger.error("Exception in convert(value=<%s>,param=<%s>,ctx=<%s>): click.BadParameter", type(value).__name__, type(param).__name__, type(ctx).__name__, extra={"event.action": "convert", "event.category": "process"})
            value = click.STRING(value, param, ctx).lower()  # type: ignore[union-attr]

            if value == "adhoc":
                try:
                    import cryptography  # noqa: F401
                except ImportError:
                    raise click.BadParameter(
                        "Using ad-hoc certificates requires the cryptography library.",
                        ctx,
                        param,
                    ) from None

                return value

            obj = import_string(value, silent=True)

            if isinstance(obj, ssl.SSLContext):
                return obj

            raise


def _validate_key(ctx: click.Context, param: click.Parameter, value: t.Any) -> t.Any:
    """The ``--key`` option must be specified when ``--cert`` is a file.
    Modifies the ``cert`` param to be a ``(cert, key)`` pair if needed.
    """
    logger.debug(">>> Entering _validate_key(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_validate_key"})
    cert = ctx.params.get("cert")
    logger.debug("_validate_key(ctx=<%s>,param=<%s>,value=<%s>): cert → <%s>", type(ctx).__name__, type(param).__name__, type(value).__name__, type(cert).__name__, extra={"event.action": "_validate_key"})
    is_adhoc = cert == "adhoc"
    logger.debug("_validate_key(ctx=<%s>,param=<%s>,value=<%s>): is_adhoc → <%s>", type(ctx).__name__, type(param).__name__, type(value).__name__, type(is_adhoc).__name__, extra={"event.action": "_validate_key"})

    try:
        import ssl
    except ImportError:
        logger.error("Exception in _validate_key(ctx=<%s>,param=<%s>,value=<%s>): ImportError", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_validate_key", "event.category": "process"})
        is_context = False
        logger.debug("_validate_key(ctx=<%s>,param=<%s>,value=<%s>): is_context → <%s>", type(ctx).__name__, type(param).__name__, type(value).__name__, type(is_context).__name__, extra={"event.action": "_validate_key"})
    else:
        is_context = isinstance(cert, ssl.SSLContext)

    if value is not None:
        if is_adhoc:
            raise click.BadParameter(
                'When "--cert" is "adhoc", "--key" is not used.', ctx, param
            )

        if is_context:
            raise click.BadParameter(
                'When "--cert" is an SSLContext object, "--key" is not used.',
                ctx,
                param,
            )

        if not cert:
            raise click.BadParameter('"--cert" must also be specified.', ctx, param)

        ctx.params["cert"] = cert, value

    else:
        if cert and not (is_adhoc or is_context):
            raise click.BadParameter('Required when using "--cert".', ctx, param)

    logger.debug("<<< Exiting _validate_key(ctx=<%s>,param=<%s>,value=<%s>)", type(ctx).__name__, type(param).__name__, type(value).__name__, extra={"event.action": "_validate_key"})
    return value


class SeparatedPathType(click.Path):
    """Click option type that accepts a list of values separated by the
    OS's path separator (``:``, ``;`` on Windows). Each value is
    validated as a :class:`click.Path` type.
    """

    def convert(
        self, value: t.Any, param: click.Parameter | None, ctx: click.Context | None
    ) -> t.Any:
        items = self.split_envvar_value(value)
        logger.debug("convert(value=<%s>,param=<%s>,ctx=<%s>): items → <%s>", type(value).__name__, type(param).__name__, type(ctx).__name__, type(items).__name__, extra={"event.action": "convert"})
        # can't call no-arg super() inside list comprehension until Python 3.12
        super_convert = super().convert
        logger.debug("convert(value=<%s>,param=<%s>,ctx=<%s>): super_convert → <%s>", type(value).__name__, type(param).__name__, type(ctx).__name__, type(super_convert).__name__, extra={"event.action": "convert"})
        return [super_convert(item, param, ctx) for item in items]


@click.command("run", short_help="Run a development server.")
@click.option("--host", "-h", default="127.0.0.1", help="The interface to bind to.")
@click.option("--port", "-p", default=5000, help="The port to bind to.")
@click.option(
    "--cert",
    type=CertParamType(),
    help="Specify a certificate file to use HTTPS.",
    is_eager=True,
)
@click.option(
    "--key",
    type=click.Path(exists=True, dir_okay=False, resolve_path=True),
    callback=_validate_key,
    expose_value=False,
    help="The key file to use when specifying a certificate.",
)
@click.option(
    "--reload/--no-reload",
    default=None,
    help="Enable or disable the reloader. By default the reloader "
    "is active if debug is enabled.",
)
@click.option(
    "--debugger/--no-debugger",
    default=None,
    help="Enable or disable the debugger. By default the debugger "
    "is active if debug is enabled.",
)
@click.option(
    "--with-threads/--without-threads",
    default=True,
    help="Enable or disable multithreading.",
)
@click.option(
    "--extra-files",
    default=None,
    type=SeparatedPathType(),
    help=(
        "Extra files that trigger a reload on change. Multiple paths"
        f" are separated by {os.path.pathsep!r}."
    ),
)
@click.option(
    "--exclude-patterns",
    default=None,
    type=SeparatedPathType(),
    help=(
        "Files matching these fnmatch patterns will not trigger a reload"
        " on change. Multiple patterns are separated by"
        f" {os.path.pathsep!r}."
    ),
)
@pass_script_info
def run_command(
    info: ScriptInfo,
    host: str,
    port: int,
    reload: bool,
    debugger: bool,
    with_threads: bool,
    cert: ssl.SSLContext | tuple[str, str | None] | t.Literal["adhoc"] | None,
    extra_files: list[str] | None,
    exclude_patterns: list[str] | None,
) -> None:
    logger.debug(">>> Entering run_command(info=<%s>,host=<%s>,port=%s,reload=%s,debugger=%s,with_threads=%s,cert=<%s>,extra_files=<%s>,exclude_patterns=<%s>)", type(info).__name__, type(host).__name__, port, reload, debugger, with_threads, type(cert).__name__, type(extra_files).__name__, type(exclude_patterns).__name__, extra={"event.action": "run_command", "logrite.port": port, "logrite.reload": reload, "logrite.debugger": debugger, "logrite.with_threads": with_threads})
    """Run a local development server.

    This server is for development purposes only. It does not provide
    the stability, security, or performance of production WSGI servers.

    The reloader and debugger are enabled by default with the '--debug'
    option.
    """
    try:
        logger.debug("<<< Exiting run_command(info=<%s>,host=<%s>,port=%s,reload=%s,debugger=%s,with_threads=%s,cert=<%s>,extra_files=<%s>,exclude_patterns=<%s>)", type(info).__name__, type(host).__name__, port, reload, debugger, with_threads, type(cert).__name__, type(extra_files).__name__, type(exclude_patterns).__name__, extra={"event.action": "run_command", "logrite.port": port, "logrite.reload": reload, "logrite.debugger": debugger, "logrite.with_threads": with_threads})
        app: WSGIApplication = info.load_app()  # pyright: ignore
    except Exception as e:
        if is_running_from_reloader():
            # When reloading, print out the error immediately, but raise
            # it later so the debugger or server can handle it.
            traceback.print_exc()
            err = e

            def app(
                environ: WSGIEnvironment, start_response: StartResponse
            ) -> cabc.Iterable[bytes]:
                logger.debug(">>> Entering app(environ=<%s>,start_response=<%s>)", type(environ).__name__, type(start_response).__name__, extra={"event.action": "app"})
                logger.debug("<<< Exiting app(environ=<%s>,start_response=<%s>)", type(environ).__name__, type(start_response).__name__, extra={"event.action": "app"})
                raise err from None

        else:
            # When not reloading, raise the error immediately so the
            # command fails.
            raise e from None

    debug = get_debug_flag()

    if reload is None:
        reload = debug

    if debugger is None:
        debugger = debug

    show_server_banner(debug, info.app_import_path)

    run_simple(
        host,
        port,
        app,
        use_reloader=reload,
        use_debugger=debugger,
        threaded=with_threads,
        ssl_context=cert,
        extra_files=extra_files,
        exclude_patterns=exclude_patterns,
    )


run_command.params.insert(0, _debug_option)


@click.command("shell", short_help="Run a shell in the app context.")
@with_appcontext
def shell_command() -> None:
    """Run an interactive Python shell in the context of a given
    Flask application.  The application will populate the default
    namespace of this shell according to its configuration.

    This is useful for executing small snippets of management code
    without having to manually configure the application.
    """
    logger.debug(">>> Entering shell_command()", extra={"event.action": "shell_command"})
    import code

    banner = (
        f"Python {sys.version} on {sys.platform}\n"
        f"App: {current_app.import_name}\n"
        f"Instance: {current_app.instance_path}"
    )
    ctx: dict[str, t.Any] = {}

    # Support the regular Python interpreter startup script if someone
    # is using it.
    startup = os.environ.get("PYTHONSTARTUP")
    logger.debug("shell_command(): startup → <%s>", type(startup).__name__, extra={"event.action": "shell_command"})
    if startup and os.path.isfile(startup):
        with open(startup) as f:
            eval(compile(f.read(), startup, "exec"), ctx)

    ctx.update(current_app.make_shell_context())

    # Site, customize, or startup script can set a hook to call when
    # entering interactive mode. The default one sets up readline with
    # tab and history completion.
    interactive_hook = getattr(sys, "__interactivehook__", None)
    logger.debug("shell_command(): interactive_hook → <%s>", type(interactive_hook).__name__, extra={"event.action": "shell_command"})

    if interactive_hook is not None:
        try:
            import readline
            from rlcompleter import Completer
        except ImportError:
            logger.error("Exception in shell_command(): ImportError", extra={"event.action": "shell_command", "event.category": "process"})
            pass
        else:
            # rlcompleter uses __main__.__dict__ by default, which is
            # flask.__main__. Use the shell context instead.
            readline.set_completer(Completer(ctx).complete)
            logger.debug("shell_command(): readline → <%s>", type(readline).__name__, extra={"event.action": "shell_command"})

        interactive_hook()

    code.interact(banner=banner, local=ctx)
    logger.debug("<<< Exiting shell_command()", extra={"event.action": "shell_command"})


@click.command("routes", short_help="Show the routes for the app.")
@click.option(
    "--sort",
    "-s",
    type=click.Choice(("endpoint", "methods", "domain", "rule", "match")),
    default="endpoint",
    help=(
        "Method to sort routes by. 'match' is the order that Flask will match routes"
        " when dispatching a request."
    ),
)
@click.option("--all-methods", is_flag=True, help="Show HEAD and OPTIONS methods.")
@with_appcontext
def routes_command(sort: str, all_methods: bool) -> None:
    """Show all registered routes with endpoints and methods."""
    logger.debug(">>> Entering routes_command(sort=<%s>,all_methods=%s)", type(sort).__name__, all_methods, extra={"event.action": "routes_command", "logrite.all_methods": all_methods})
    rules = list(current_app.url_map.iter_rules())
    logger.debug("routes_command(sort=<%s>,all_methods=%s): rules → <%s>", type(sort).__name__, all_methods, type(rules).__name__, extra={"event.action": "routes_command", "logrite.all_methods": all_methods})

    if not rules:
        click.echo("No routes were registered.")
        logger.debug("<<< Exiting routes_command(sort=<%s>,all_methods=%s)", type(sort).__name__, all_methods, extra={"event.action": "routes_command", "logrite.all_methods": all_methods})
        return

    ignored_methods = set() if all_methods else {"HEAD", "OPTIONS"}
    host_matching = current_app.url_map.host_matching
    has_domain = any(rule.host if host_matching else rule.subdomain for rule in rules)
    rows = []

    for rule in rules:
        row = [
            rule.endpoint,
            ", ".join(sorted((rule.methods or set()) - ignored_methods)),
        ]

        if has_domain:
            row.append((rule.host if host_matching else rule.subdomain) or "")

        row.append(rule.rule)
        rows.append(row)

    headers = ["Endpoint", "Methods"]
    sorts = ["endpoint", "methods"]

    if has_domain:
        headers.append("Host" if host_matching else "Subdomain")
        sorts.append("domain")

    headers.append("Rule")
    sorts.append("rule")

    try:
        rows.sort(key=itemgetter(sorts.index(sort)))
    except ValueError:
        logger.error("Exception in routes_command(sort=<%s>,all_methods=%s): ValueError", type(sort).__name__, all_methods, extra={"event.action": "routes_command", "event.category": "process", "logrite.all_methods": all_methods})
        pass

    rows.insert(0, headers)
    widths = [max(len(row[i]) for row in rows) for i in range(len(headers))]
    rows.insert(1, ["-" * w for w in widths])
    template = "  ".join(f"{{{i}:<{w}}}" for i, w in enumerate(widths))

    for row in rows:
        click.echo(template.format(*row))


cli = FlaskGroup(
    name="flask",
    help="""\
A general utility script for Flask applications.

An application to load must be given with the '--app' option,
'FLASK_APP' environment variable, or with a 'wsgi.py' or 'app.py' file
in the current directory.
""",
)


def main() -> None:
    logger.debug(">>> Entering main()", extra={"event.action": "main"})
    cli.main()
    logger.debug("<<< Exiting main()", extra={"event.action": "main"})


if __name__ == "__main__":
    main()
