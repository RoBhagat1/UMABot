import sys
import types

import pytest


def listing(i, title, categories=(), levels=("intern",)):
    return {"id": i, "title": title, "company": "Acme", "location": "SF",
            "redirect_url": f"https://x/{i}", "levels": list(levels),
            "categories": list(categories)}


def prefs(**over):
    return {"levels": ["intern"], "fields": [], "keywords": ["legal"], "excludes": [],
            "active": True, **over}


LEGAL = listing("1", "Legal Intern")
MARKETING = listing("2", "Marketing Intern", ["marketing_intern"])


@pytest.fixture
def d(monkeypatch):
    """The real jobs module with fetch, storage and Slack stubbed out."""
    env = types.SimpleNamespace(
        listings=[LEGAL, MARKETING], launched=True, prefs={"U1": prefs()},
        subscriptions=[("S1", "marketing_intern")], posts=[], replaced=[], sql=[],
        events=[], fail_dm=set(), replace_error=None, launched_error=None,
    )

    class Client:
        def conversations_open(self, users):
            if users in env.fail_dm:
                raise RuntimeError("slack down")
            return {"channel": {"id": "D" + users}}

        def chat_postMessage(self, channel, text):
            env.posts.append((channel, text))

    class Cursor:
        rows = []

        def __enter__(self): return self
        def __exit__(self, *a): return False

        def execute(self, sql, args=None):
            env.sql.append((sql, args))
            self.rows = env.subscriptions if "FROM internship_subscriptions" in sql else []

        def fetchall(self): return self.rows
        def fetchone(self): return self.rows[0] if self.rows else None
        def close(self): pass

    class Conn:
        def cursor(self): return Cursor()
        def commit(self): pass
        def rollback(self): env.events.append("rollback")
        def close(self): env.events.append("close")

    stubs = {
        "bot": {"app": None, "jobs_app": types.SimpleNamespace(client=Client()),
                "JOBS_SEPARATE": True},
        "config": {"daily_bonus_users": {}, "BIRTHDAY_CHANNEL_ID": "C"},
        "utils": {"get_user_name": lambda u: u},
        "psycopg2": {"connect": lambda url: Conn(), "DatabaseError": RuntimeError},
        "pytz": {},
        "job_boards": {"CATEGORIES": [], "fetch_new_internships": lambda: env.listings},
    }
    for name, attrs in stubs.items():
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules.pop("jobs", None)
    import jobs

    def replace_listings(conn, listings):
        env.events.append("replace")
        if env.replace_error:
            raise env.replace_error
        env.replaced.append(listings)

    def is_launched(conn):
        env.events.append("is_launched")
        if env.launched_error:
            raise env.launched_error
        return env.launched

    monkeypatch.setattr(jobs.store, "replace_listings", replace_listings)
    monkeypatch.setattr(jobs.store, "is_launched", is_launched)
    monkeypatch.setattr(jobs.store, "active_prefs", lambda conn: env.prefs)
    env.run = jobs.internship_digest_job
    env.moved_notice = jobs.MOVED_NOTICE
    yield env
    sys.modules.pop("jobs", None)


def test_launched_sends_only_matching_jobs(d):
    d.run()
    [(channel, text)] = d.posts
    assert channel == "DU1"
    assert "Legal Intern" in text and "Marketing Intern" not in text
    assert text.endswith("Change your alerts: DM me `jobs`.")
    assert d.replaced == [[LEGAL, MARKETING]]


def test_launched_ignores_old_subscriptions_and_sent_ids(d):
    d.run()
    assert [channel for channel, _ in d.posts] == ["DU1"]
    assert d.sql == []


def test_launched_without_matches_sends_nothing(d):
    d.prefs = {"U1": prefs(keywords=["finance"])}
    d.run()
    assert d.posts == []
    assert len(d.replaced) == 1


def test_paused_members_get_nothing(d):
    d.prefs = {}  # active_prefs leaves paused members out
    d.run()
    assert d.posts == []


def test_one_failed_dm_does_not_stop_the_others(d):
    d.prefs = {"U1": prefs(), "U2": prefs()}
    d.fail_dm = {"U1"}
    d.run()
    assert [channel for channel, _ in d.posts] == ["DU2"]


def test_one_bad_prefs_row_does_not_stop_the_others(d):
    d.prefs = {"U1": prefs(levels=None), "U2": prefs()}
    d.run()
    assert [channel for channel, _ in d.posts] == ["DU2"]


@pytest.mark.parametrize("launched", [True, False])
def test_failed_replace_rolls_back_and_still_sends(d, launched):
    d.launched = launched
    d.replace_error = RuntimeError("no table")
    d.run()
    assert d.events[:4] == ["replace", "rollback", "is_launched", "close"]
    assert len(d.posts) == 1


def test_unknown_launch_state_sends_nothing(d):
    d.launched_error = RuntimeError("db down")
    d.run()
    assert d.posts == []
    assert d.events[-1] == "close"


def test_not_launched_sends_legacy_digest_without_uncategorized_jobs(d):
    d.launched = False
    d.run()
    [(channel, text)] = d.posts
    assert channel == "DS1"  # U1 only has job_prefs, so gets nothing yet
    assert text.startswith(d.moved_notice + "📋 *New internships (posted in the last 24 hours):*")
    assert "Marketing Intern" in text and "Legal Intern" not in text
    assert "`internship unsubscribe`" in text
    sent_ids = [args for sql, args in d.sql if sql.startswith("INSERT INTO sent_internship")]
    assert sent_ids == [("2",)]
    assert d.replaced == [[LEGAL, MARKETING]]


def test_stores_listings_even_with_nobody_to_notify(d):
    d.launched, d.subscriptions = False, []
    d.run()
    assert d.replaced == [[LEGAL, MARKETING]] and d.posts == []


def test_moved_notice_is_marked_sent_only_after_a_dm_goes_out(d):
    d.launched = False
    d.fail_dm = {"S1"}
    d.run()
    assert not any("INSERT INTO umhey_settings" in sql for sql, _ in d.sql)
    d.fail_dm = set()
    d.run()
    assert any("INSERT INTO umhey_settings" in sql for sql, _ in d.sql)
