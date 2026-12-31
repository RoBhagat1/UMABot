import os
import random
import psycopg2
from datetime import datetime
import pytz

from bot import app, jobs_app, JOBS_SEPARATE
from config import daily_bonus_users, BIRTHDAY_CHANNEL_ID
from utils import get_user_name
from job_boards import fetch_new_internships, CATEGORIES
import jobs_store as store
from jobs_v2 import format_digest, format_listing, matching_listings


def daily_bonus_job():
    print("--- Running Daily Bonus Job ---")
    daily_bonus_users.clear()

    conn = None
    cur = None
    try:
        db_url = os.environ.get("DATABASE_URL")
        conn = psycopg2.connect(db_url)
        cur = conn.cursor()

        cur.execute("SELECT DISTINCT channel_id FROM spots")
        active_channels = [row[0] for row in cur.fetchall()]
        print(f"--- Found active channels for bonus job: {active_channels} ---")

        new_bonus_assignments = {}

        for channel_id in active_channels:
            cur.execute("""
                SELECT DISTINCT user_id FROM (
                    SELECT spotter_id as user_id FROM spots WHERE channel_id = %s
                    UNION
                    SELECT spotted_id as user_id FROM spots WHERE channel_id = %s
                ) as participants
            """, (channel_id, channel_id))

            participants = [row[0] for row in cur.fetchall()]
            print(f"--- Found participants for channel {channel_id}: {participants} ---")

            if len(participants) >= 2:
                bonus_targets = random.sample(participants, 2)
                new_bonus_assignments[channel_id] = set(bonus_targets)

                user1_name = get_user_name(bonus_targets[0])
                user2_name = get_user_name(bonus_targets[1])
                announcement = f"🎉 *Daily Bonus!* 🎉\nToday's bonus targets are *{user1_name}* and *{user2_name}*! Spots of them are worth 2 points!"
                try:
                    app.client.chat_postMessage(channel=channel_id, text=announcement)
                    print(f"--- Bonus users announced for channel {channel_id}: {bonus_targets} ---")
                except Exception as api_error:
                    print(f"🔴 Error posting bonus announcement to {channel_id}: {api_error}")
            else:
                print(f"--- Not enough participants in channel {channel_id} to assign bonus targets. ---")

        daily_bonus_users.update(new_bonus_assignments)
        print("--- Daily Bonus Job Finished ---")

    except (Exception, psycopg2.DatabaseError) as error:
        print(f"🔴 Error in daily_bonus_job: {error}")
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()


def birthday_job():
    print("--- Running Birthday Job ---")
    today = datetime.now(pytz.timezone('America/Los_Angeles'))

    conn = None
    cur = None
    try:
        db_url = os.environ.get("DATABASE_URL")
        conn = psycopg2.connect(db_url)
        cur = conn.cursor()

        cur.execute(
            "SELECT user_id FROM birthdays WHERE birth_month = %s AND birth_day = %s",
            (today.month, today.day)
        )
        birthday_users = [row[0] for row in cur.fetchall()]

        for user_id in birthday_users:
            lst_messages = ["You da goat", "Unc Now", "Black out tonight!", "You're the best!"]
            rand_val = random.choice(lst_messages)
            announcement = f"🎂 *Happy Birthday, <@{user_id}>!* 🎉🎈 " + rand_val
            try:
                app.client.chat_postMessage(channel=BIRTHDAY_CHANNEL_ID, text=announcement)
                print(f"--- Birthday announced for {user_id} ---")
            except Exception as api_error:
                print(f"🔴 Error posting birthday announcement for {user_id}: {api_error}")

        print("--- Birthday Job Finished ---")

    except (Exception, psycopg2.DatabaseError) as error:
        print(f"🔴 Error in birthday_job: {error}")
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()


INTERNSHIP_CTA = "Check out other resources (jobright.ai) to find out more!"
MOVED_NOTICE = "_Internship digests now come from UMA Jobs instead of UMABot._\n\n"
UNSUBSCRIBE_FOOTER = "\n\n_Type `internship unsubscribe` to stop receiving internship alerts._"
CATEGORY_LABELS = {c["key"]: c["label"] for c in CATEGORIES}


def _join_labels(labels):
    labels = sorted(labels)
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + f", and {labels[-1]}"


def _send_job_dm(user_id, text):
    dm = jobs_app.client.conversations_open(users=user_id)
    jobs_app.client.chat_postMessage(channel=dm['channel']['id'], text=text)


