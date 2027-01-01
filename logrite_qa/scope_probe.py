"""Scope probe for the 19 Nov QA retest: the three shapes that produced NameError logs."""
import sqlite3
import time
import logging
logger = logging.getLogger(__name__)


def reference_col(tablename, nullable=False, pk_name="id"):
    """A foreign key column.

    Usage: ::

        category_id = reference_col('category')
        category = relationship('Category', backref='categories')
    """
    logger.debug(">>> Entering reference_col(tablename=<%s>,nullable=<%s>,pk_name=<%s>)", type(tablename).__name__, type(nullable).__name__, type(pk_name).__name__, extra={"event.action": "reference_col"})
    logger.debug("<<< Exiting reference_col(tablename=<%s>,nullable=<%s>,pk_name=<%s>)", type(tablename).__name__, type(nullable).__name__, type(pk_name).__name__, extra={"event.action": "reference_col"})
    return (tablename, nullable, pk_name)


def fetch_rows(conn):
    """Read one row, so the database rule asks for a timer."""
    logger.debug(">>> Entering fetch_rows(conn=<%s>)", type(conn).__name__, extra={"event.action": "fetch_rows"})
    __log_start = time.time()
    cursor = conn.execute("select 1")
    logger.info("fetch_rows(conn)=<%s>: find operation took %s ms", type(conn).__name__, int((time.time() - __log_start) * 1000), extra={"event.action": "fetch_rows", "event.category": "database"})
    logger.debug("fetch_rows(conn=<%s>): cursor → <%s>", type(conn).__name__, type(cursor).__name__, extra={"event.action": "fetch_rows"})
    rows = cursor.fetchall()
    logger.debug("fetch_rows(conn=<%s>): rows → <%s>", type(conn).__name__, type(rows).__name__, extra={"event.action": "fetch_rows"})
    logger.debug("<<< Exiting fetch_rows(conn=<%s>)", type(conn).__name__, extra={"event.action": "fetch_rows"})
    return rows


def open_store(path):
    logger.debug(">>> Entering open_store(path=<%s>)", type(path).__name__, extra={"event.action": "open_store"})
    connection = sqlite3.connect(path)
    logger.debug("open_store(path=<%s>): connection → <%s>", type(path).__name__, type(connection).__name__, extra={"event.action": "open_store"})
    logger.debug("<<< Exiting open_store(path=<%s>)", type(path).__name__, extra={"event.action": "open_store"})
    return connection


class Article:
    def __init__(self, author, title, body, description, slug):
        logger.debug(">>> Entering __init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>)", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, extra={"event.action": "__init__"})
        self.author = author
        logger.debug("__init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>): self.author → <%s>", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, type(author).__name__, extra={"event.action": "__init__"})
        self.title = title
        logger.debug("__init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>): self.title → <%s>", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, type(title).__name__, extra={"event.action": "__init__"})
        self.body = body
        logger.debug("__init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>): self.body → <%s>", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, type(body).__name__, extra={"event.action": "__init__"})
        self.description = description
        logger.debug("__init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>): self.description → <%s>", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, type(description).__name__, extra={"event.action": "__init__"})
        self.slug = slug
        logger.debug("__init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>): self.slug → <%s>", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, type(slug).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__(author=<%s>,title=<%s>,body=<%s>,description=<%s>,slug=<%s>)", type(author).__name__, type(title).__name__, type(body).__name__, type(description).__name__, type(slug).__name__, extra={"event.action": "__init__"})


class Tags:
    def __init__(self, tagname):
        logger.debug(">>> Entering __init__(tagname=<%s>)", type(tagname).__name__, extra={"event.action": "__init__"})
        self.tagname = tagname
        logger.debug("__init__(tagname=<%s>): self.tagname → <%s>", type(tagname).__name__, type(tagname).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__(tagname=<%s>)", type(tagname).__name__, extra={"event.action": "__init__"})


class Comment:
    def __init__(self, body, author):
        logger.debug(">>> Entering __init__(body=<%s>,author=<%s>)", type(body).__name__, type(author).__name__, extra={"event.action": "__init__"})
        self.body = body
        logger.debug("__init__(body=<%s>,author=<%s>): self.body → <%s>", type(body).__name__, type(author).__name__, type(body).__name__, extra={"event.action": "__init__"})
        self.author = author
        logger.debug("__init__(body=<%s>,author=<%s>): self.author → <%s>", type(body).__name__, type(author).__name__, type(author).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__(body=<%s>,author=<%s>)", type(body).__name__, type(author).__name__, extra={"event.action": "__init__"})


class User:
    def __init__(self, username, email, password):
        logger.debug(">>> Entering __init__(username=<%s>,email=<redacted>,password=<redacted>)", type(username).__name__, extra={"event.action": "__init__"})
        self.username = username
        logger.debug("__init__(username=<%s>,email=<redacted>,password=<redacted>): self.username → <%s>", type(username).__name__, type(username).__name__, extra={"event.action": "__init__"})
        self.email = email
        logger.debug("__init__(username=<%s>,email=<redacted>,password=<redacted>): self.email → <redacted>", type(username).__name__, extra={"event.action": "__init__"})
        logger.debug("<<< Exiting __init__(username=<%s>,email=<redacted>,password=<redacted>)", type(username).__name__, extra={"event.action": "__init__"})
        self.password_hash = password + "-hashed"

    def set_password(self, password):
        logger.debug(">>> Entering set_password(password=<redacted>)", extra={"event.action": "set_password"})
        self.password_hash = password + "-hashed"
        logger.debug("set_password(password=<redacted>): self.password_hash → <redacted>", extra={"event.action": "set_password"})
        logger.debug("<<< Exiting set_password(password=<redacted>)", extra={"event.action": "set_password"})

    def check_password(self, value):
        logger.debug(">>> Entering check_password(value=<redacted>)", extra={"event.action": "check_password"})
        logger.debug("<<< Exiting check_password(value=<redacted>)", extra={"event.action": "check_password"})
        return self.password_hash == value + "-hashed"

    @property
    def bio(self):
        logger.debug(">>> Entering bio()", extra={"event.action": "bio"})
        logger.debug("<<< Exiting bio()", extra={"event.action": "bio"})
        return self._bio
