"""Fake psycopg2 connection that records SQL and replays canned results."""


class Cur:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = 1

    def __enter__(self): return self
    def __exit__(self, *a): return False

    def execute(self, sql, params=None):
        self.conn.sql.append((" ".join(sql.split()), params))
        self.rowcount = self.conn.rowcounts.pop(0) if self.conn.rowcounts else 1
        self._rows = self.conn.results.pop(0) if self.conn.results else []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class Conn:
    def __init__(self, results=None, rowcounts=None):
        self.sql = []
        self.results = list(results or [])
        self.rowcounts = list(rowcounts or [])
        self.commits = 0

    def cursor(self): return Cur(self)
    def commit(self): self.commits += 1
