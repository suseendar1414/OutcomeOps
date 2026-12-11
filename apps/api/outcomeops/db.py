"""The graph lives in one Relate file (`GRAPH_PATH`), and Postgres holds the logs.

Relate is embedded: no server, the graph is a single .rl file. The rest of the API is
written against a small Neo4j-shaped interface (`graph.session()`, `session.run()`,
`session.begin_transaction()`, results with single/data/value/values/consume), so this
module provides that interface on top of Relate and nothing else needs to change.

Relate allows one writable connection per file, and a connection may only be used on
the thread that opened it. So each top-level session opens the file on the calling
thread, and a lock serializes sessions. A session nested on the same thread reuses the
open connection. The file is only open while a session is running.
"""

import os
import threading
from contextlib import contextmanager

import relate
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

GRAPH_PATH = os.environ.get("GRAPH_PATH", "outcomeops.rl")
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


class NodeView(dict):
    """A node as a dict of its properties, with `.labels`, as the Neo4j driver gives it."""

    def __init__(self, node):
        super().__init__(node.properties)
        self.labels = list(node.labels)


class Row(dict):
    """One result row. `.data()` matches the Neo4j driver's Record."""

    def data(self):
        return dict(self)


def _convert(value):
    if isinstance(value, dict):  # Relate rows and maps
        return {k: _convert(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_convert(v) for v in value]
    if type(value).__name__ == "Node":
        return NodeView(value)
    return value


class Result:
    """Rows are read when the statement runs, so the transaction can be closed after it."""

    def __init__(self, rows):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def single(self):
        """The one row, or None if there are none. More than one is an error, as in Neo4j."""
        if len(self._rows) > 1:
            raise RuntimeError(f"expected at most one row, got {len(self._rows)}")
        return self._rows[0] if self._rows else None

    def data(self):
        return [row.data() for row in self._rows]

    def values(self):
        return [list(row.values()) for row in self._rows]

    def value(self):
        return [next(iter(row.values())) for row in self._rows]

    def consume(self):
        return None


def _run(conn, query, params, kwargs):
    cursor = conn.execute(query, {**(params or {}), **kwargs})
    return Result([Row(_convert(dict(row))) for row in cursor.fetchall()])


class Transaction:
    def __init__(self, conn):
        self._conn = conn
        self._open = True
        conn.autocommit = False

    def run(self, query, params=None, **kwargs):
        return _run(self._conn, query, params, kwargs)

    def commit(self):
        self._conn.commit()
        self._finish()

    def rollback(self):
        self._conn.rollback()
        self._finish()

    def _finish(self):
        self._open = False
        self._conn.autocommit = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self._open:  # not committed: undo, as the Neo4j driver does
            self.rollback()


class GraphSession:
    def __init__(self, conn):
        self._conn = conn

    def run(self, query, params=None, **kwargs):
        return _run(self._conn, query, params, kwargs)

    def begin_transaction(self):
        return Transaction(self._conn)

    def execute_read(self, work, *args, **kwargs):
        return self._managed(work, args, kwargs)

    def execute_write(self, work, *args, **kwargs):
        return self._managed(work, args, kwargs)

    def _managed(self, work, args, kwargs):
        """Run work(tx, ...) in one transaction, committed when it returns, as the Neo4j driver does."""
        with self.begin_transaction() as tx:
            result = work(tx, *args, **kwargs)
            tx.commit()
        return result


class Graph:
    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._local = threading.local()

    @contextmanager
    def session(self):
        depth = getattr(self._local, "depth", 0)
        if depth:  # nested on this thread: the file is already open here
            self._local.depth += 1
            try:
                yield GraphSession(self._local.conn)
            finally:
                self._local.depth -= 1
            return
        with self._lock:
            conn = relate.connect(self.path)
            self._local.conn, self._local.depth = conn, 1
            try:
                yield GraphSession(conn)
            finally:
                self._local.depth = 0
                conn.close()  # a transaction still open is rolled back here

    def verify_connectivity(self):
        with self.session() as session:
            session.run("RETURN 1").consume()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


graph = Graph(GRAPH_PATH)


def write_both(change):
    """Run change(session, tx) and commit the graph, then Postgres. If either write fails, neither is kept.

    ponytail: losing Postgres between the two commits leaves a graph change without its log
    entry; use an outbox if that gap ever matters. The lock already serializes writers, so
    the retry on Neo4j deadlocks is gone.
    """
    with Session(engine) as session, session.begin():
        with graph.session() as graph_session, graph_session.begin_transaction() as tx:
            result = change(session, tx)
            session.flush()
            tx.commit()
    return result
