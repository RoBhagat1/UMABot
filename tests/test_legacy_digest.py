import sys
import types

import pytest


@pytest.fixture
def legacy(monkeypatch):
    """(jobs module, posted texts) for an unlaunched run against stubbed services."""
    posts = []

    class Client:
        def conversations_open(self, users):
            return {"channel": {"id": "D" + users}}

        def chat_postMessage(self, **k):
            posts.append(k["text"])

    class Cursor:
        def __init__(self):
            self.rows = []

        def execute(self, sql, args=None):
            self.rows = [("U1", "marketing_intern")] if "internship_subscriptions" in sql else []

        def __enter__(self): return self
        def __exit__(self, *a): return False

        def fetchall(self):
            return self.rows

        def fetchone(self):
            return None  # not launched, no moved notice

        def close(self):
            pass

    class Conn:
        def cursor(self): return Cursor()
        def commit(self): pass
        def close(self): pass

    def listing(i, title, url, categories):
        return {"id": i, "title": title, "company": "A&B\nCo", "location": "<x>",
                "redirect_url": url, "levels": ["intern"], "categories": categories}

    stubs = {
        "bot": {"app": None, "jobs_app": types.SimpleNamespace(client=Client()), "JOBS_SEPARATE": False},
        "config": {"daily_bonus_users": {}, "BIRTHDAY_CHANNEL_ID": "C"},
        "utils": {"get_user_name": lambda u: u},
        "psycopg2": {"connect": lambda url: Conn(), "DatabaseError": RuntimeError},
        "pytz": {},
        "job_boards": {"CATEGORIES": [], "fetch_new_internships": lambda: [
            listing("1", "<!channel> Marketing Intern", "https://x/1", ["marketing_intern"]),
            listing("2", "Brand Intern", "https://x/|y", ["marketing_intern"]),
            listing("3", "Legal Intern", "https://x/3", []),
        ]},
    }
    for name, attrs in stubs.items():
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules.pop("jobs", None)
    import jobs
    yield jobs, posts
    sys.modules.pop("jobs", None)


def test_legacy_digest_escapes_job_text_and_skips_uncategorized(legacy):
    jobs, posts = legacy
    jobs.internship_digest_job()

    [text] = posts
    assert "• *&lt;!channel&gt; Marketing Intern* at A&amp;B Co (&lt;x&gt;)\n  https://x/1\n\n" in text
    assert "• *Brand Intern* at A&amp;B Co (&lt;x&gt;)\n\n" in text
    assert "https://x/|y" not in text and "Legal" not in text
