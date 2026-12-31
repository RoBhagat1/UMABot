"""After `jobs launch`, the old internship commands are retired."""
import sys
import types

import pytest

ADMIN = "U05STUG8CRL"


@pytest.fixture
def hi(monkeypatch):
    class App:
        def message(self, *a, **k):
            return lambda f: f
    bot = types.ModuleType("bot")
    bot.app = bot.jobs_app = App()
    bot.JOBS_BOT_USER_ID = "UJOBS"
    bot.JOBS_SEPARATE = False
    boards = types.ModuleType("job_boards")
    boards.CATEGORIES = [{"key": "marketing_intern", "label": "marketing", "ask_text": "Want marketing?"}]
    boards.CATEGORY_KEYS = ["marketing_intern"]
    pg = types.ModuleType("psycopg2")
    pg.DatabaseError = type("DatabaseError", (Exception,), {})
    db = {"launched": False, "sql": [], "conns": [], "active": []}

    class Cursor:
        def execute(self, sql, args=None):
            db["sql"].append(" ".join(sql.split()))

        def fetchone(self):
            return ("marketing_intern",) if "SELECT pending_category" in db["sql"][-1] else None

        def fetchall(self):
            return [("U2",)] if "SELECT DISTINCT user_id" in db["sql"][-1] else []

        def close(self): pass

    class Conn:
        def __init__(self):
            self.commits, self.closed = 0, False

        def cursor(self): return Cursor()
        def commit(self): self.commits += 1
        def close(self): self.closed = True

    def connect(url):
        db["conns"].append(Conn())
        return db["conns"][-1]
    pg.connect = connect
    for name, module in (("bot", bot), ("job_boards", boards), ("psycopg2", pg)):
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules.pop("handlers.internships", None)
    import handlers.internships as mod

    def set_active(conn, uid, active):
        db["active"].append((uid, active, conn.commits))
        return False
    monkeypatch.setattr(mod.store, "is_launched", lambda c: db["launched"])
    monkeypatch.setattr(mod.store, "set_active", set_active)
    mod.db = db
    yield mod
    sys.modules.pop("handlers.internships", None)


class Client:
    def __init__(self):
        self.posts, self.listed = [], 0

    def users_list(self, **k):
        self.listed += 1
        return {"members": [{"id": "U2"}]}

    def conversations_open(self, users):
        return {"channel": {"id": "D" + users}}

    def chat_postMessage(self, **k):
        self.posts.append(k)


def run(handler, text, user=ADMIN):
    said, client = [], Client()
    handler({"user": user, "text": text}, said.append, client)
    return said, client


@pytest.mark.parametrize("name, text", [("handle_internship_ask_message", "internship ask"),
                                        ("handle_internship_ask_message", "internship ask <@U2>"),
                                        ("handle_internship_announce_message",
                                         "internship announce hi")])
def test_retired_after_launch(hi, name, text):
    hi.db["launched"] = True
    said, client = run(getattr(hi, name), text)
    assert said == ["Use `jobs` now."]
    assert not client.posts and not client.listed and not hi.db["sql"]
    assert all(c.closed for c in hi.db["conns"])


@pytest.mark.parametrize("name", ["handle_internship_ask_message",
                                  "handle_internship_announce_message"])
def test_unchanged_before_launch(hi, name):
    said, client = run(getattr(hi, name), "internship announce hi")
    assert said != ["Use `jobs` now."]
    assert client.posts


def test_failed_launch_check_behaves_as_before(hi, monkeypatch):
    def boom(c):
        raise RuntimeError("db down")
    monkeypatch.setattr(hi.store, "is_launched", boom)
    _, client = run(hi.handle_internship_announce_message, "internship announce hi")
    assert client.posts
    assert all(c.closed for c in hi.db["conns"])


@pytest.mark.parametrize("launched", [False, True])
def test_unsubscribe_also_pauses_v2_alerts(hi, launched):
    hi.db["launched"] = launched
    said = []
    hi.handle_internship_unsubscribe({"user": "U2"}, said.append)
    assert said == ["You've been unsubscribed from all internship alerts."]
    assert [a[:2] for a in hi.db["active"]] == [("U2", False)]
    assert any("'declined'" in sql for sql in hi.db["sql"])
    assert hi.db["conns"][-1].commits == 1 and hi.db["active"][0][2] == 0


SETUP_TEXT = "UMA Jobs changed: DM me `jobs` to set up your alerts."


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_old_prompt_after_launch_is_dropped(hi, answer):
    hi.db["launched"] = True
    said = []
    hi.handle_internship_reply({"user": "U2", "text": answer}, said.append)
    assert said == [SETUP_TEXT]
    assert any(sql.startswith("DELETE FROM internship_ask_pending") for sql in hi.db["sql"])
    assert not any("internship_subscriptions" in sql for sql in hi.db["sql"])
    assert sum(c.commits for c in hi.db["conns"]) == 1
    assert all(c.closed for c in hi.db["conns"])


def test_old_prompt_after_launch_on_umabot_points_to_uma_jobs(hi, monkeypatch):
    hi.db["launched"] = True
    monkeypatch.setattr(hi, "JOBS_SEPARATE", True)
    monkeypatch.setattr(hi, "JOBS_BOT_USER_ID", "UJOBS")
    for bot_user, expected in (("UMAIN", "UMA Jobs changed: DM UMA Jobs `jobs` to set up your alerts."),
                               ("UJOBS", SETUP_TEXT)):
        said = []
        hi.handle_internship_reply({"user": "U2", "text": "yes"}, said.append,
                                   {"bot_user_id": bot_user})
        assert said == [expected]


def test_reply_before_launch_still_subscribes(hi):
    said = []
    hi.handle_internship_reply({"user": "U2", "text": "yes"}, said.append)
    assert said == ["You're subscribed to marketing alerts! 🎉"]
