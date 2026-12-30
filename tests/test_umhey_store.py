import umhey_store as store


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


def test_save_round_saves_pool_pairs_and_clears_skips():
    conn = Conn(results=[[(7,)]])
    store.save_round(conn, "U9", [("A", "X")], "Week 1", pool_pairs=[("B", "C")], clear_skips=["Q"])
    joined = [s for s, _ in conn.sql]
    pool_inserts = [p for s, p in conn.sql if "INSERT INTO umhey_pairings" in s and "'pool'" in s]
    assert pool_inserts == [(7, "B", "C")]
    assert any(s.startswith("DELETE FROM umhey_skips") for s in joined)
    assert conn.commits == 1


def test_add_skip_reports_already_skipping():
    assert store.add_skip(Conn(rowcounts=[1]), "A") is True
    assert store.add_skip(Conn(rowcounts=[0]), "A") is False
    assert store.remove_skip(Conn(rowcounts=[0]), "A") is False


def test_pool_status_and_lists():
    conn = Conn()
    store.set_pool_status(conn, "A", "in")
    assert "ON CONFLICT (user_id) DO UPDATE" in conn.sql[0][0]
    assert store.pool_members(Conn(results=[[("A",), ("B",)]])) == ["A", "B"]
    assert store.pool_answered(Conn(results=[[("A",), ("C",)]])) == {"A", "C"}
    assert store.skips(Conn(results=[[("Q",)]])) == {"Q"}


def test_load_state_has_pool_and_skips_and_symmetric_pool_history():
    conn = Conn(results=[
        [],                          # default_count setting
        [],                          # default_max setting
        [("A", "new", None)],        # members
        [],                          # prefs
        [("A", "X", "new", 1), ("B", "C", "pool", 1)],  # history
        [],                          # channel setting
        [("P",)],                    # pool
        [("Q",)],                    # skips
    ])
    state = store.load_state(conn)
    assert state["pool"] == ["P"] and state["skips"] == {"Q"}
    assert state["history"][("A", "X")] == 1
    assert state["history"][("B", "C")] == 1 and state["history"][("C", "B")] == 1


def test_save_round_deletes_only_given_skips():
    conn = Conn(results=[[(7,)]])
    store.save_round(conn, "U9", [], "Week 1", [], ["S1", "S2"])
    deletes = [(s, p) for s, p in conn.sql if s.startswith("DELETE FROM umhey_skips")]
    assert deletes and deletes[0][1] == (["S1", "S2"],)
