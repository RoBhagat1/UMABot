"""Postgres access for UMA Jobs v2. Every function takes an open psycopg2 connection.

Only replace_listings commits; callers commit after save_prefs, set_active,
mark_sent and mark_launched.
"""
from typing import Dict, List, Optional

LAUNCHED_KEY = "jobs_v2_launched"
PREF_COLUMNS = ("levels", "fields", "keywords", "excludes", "active")
# listing_id comes first; the rest share their names with the listing dict keys.
LISTING_KEYS = ("id", "title", "company", "location", "redirect_url", "levels", "categories")


def get_prefs(conn, uid) -> Optional[dict]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT levels, fields, keywords, excludes, active FROM job_prefs "
            "WHERE user_id = %s",
            (uid,),
        )
        row = cur.fetchone()
        return dict(zip(PREF_COLUMNS, row)) if row else None


def save_prefs(conn, uid, levels, fields, keywords, excludes, active):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_prefs (user_id, levels, fields, keywords, excludes, active) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (user_id) DO UPDATE SET levels = EXCLUDED.levels, "
            "fields = EXCLUDED.fields, keywords = EXCLUDED.keywords, "
            "excludes = EXCLUDED.excludes, active = EXCLUDED.active, updated_at = NOW()",
            (uid, list(levels), list(fields), list(keywords), list(excludes), active),
        )


def set_active(conn, uid, active) -> bool:
    """Returns False if the user has no saved prefs."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE job_prefs SET active = %s, updated_at = NOW() WHERE user_id = %s",
            (active, uid),
        )
        return cur.rowcount > 0


def active_prefs(conn) -> Dict[str, dict]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT user_id, levels, fields, keywords, excludes, active FROM job_prefs "
            "WHERE active = TRUE"
        )
        return {row[0]: dict(zip(PREF_COLUMNS, row[1:])) for row in cur.fetchall()}


def pref_user_ids(conn) -> set:
    """Everyone who has filled out the form, paused or not."""
    with conn.cursor() as cur:
        cur.execute("SELECT user_id FROM job_prefs")
        return {row[0] for row in cur.fetchall()}


def replace_listings(conn, listings):
    """Swaps job_listings for this run's listings in one transaction."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM job_listings")
        for listing in listings:
            cur.execute(
                "INSERT INTO job_listings "
                "(listing_id, title, company, location, redirect_url, levels, categories) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (listing_id) DO NOTHING",
                tuple(listing[key] for key in LISTING_KEYS),
            )
    conn.commit()


def latest_listings(conn) -> List[dict]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT listing_id, title, company, location, redirect_url, levels, categories "
            "FROM job_listings"
        )
        return [dict(zip(LISTING_KEYS, row)) for row in cur.fetchall()]


def sent_listing_ids(conn) -> set:
    """Ids already covered by an earlier digest, old or new."""
    with conn.cursor() as cur:
        cur.execute("SELECT listing_id FROM sent_internship_listings")
        return {row[0] for row in cur.fetchall()}


def mark_sent(conn, ids):
    with conn.cursor() as cur:
        for listing_id in ids:
            cur.execute(
                "INSERT INTO sent_internship_listings (listing_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (listing_id,),
            )


def is_launched(conn) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM umhey_settings WHERE key = %s", (LAUNCHED_KEY,))
        return cur.fetchone() is not None


def mark_launched(conn) -> bool:
    """Returns False if it was already launched."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO umhey_settings (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO NOTHING",
            (LAUNCHED_KEY, "true"),
        )
        return cur.rowcount > 0


def legacy_subscriber_ids(conn) -> List[str]:
    """Members subscribed under the old category system. Read-only."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT user_id FROM internship_subscriptions "
            "WHERE status = 'subscribed'"
        )
        return [row[0] for row in cur.fetchall()]
