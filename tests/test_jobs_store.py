import jobs_store as store
from tests.fakes import Conn

LISTING = {
    "id": "gh:acme:1", "title": "Marketing Intern", "company": "Acme",
    "location": "Remote, US", "redirect_url": "https://example.com/1",
    "levels": ["intern"], "categories": ["marketing_intern"],
    "created": "not stored",
}
PREFS = {"levels": ["intern"], "fields": ["marketing"], "keywords": ["legal"],
         "excludes": [], "active": True}
PREFS_ROW = (["intern"], ["marketing"], ["legal"], [], True)


def test_save_prefs_upserts_without_committing():
    conn = Conn()
    store.save_prefs(conn, "U1", ["intern"], ["marketing"], ["legal"], [], True)
    sql, params = conn.sql[0]
    assert sql.startswith("INSERT INTO job_prefs")
    assert "ON CONFLICT (user_id) DO UPDATE" in sql
    assert "updated_at = NOW()" in sql
    assert params == ("U1", ["intern"], ["marketing"], ["legal"], [], True)
    assert conn.commits == 0


def test_get_prefs():
    conn = Conn(results=[[PREFS_ROW]])
    assert store.get_prefs(conn, "U1") == PREFS
    assert conn.sql[0][1] == ("U1",)
    assert store.get_prefs(Conn(), "U1") is None


def test_set_active_reports_whether_prefs_exist():
    conn = Conn(rowcounts=[1])
    assert store.set_active(conn, "U1", False) is True
    assert conn.sql[0][0].startswith("UPDATE job_prefs SET active = %s")
    assert conn.sql[0][1] == (False, "U1")
    assert conn.commits == 0
    assert store.set_active(Conn(rowcounts=[0]), "U1", True) is False


def test_active_prefs_keyed_by_user():
    conn = Conn(results=[[("U1",) + PREFS_ROW]])
    assert store.active_prefs(conn) == {"U1": PREFS}
    assert "WHERE active = TRUE" in conn.sql[0][0]


def test_replace_listings_deletes_then_inserts_and_commits_once():
    conn = Conn()
    store.replace_listings(conn, [LISTING, dict(LISTING, id="gh:acme:2")])
    assert conn.sql[0] == ("DELETE FROM job_listings", None)
    inserts = conn.sql[1:]
    assert len(inserts) == 2
    assert all(s.startswith("INSERT INTO job_listings") for s, _ in inserts)
    assert "redirect_url" in inserts[0][0]
    # A repeated id from a board must not abort the whole replace.
    assert "ON CONFLICT (listing_id) DO NOTHING" in inserts[0][0]
    assert inserts[0][1] == (
        "gh:acme:1", "Marketing Intern", "Acme", "Remote, US",
        "https://example.com/1", ["intern"], ["marketing_intern"],
    )
    assert inserts[1][1][0] == "gh:acme:2"
    assert conn.commits == 1


def test_replace_listings_with_nothing_still_clears():
    conn = Conn()
    store.replace_listings(conn, [])
    assert [s for s, _ in conn.sql] == ["DELETE FROM job_listings"]
    assert conn.commits == 1


def test_latest_listings_has_fetcher_shape():
    row = ("gh:acme:1", "Marketing Intern", "Acme", "Remote, US",
           "https://example.com/1", ["intern"], ["marketing_intern"])
    expected = {k: v for k, v in LISTING.items() if k != "created"}
    assert store.latest_listings(Conn(results=[[row]])) == [expected]
    assert store.latest_listings(Conn()) == []


def test_is_launched():
    conn = Conn(results=[[(1,)]])
    assert store.is_launched(conn) is True
    assert conn.sql[0][1] == ("jobs_v2_launched",)
    assert store.is_launched(Conn()) is False


def test_mark_launched_only_first_time():
    conn = Conn(rowcounts=[1])
    assert store.mark_launched(conn) is True
    sql, params = conn.sql[0]
    assert sql.startswith("INSERT INTO umhey_settings")
    assert "ON CONFLICT (key) DO NOTHING" in sql
    assert params[0] == "jobs_v2_launched"
    assert conn.commits == 0
    assert store.mark_launched(Conn(rowcounts=[0])) is False


def test_legacy_subscriber_ids_only_reads_subscribed():
    conn = Conn(results=[[("U1",), ("U2",)]])
    assert store.legacy_subscriber_ids(conn) == ["U1", "U2"]
    sql = conn.sql[0][0]
    assert sql.startswith("SELECT DISTINCT user_id FROM internship_subscriptions")
    assert "status = 'subscribed'" in sql


def test_sent_listing_ids():
    conn = Conn(results=[[("a",), ("b",)]])
    assert store.sent_listing_ids(conn) == {"a", "b"}
    assert conn.sql[0][0] == "SELECT listing_id FROM sent_internship_listings"


def test_mark_sent_ignores_repeats_without_committing():
    conn = Conn()
    store.mark_sent(conn, ["a", "b"])
    assert conn.sql == [
        ("INSERT INTO sent_internship_listings (listing_id) VALUES (%s) ON CONFLICT DO NOTHING", ("a",)),
        ("INSERT INTO sent_internship_listings (listing_id) VALUES (%s) ON CONFLICT DO NOTHING", ("b",)),
    ]
    assert conn.commits == 0


def test_pref_user_ids_includes_paused():
    conn = Conn(results=[[("U1",), ("U2",)]])
    assert store.pref_user_ids(conn) == {"U1", "U2"}
    assert conn.sql[0][0] == "SELECT user_id FROM job_prefs"
