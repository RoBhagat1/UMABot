import sys
import types

import pytest


class FakeApp:
    def __init__(self, token=None):
        self.token = token
        self.registered = []
        outer = self

        class Client:
            def auth_test(self):
                return {"user_id": "BOT_" + (token or "none")}
        self.client = Client()

    def message(self, *a, **k):
        def deco(f):
            self.registered.append(f.__name__)
            return f
        return deco


def load_bot(monkeypatch, env):
    for k in ("SLACK_BOT_TOKEN", "JOBS_SLACK_BOT_TOKEN", "JOBS_SLACK_APP_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    bolt = types.ModuleType("slack_bolt"); bolt.App = FakeApp
    dotenv = types.ModuleType("dotenv"); dotenv.load_dotenv = lambda: None
    monkeypatch.setitem(sys.modules, "slack_bolt", bolt)
    monkeypatch.setitem(sys.modules, "dotenv", dotenv)
    monkeypatch.setitem(sys.modules, "psycopg2", types.ModuleType("psycopg2"))
    jb = types.ModuleType("job_boards"); jb.CATEGORIES = []; jb.CATEGORY_KEYS = []
    monkeypatch.setitem(sys.modules, "job_boards", jb)
    for m in ("bot", "handlers.internships"):
        sys.modules.pop(m, None)
    import bot
    return bot


@pytest.fixture(autouse=True)
def cleanup():
    yield
    for m in ("bot", "handlers.internships"):
        sys.modules.pop(m, None)


def test_no_jobs_tokens_means_one_app(monkeypatch):
    bot = load_bot(monkeypatch, {"SLACK_BOT_TOKEN": "main"})
    assert bot.jobs_app is bot.app and not bot.JOBS_SEPARATE
    assert bot.JOBS_BOT_USER_ID == bot.BOT_USER_ID


def test_jobs_tokens_make_second_app(monkeypatch):
    bot = load_bot(monkeypatch, {"SLACK_BOT_TOKEN": "main", "JOBS_SLACK_BOT_TOKEN": "jobs",
                                 "JOBS_SLACK_APP_TOKEN": "xapp"})
    assert bot.jobs_app is not bot.app and bot.JOBS_SEPARATE
    assert bot.JOBS_BOT_USER_ID == "BOT_jobs"


def test_only_one_jobs_token_falls_back(monkeypatch):
    bot = load_bot(monkeypatch, {"SLACK_BOT_TOKEN": "main", "JOBS_SLACK_BOT_TOKEN": "jobs"})
    assert bot.jobs_app is bot.app


def test_internship_listeners_move_to_jobs_app_with_transition(monkeypatch):
    bot = load_bot(monkeypatch, {"SLACK_BOT_TOKEN": "main", "JOBS_SLACK_BOT_TOKEN": "jobs",
                                 "JOBS_SLACK_APP_TOKEN": "xapp"})
    import handlers.internships as hi
    assert set(bot.jobs_app.registered) == {
        "handle_internship_ask_message", "handle_internship_reply",
        "handle_internship_announce_message", "handle_internship_unsubscribe"}
    if hi.transition_active():
        assert set(bot.app.registered) == {"handle_internship_reply", "handle_internship_unsubscribe",
                                           "handle_moved_to_jobs"}


def test_moved_reply_only_in_dms(monkeypatch):
    bot = load_bot(monkeypatch, {"SLACK_BOT_TOKEN": "main", "JOBS_SLACK_BOT_TOKEN": "jobs",
                                 "JOBS_SLACK_APP_TOKEN": "xapp"})
    import handlers.internships as hi
    said = []
    hi.handle_moved_to_jobs({"channel_type": "channel", "text": "internship announcement: apply!"}, said.append)
    assert said == []
    hi.handle_moved_to_jobs({"channel_type": "im", "text": "internship ask"}, said.append)
    assert "UMA Jobs" in said[0]
    assert not hi.MOVED_PATTERN.match("internships are cool")


def test_internship_listeners_stay_on_umabot_without_tokens(monkeypatch):
    bot = load_bot(monkeypatch, {"SLACK_BOT_TOKEN": "main"})
    import handlers.internships  # noqa: F401
    assert len(bot.app.registered) == 4


def test_bad_jobs_token_falls_back_to_umabot(monkeypatch):
    class Picky(FakeApp):
        def __init__(self, token=None):
            if token == "bad":
                raise RuntimeError("invalid_auth")
            super().__init__(token)
    bolt = types.ModuleType("slack_bolt"); bolt.App = Picky
    for k in ("SLACK_BOT_TOKEN", "JOBS_SLACK_BOT_TOKEN", "JOBS_SLACK_APP_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SLACK_BOT_TOKEN", "main")
    monkeypatch.setenv("JOBS_SLACK_BOT_TOKEN", "bad")
    monkeypatch.setenv("JOBS_SLACK_APP_TOKEN", "xapp")
    dotenv = types.ModuleType("dotenv"); dotenv.load_dotenv = lambda: None
    monkeypatch.setitem(sys.modules, "slack_bolt", bolt)
    monkeypatch.setitem(sys.modules, "dotenv", dotenv)
    sys.modules.pop("bot", None)
    import bot
    assert bot.jobs_app is bot.app and not bot.JOBS_SEPARATE