def internship_digest_job():
    print("--- Running Internship Digest Job ---")
    try:
        listings = fetch_new_internships()
    except Exception as error:
        print(f"🔴 Error fetching internship listings from job boards: {error}")
        return

    conn = None
    try:
        conn = psycopg2.connect(os.environ.get("DATABASE_URL"))
        try:
            store.replace_listings(conn, listings)
        except Exception as error:
            # Only the "last 24 hours" count and preview need these; still send.
            print(f"🔴 Error saving the latest job listings: {error}")
            conn.rollback()

        launched = store.is_launched(conn)
        if launched:
            prefs_by_user = store.active_prefs(conn)
            # Recorded before sending: if this fails we send nothing, never twice.
            sent_ids = store.sent_listing_ids(conn)
            unsent = [listing for listing in listings if listing["id"] not in sent_ids]
            store.mark_sent(conn, [listing["id"] for listing in unsent])
            conn.commit()
        else:
            new_listings, subscriptions_by_user, moved_notice = _load_legacy_digest(conn, listings)
    except Exception as error:
        print(f"🔴 Error in internship_digest_job (database phase): {error}")
        return
    finally:
        if conn is not None:
            conn.close()

    if launched:
        _send_v2_digests(unsent, prefs_by_user)
    else:
        _send_legacy_digests(new_listings, subscriptions_by_user, moved_notice)
    print("--- Internship Digest Job Finished ---")


def _send_v2_digests(listings, prefs_by_user):
    """DMs each member their own matches. Nothing on days without any."""
    for user_id, prefs in prefs_by_user.items():
        try:
            matches = matching_listings(listings, prefs)
            if matches:
                _send_job_dm(user_id, format_digest(matches))
                print(f"--- Job alerts sent to {user_id} ---")
        except Exception as error:
            print(f"🔴 Error sending job alerts to {user_id}: {error}")


def _load_legacy_digest(conn, listings):
    """Records this run's category jobs as sent; returns what the old digest needs."""
    subscriptions_by_user = {}
    moved_notice = ""
    cur = conn.cursor()
    try:
        cur.execute("SELECT listing_id FROM sent_internship_listings")
        already_sent = {row[0] for row in cur.fetchall()}
        new_listings = [listing for listing in listings
                        if listing["categories"] and listing["id"] not in already_sent]

        for listing in new_listings:
            cur.execute(
                "INSERT INTO sent_internship_listings (listing_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (listing["id"],)
            )
        if new_listings:
            conn.commit()

        cur.execute("SELECT user_id, category FROM internship_subscriptions WHERE status = 'subscribed'")
        for user_id, category in cur.fetchall():
            subscriptions_by_user.setdefault(user_id, set()).add(category)

        if JOBS_SEPARATE and subscriptions_by_user:
            # First digest from UMA Jobs: tell people why a new bot is DMing them.
            cur.execute("SELECT 1 FROM umhey_settings WHERE key = 'jobs_moved_notice_sent'")
            if cur.fetchone() is None:
                moved_notice = MOVED_NOTICE
    finally:
        cur.close()
    return new_listings, subscriptions_by_user, moved_notice


def _send_legacy_digests(new_listings, subscriptions_by_user, moved_notice):
    if not subscriptions_by_user:
        print("--- No subscribers to notify. ---")
        return

    sent_any = False
    for user_id, subscribed_categories in subscriptions_by_user.items():
        matches = [
            listing for listing in new_listings
            if subscribed_categories & set(listing["categories"])
        ]

        if matches:
            digest_lines = [format_listing(listing) for listing in matches]
            digest_text = (
                "📋 *New internships (posted in the last 24 hours):*\n\n"
                + "\n\n".join(digest_lines)
                + f"\n\nThese aren't all of the jobs opened today! {INTERNSHIP_CTA}"
            )
        else:
            category_names = _join_labels([CATEGORY_LABELS.get(c, c) for c in subscribed_categories])
            digest_text = (
                f"There weren't any new {category_names} roles in the list I checked today! "
                + INTERNSHIP_CTA
            )

        digest_text = moved_notice + digest_text + UNSUBSCRIBE_FOOTER

        try:
            _send_job_dm(user_id, digest_text)
            print(f"--- Internship digest sent to {user_id} ---")
            sent_any = True
        except Exception as api_error:
            print(f"🔴 Error sending internship digest to {user_id}: {api_error}")

    if moved_notice and sent_any:
        # Mark the one-time "moved to UMA Jobs" line as sent only once a digest
        # actually went out, so a failed first run shows it next time.
        conn = None
        try:
            conn = psycopg2.connect(os.environ.get("DATABASE_URL"))
            with conn.cursor() as cur:
                cur.execute("INSERT INTO umhey_settings (key, value) VALUES ('jobs_moved_notice_sent', '1') "
                            "ON CONFLICT (key) DO NOTHING")
            conn.commit()
        except Exception as error:
            print(f"🔴 Couldn't save jobs_moved_notice_sent: {error}")
        finally:
            if conn is not None:
                conn.close()
