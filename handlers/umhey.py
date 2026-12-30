"""Umheys: weekly hangout pairings between new and returning UMA members.

All commands are DMs to UMABot that start with `umhey`. Rohan (ADMIN_USER_ID)
grants coordinator access; coordinators manage lists and post pairings.
"""
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone

import psycopg2

from bot import app, BOT_USER_ID
from config import ADMIN_USER_ID
import umhey_logic as logic
import umhey_store as store
from slack_users import all_workspace_user_ids

MAX_COUNT = 5
# Commands that change lists or preferences, which makes any preview stale.
MUTATING = {"new", "old", "remove", "count", "max", "meet", "avoid", "unavoid", "week"}
MEMBER_COMMANDS = {"join", "leave", "skip", "unskip"}
COMMANDS = MUTATING | MEMBER_COMMANDS | {"help", "admin", "admins", "channel", "status", "generate",
                                         "post", "progress", "remind", "done", "undone", "invite", "pool"}
INVITE_DELAY = 1.3  # seconds between invite DMs, to stay under Slack's rate limit

INVITE_TEXT = (":wave: UMA is starting returning member umheys: each week you'd get paired with one "
               "other member to hang out. Want in?")
JOINED_TEXT = ("You're in! You'll get your first partner when the next umheys go out. "
               "DM me `skip week` to sit out a week, or `umhey leave` to stop.")
DECLINED_TEXT = "No problem. If you change your mind, DM me `umhey join`."
LEFT_TEXT = ("You've left returning member umheys, starting with the next round. If you're paired this week, "
             "please still meet up or let your partner know. DM me `umhey join` any time to come back.")
SKIP_TEXT = "You're skipping next week's umheys. Changed your mind? DM me `unskip`."
ALREADY_SKIP_TEXT = "You're already skipping next week."
UNSKIP_TEXT = "You're back in for next week's umheys."
NOT_SKIPPING_TEXT = "You weren't skipping."
SKIP_PATTERN = re.compile(
    r"^\s*(un)?skip(\s*(this|next)?\s*w(ee)?k)?(\s+please|\s+pls)?\s*[.!]*\s*$", re.IGNORECASE)
REMIND_AFTER = timedelta(days=2)

# Last generated preview, waiting for `umhey post`. Lost on restart (the bot
# restarts every 4 hours), in which case the coordinator re-runs generate.
_preview = None

HELP_TEXT = """*Umhey commands* (DM these to me):
*Setup*
• `umhey new @a @b`: add new members
• `umhey old @c @d`: add returning members
• `umhey remove @a`: take someone off the lists
• `umhey count 2`: default umheys per new member per week (1-5)
• `umhey count @a 1`: set one new member's weekly number
• `umhey max 2`: most umheys a returning member gets per week (`umhey max off` for no limit)
• `umhey max @c 3`: set one returning member's limit
• `umhey meet @new @old`: make sure they're paired next round (one time)
• `umhey avoid @new @old` / `umhey unavoid @new @old`: never pair them
• `umhey channel #umhey`: where pairings get posted (invite me there first)
• `umhey week 1`: set the week number (it goes up by one each time you post; `umhey week` shows it)
• `umhey status`: see lists, counts, preferences, week and channel
*Each week*
• `umhey generate`: preview this week's pairings (run again to reshuffle)
• `umhey post`: post the preview to the umhey channel and DM everyone their pairings
• `umhey progress`: see which pairs have posted their hangout photo
• `umhey done @a @b`: mark a pair done yourself (`umhey done @a` marks all of their pairs; `umhey undone @a @b` undoes it)
• `umhey remind`: DM a reminder now to everyone who hasn't posted yet (Wednesday's still goes out)
_People check in by posting a photo in the umhey channel tagging their partner. Wednesdays at noon, I DM a reminder to anyone who hasn't._
*Returning member umheys* (anyone ↔ anyone, one partner a week)
• `umhey invite all`: DM everyone who hasn't answered yet a Join / No thanks invite
• `umhey invite @a @b`: send the invite to just those people (good for testing)
• `umhey pool`: see who joined; `umhey pool remove @a` takes someone out
_Returning member pairs go out with each `umhey generate` / `umhey post`. Anyone with a new-member umhey that week sits out the pool._
*Anyone*
• `umhey join` / `umhey leave`: join or leave returning member umheys
• `skip week` (or `skip`, `umhey skip`): sit out the next round; `unskip` undoes it
*Rohan only*
• `umhey admin add @person` / `umhey admin remove @person` / `umhey admins`"""


def _is_coordinator(conn, user_id):
    return user_id == ADMIN_USER_ID or user_id in store.list_admins(conn)


def _mentions(ids):
    return ", ".join(f"<@{u}>" for u in ids) if ids else "(none)"


def _connect():
    return psycopg2.connect(os.environ.get("DATABASE_URL"))


# --- Photo check-ins ---------------------------------------------------------
# Registered before the command listener so a caption like "umhey with @x!"
# counts as a check-in instead of being read as a command.

def is_umhey_photo(message):
    if (message.get("channel_type") == "im" or "bot_id" in message or "user" not in message
            or not message.get("files") or not logic.extract_user_ids(message.get("text", ""))):
        return False
    conn = None
    try:
        conn = _connect()
        return message.get("channel") == store.get_setting(conn, "channel_id")
    except Exception as e:
        print(f"🔴 umhey photo check failed: {e}")
        return False
    finally:
        if conn is not None:
            conn.close()


@app.message(matchers=[is_umhey_photo])
def handle_umhey_photo(message, client):
    conn = None
    try:
        conn = _connect()
        rnd = store.latest_round(conn)
        if not rnd:
            return
        completed = logic.pairs_completed_by(
            message["user"], logic.extract_user_ids(message.get("text", "")), rnd["pairs"])
        if not completed:
            return
        store.mark_done(conn, rnd["id"], completed)
        conn.commit()
        client.reactions_add(channel=message["channel"], timestamp=message["ts"],
                             name="white_check_mark")
    except Exception as e:
        print(f"🔴 Error handling umhey photo: {e}")
    finally:
        if conn is not None:
            conn.close()


# --- Open pool: member side ----------------------------------------------------

def _member_command(conn, user_id, sub):
    """join / leave / skip / unskip for anyone. Returns the reply text."""
    if sub == "join":
        store.set_pool_status(conn, user_id, "in")
        conn.commit()
        return JOINED_TEXT
    if sub == "leave":
        store.set_pool_status(conn, user_id, "out")
        conn.commit()
        return LEFT_TEXT
    if sub == "skip":
        ok = store.add_skip(conn, user_id)
        conn.commit()
        return SKIP_TEXT if ok else ALREADY_SKIP_TEXT
    ok = store.remove_skip(conn, user_id)
    conn.commit()
    return UNSKIP_TEXT if ok else NOT_SKIPPING_TEXT


@app.message(SKIP_PATTERN)
def handle_skip(message, say):
    if message.get("channel_type") != "im" or "bot_id" in message or "user" not in message:
        return
    m = SKIP_PATTERN.match(message.get("text", ""))
    conn = None
    try:
        conn = _connect()
        say(_member_command(conn, message["user"], "unskip" if m.group(1) else "skip"))
    except Exception as e:
        print(f"🔴 Error handling skip: {e}")
        say("Sorry, something went wrong. Try again in a minute.")
    finally:
        if conn is not None:
            conn.close()


def _pool_button(body, client, status, text, replace):
    conn = None
    try:
        conn = _connect()
        store.set_pool_status(conn, body["user"]["id"], status)
        conn.commit()
    except Exception as e:
        print(f"🔴 Error handling umhey button ({status}): {e}")
        text = "Sorry, something went wrong. DM me `umhey join` or `umhey leave` instead."
        replace = False
    finally:
        if conn is not None:
            conn.close()
    channel = body["channel"]["id"]
    if replace:
        client.chat_update(channel=channel, ts=body["message"]["ts"], text=text, blocks=[])
    else:
        client.chat_postMessage(channel=channel, text=text)


@app.action("umhey_join")
def handle_umhey_join(ack, body, client):
    ack()
    _pool_button(body, client, "in", JOINED_TEXT, replace=True)


@app.action("umhey_decline")
def handle_umhey_decline(ack, body, client):
    ack()
    _pool_button(body, client, "declined", DECLINED_TEXT, replace=True)


@app.action("umhey_leave")
def handle_umhey_leave(ack, body, client):
    ack()
    # Keep the pairing message; reply under it instead.
    _pool_button(body, client, "out", LEFT_TEXT, replace=False)


def _invite_blocks():
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": INVITE_TEXT}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "umhey_join", "style": "primary",
             "text": {"type": "plain_text", "text": "Join umheys"}},
            {"type": "button", "action_id": "umhey_decline",
             "text": {"type": "plain_text", "text": "No thanks"}},
        ]},
    ]


INVITE_USAGE = ("Use `umhey invite @person` (pick them from the @ list so it turns blue) to invite "
                "specific people, or `umhey invite all` to invite everyone who hasn't answered yet.")
_invite_running = False


def _handle_invite(conn, say, client, ids, words):
    global _invite_running
    if ids:
        # `umhey invite @a @b`: just these people, even if they already answered.
        targets = [u for u in dict.fromkeys(ids) if u != BOT_USER_ID]
        if not targets:
            say("No one to invite.")
            return
    elif len(words) == 3 and words[2].lower() == "all":
        if _invite_running:
            say("An invite is already going out. Wait for it to finish.")
            return
        answered = store.pool_answered(conn)
        targets = [u for u in all_workspace_user_ids(client)
                   if u not in answered and u != BOT_USER_ID]
        if not targets:
            say("Everyone has already answered the invite.")
            return
    else:
        # Never fall through to inviting everyone because a mention didn't resolve.
        say(INVITE_USAGE)
        return
    if len(targets) > 20:
        say(f"Sending the returning member umhey invite to {len(targets)} members... this takes about "
            f"{max(1, round(len(targets) * INVITE_DELAY / 60))} min.")
    _invite_running = True
    try:
        _send_invites(say, client, targets)
    finally:
        _invite_running = False


def _send_invites(say, client, targets):
    failed = []
    for i, uid in enumerate(targets):
        if i:
            time.sleep(INVITE_DELAY)
        try:
            channel = client.conversations_open(users=uid)["channel"]["id"]
            client.chat_postMessage(channel=channel, text=INVITE_TEXT, blocks=_invite_blocks())
        except Exception as e:
            print(f"🔴 Couldn't send umhey invite to {uid}: {e}")
            failed.append(uid)
    sent = len(targets) - len(failed)
    msg = f"Sent the invite to {sent} member{'s' if sent != 1 else ''}."
    if failed:
        msg += f" Couldn't DM: {_mentions(failed)}"
    say(msg)


# --- Wednesday reminders -----------------------------------------------------

def _dm(client, user_id, text):
    channel = client.conversations_open(users=user_id)["channel"]["id"]
    client.chat_postMessage(channel=channel, text=text)


def _send_reminders(conn, client, rnd):
    """DM everyone in an unfinished pair of rnd; returns a progress summary."""
    channel_id = store.get_setting(conn, "channel_id")
    owed = logic.reminders_for(rnd["pairs"], rnd["done"])
    failed = []
    for uid, partners in owed.items():
        try:
            _dm(client, uid, logic.format_reminder(partners, rnd["label"], channel_id))
        except Exception as e:
            print(f"🔴 Couldn't send umhey reminder to {uid}: {e}")
            failed.append(uid)
    summary = logic.format_progress(rnd["pairs"], rnd["done"], rnd["label"])
    if owed:
        summary += f"\nSent reminders to {len(owed) - len(failed)} people."
        if failed:
            summary += f" Couldn't DM: {_mentions(failed)}"
    else:
        summary += "\nEveryone's done, so no reminders needed. :tada:"
    return summary


def send_wednesday_reminders(client, now):
    conn = None
    try:
        conn = _connect()
        rnd = store.latest_round(conn)
        if not rnd or rnd["reminded_at"] is not None or now - rnd["posted_at"] < REMIND_AFTER:
            return
        summary = _send_reminders(conn, client, rnd)
        for admin in dict.fromkeys([ADMIN_USER_ID] + store.list_admins(conn)):
            try:
                _dm(client, admin, summary)
            except Exception as e:
                print(f"🔴 Couldn't send umhey summary to {admin}: {e}")
        store.mark_reminded(conn, rnd["id"])
        conn.commit()
    except Exception as e:
        print(f"🔴 Error in umhey Wednesday reminders: {e}")
    finally:
        if conn is not None:
            conn.close()


def umhey_reminder_job():
    send_wednesday_reminders(app.client, datetime.now(timezone.utc))


# --- Commands ----------------------------------------------------------------

COMMAND_LINE = re.compile(r"^\s*umhey\b", re.IGNORECASE)


def split_commands(text):
    """Split a message into umhey commands: each line starting with `umhey`
    begins a new command; other lines continue the previous one."""
    chunks = []
    for line in (text or "").splitlines():
        if COMMAND_LINE.match(line) or not chunks:
            chunks.append(line)
        else:
            chunks[-1] += " " + line
    return chunks or [""]


@app.message(re.compile(r"^\s*umhey\b", re.IGNORECASE))
def handle_umhey(message, say, client):
    for chunk in split_commands(message.get("text", "")):
        _handle_one({**message, "text": chunk}, say, client)


def _handle_one(message, say, client):
    global _preview
    if "bot_id" in message or "user" not in message:
        return
    user_id = message["user"]
    text = message.get("text", "")
    words = text.split()
    sub = words[1].lower() if len(words) > 1 else "help"
    if message.get("channel_type") != "im":
        # Keep member lists and preferences out of public channels, and stay
        # quiet on casual chatter like "umhey with sasha was fun!".
        if len(words) < 2 or sub not in COMMANDS:
            return
        if sub == "help":
            say(HELP_TEXT + "\n\n_Send these to me in a DM, not in a channel._")
        else:
            say("DM me umhey commands so the member lists stay private.")
        return
    arg = words[2].lower() if len(words) > 2 else ""
    ids = logic.extract_user_ids(text)

    if sub == "help":
        say(HELP_TEXT)
        return

    conn = None
    try:
        conn = _connect()

        if sub in MEMBER_COMMANDS:
            say(_member_command(conn, user_id, sub))
            return

        if sub in ("admin", "admins"):
            if user_id != ADMIN_USER_ID:
                say("Only Rohan can manage umhey coordinators.")
                return
            _handle_admin(conn, say, user_id, sub, arg, ids)
            return

        if not _is_coordinator(conn, user_id):
            say("Only umhey coordinators can do that.")
            return

        if sub in MUTATING and _preview is not None:
            _preview = None
            say("(The last preview was cleared because the lists changed. Run `umhey generate` again before posting.)")

        if sub in ("new", "old"):
            if not ids:
                say(f"Mention the people to add, e.g. `umhey {sub} @alice @bob`.")
                return
            store.set_members(conn, ids, sub)
            conn.commit()
            label = "new" if sub == "new" else "returning"
            say(f"Added {len(ids)} {label} member(s): {_mentions(ids)}")

        elif sub == "remove":
            if not ids:
                say("Mention who to remove, e.g. `umhey remove @alice`.")
                return
            removed = [u for u in ids if store.remove_member(conn, u)]
            conn.commit()
            say(f"Removed: {_mentions(removed)}")

        elif sub == "count":
            nums = [w for w in words[2:] if w.isdigit()]
            if len(nums) != 1 or not 1 <= int(nums[0]) <= MAX_COUNT or len(ids) > 1:
                say(f"Use `umhey count N` or `umhey count @person N`, with N from 1 to {MAX_COUNT}.")
                return
            n = int(nums[0])
            if ids:
                if store.get_role(conn, ids[0]) != "new":
                    say(f"<@{ids[0]}> isn't on the new member list.")
                    return
                store.set_count(conn, ids[0], n)
                conn.commit()
                say(f"<@{ids[0]}> will get {n} umhey(s) a week.")
            else:
                store.set_count(conn, None, n)
                conn.commit()
                say(f"New members will get {n} umhey(s) a week by default.")

        elif sub == "max":
            nums = [w for w in words[2:] if w.isdigit()]
            if arg == "off" and not ids:
                store.delete_setting(conn, "default_max")
                conn.commit()
                say("No default limit for returning members now.")
                return
            if len(nums) != 1 or not 1 <= int(nums[0]) <= MAX_COUNT or len(ids) > 1:
                say(f"Use `umhey max N`, `umhey max @person N` (N from 1 to {MAX_COUNT}), or `umhey max off`.")
                return
            n = int(nums[0])
            if ids:
                if store.get_role(conn, ids[0]) != "old":
                    say(f"<@{ids[0]}> isn't on the returning member list.")
                    return
                store.set_count(conn, ids[0], n)
                conn.commit()
                say(f"<@{ids[0]}> will get at most {n} umhey(s) a week.")
            else:
                store.set_setting(conn, "default_max", n)
                conn.commit()
                say(f"Returning members will get at most {n} umhey(s) a week by default.")

        elif sub in ("meet", "avoid", "unavoid"):
            if len(ids) != 2:
                say(f"Use `umhey {sub} @new_member @returning_member`.")
                return
            new_id, old_id = ids
            if store.get_role(conn, new_id) != "new" or store.get_role(conn, old_id) != "old":
                say("The first person must be on the new list and the second on the returning list.")
                return
            if sub == "unavoid":
                ok = store.remove_pref(conn, new_id, old_id, "avoid")
                conn.commit()
                say(f"<@{new_id}> and <@{old_id}> can be paired again." if ok
                    else "They weren't on the avoid list.")
            else:
                store.add_pref(conn, new_id, old_id, sub)
                conn.commit()
                if sub == "meet":
                    say(f"<@{new_id}> will be paired with <@{old_id}> in the next round.")
                else:
                    say(f"<@{new_id}> and <@{old_id}> won't be paired.")

        elif sub == "week":
            nums = [w for w in words[2:] if w.isdigit()]
            if not nums:
                say(f"Next post will be Week {_week_number(conn)}. Change it with `umhey week N`.")
                return
            n = int(nums[0])
            if not 1 <= n <= 52:
                say("Use `umhey week N`, with N from 1 to 52.")
                return
            store.set_setting(conn, "week_number", n)
            conn.commit()
            say(f"Next post will be Week {n}.")

        elif sub == "channel":
            channel_id = logic.extract_channel_id(text)
            if not channel_id:
                say("Use `umhey channel #channel-name`.")
                return
            store.set_setting(conn, "channel_id", channel_id)
            conn.commit()
            say(f"Pairings will be posted in <#{channel_id}>. Make sure I'm invited there.")

        elif sub == "status":
            say(_status_text(store.load_state(conn), _week_number(conn)))

        elif sub == "progress":
            rnd = store.latest_round(conn)
            say(logic.format_progress(rnd["pairs"], rnd["done"], rnd["label"]) if rnd
                else "No umheys posted yet.")

        elif sub in ("done", "undone"):
            rnd = store.latest_round(conn)
            if not rnd:
                say("No umheys posted yet.")
                return
            if len(ids) not in (1, 2):
                say(f"Use `umhey {sub} @person` or `umhey {sub} @person1 @person2`.")
                return
            if len(ids) == 1:
                pairs = [p for p in rnd["pairs"] if ids[0] in p]
            else:
                pairs = [p for p in rnd["pairs"] if set(p) == set(ids)]
            if not pairs:
                say(f"{_mentions(ids)} weren't paired in {rnd['label']}.")
                return
            if sub == "done":
                store.mark_done(conn, rnd["id"], pairs)
            else:
                store.mark_undone(conn, rnd["id"], pairs)
            conn.commit()
            listed = ", ".join(f"<@{n}> → <@{o}>" for n, o in pairs)
            say(f"Marked {'done' if sub == 'done' else 'not done'} for {rnd['label']}: {listed}")

        elif sub == "remind":
            rnd = store.latest_round(conn)
            say(_send_reminders(conn, client, rnd) if rnd else "No umheys posted yet.")

        elif sub == "invite":
            _handle_invite(conn, say, client, ids, words)

        elif sub == "pool":
            if arg == "remove":
                if not ids:
                    say("Use `umhey pool remove @person`.")
                    return
                for u in ids:
                    store.set_pool_status(conn, u, "out")
                conn.commit()
                say(f"Took {_mentions(ids)} out of returning member umheys.")
            else:
                pool = store.pool_members(conn)
                say(f"Returning member umheys ({len(pool)}): {_mentions(pool)}")

        elif sub == "generate":
            _handle_generate(conn, say)

        elif sub == "post":
            _handle_post(conn, say, client, user_id)

        else:
            say(HELP_TEXT)

    except Exception as e:
        print(f"🔴 Error in umhey command '{sub}': {e}")
        say("Sorry, something went wrong with that umhey command.")
    finally:
        if conn is not None:
            conn.close()


def _handle_admin(conn, say, user_id, sub, arg, ids):
    if sub == "admins" or arg == "list":
        say(f"Umhey coordinators: {_mentions(store.list_admins(conn))} (plus Rohan)")
    elif arg == "add" and ids:
        for u in ids:
            store.add_admin(conn, u, user_id)
        conn.commit()
        say(f"Umhey coordinator access given to {_mentions(ids)}.")
    elif arg == "remove" and ids:
        removed = [u for u in ids if store.remove_admin(conn, u)]
        conn.commit()
        say(f"Umhey coordinator access removed from {_mentions(removed)}.")
    else:
        say("Use `umhey admin add @person`, `umhey admin remove @person`, or `umhey admins`.")


def _week_number(conn):
    raw = store.get_setting(conn, "week_number")
    return int(raw) if raw else 1


def _status_text(state, week):
    overrides = state["count_overrides"]
    max_over = state["max_overrides"]
    old_lines = [f"<@{u}>" + (f" (max {max_over[u]})" if u in max_over else "")
                 for u in state["old_ids"]]
    default_max = state["default_max"]
    new_lines = [
        f"<@{u}>" + (f" ({overrides[u]}/wk)" if u in overrides else "")
        for u in state["new_counts"]
    ]
    channel = f"<#{state['channel_id']}>" if state["channel_id"] else "(not set)"
    return "\n".join([
        "*Umhey status*",
        f"Default per new member: {state['default_count']}/week",
        "Default max per returning member: " + (f"{default_max}/week" if default_max else "no limit"),
        f"Channel: {channel}",
        f"Next post: Week {week}",
        f"New ({len(new_lines)}): " + (", ".join(new_lines) or "(none)"),
        f"Returning ({len(old_lines)}): " + (", ".join(old_lines) or "(none)"),
        "Must-meet next round: " + (", ".join(f"<@{n}> → <@{o}>" for n, o in state["must_meet"]) or "(none)"),
        "Avoid: " + (", ".join(f"<@{n}> → <@{o}>" for n, o in sorted(state["avoid"])) or "(none)"),
        f"Returning member umheys ({len(state.get('pool', []))}): " + _mentions(state.get("pool", [])),
        "Skipping next round: " + _mentions(sorted(state.get("skips", set()))),
    ])


def _handle_generate(conn, say):
    global _preview
    _preview = None
    state = store.load_state(conn)
    skips = state.get("skips", set())
    pool = state.get("pool", [])
    new_counts = {u: c for u, c in state["new_counts"].items() if u not in skips}
    old_ids = [u for u in state["old_ids"] if u not in skips]
    rng = random.Random()
    if new_counts and old_ids:
        result = logic.make_pairings(
            new_counts, old_ids, state["history"], state["must_meet"], state["avoid"], rng,
            old_max=state["old_max"],
        )
    else:
        result = logic.PairingResult()
        if new_counts:
            # No returning members available (empty list or all skipping):
            # say so instead of silently giving new members nothing.
            result.shortfalls = dict(new_counts)
    # Keep umheys to a minimum: anyone with a new-member umhey this week sits out the pool.
    busy = {u for p in result.pairs for u in p} | set(skips)
    pool_pairs = logic.make_pool_pairings(pool, state["history"], state["avoid"], busy, rng)
    if not result.pairs and not pool_pairs and (result.shortfalls or result.skipped_meets):
        # Nothing can be posted, but show why (e.g. every returning member is skipping).
        say(logic.format_preview(result, f"Week {_week_number(conn)}", [] if pool else None,
                                 postable=False))
        return
    if not result.pairs and not pool_pairs:
        say("Nothing to pair yet. Add new and returning members (`umhey new ...`, `umhey old ...`) "
            "or invite people to returning member umheys (`umhey invite all`).")
        return
    label = f"Week {_week_number(conn)}"
    people = {u for p in result.pairs + pool_pairs for u in p}
    _preview = {"pairs": result.pairs, "pool_pairs": pool_pairs, "label": label, "people": people,
                "eligible": _eligible(state, result.pairs)}
    say(logic.format_preview(result, label, pool_pairs if pool else None))


def _eligible(state, new_pairs):
    """Who could be in this round: list members and pool members not skipping,
    minus pool members busy with a new-member umhey."""
    skips = set(state.get("skips", set()))
    on_lists = (set(state["new_counts"]) | set(state["old_ids"])) - skips
    busy = {u for p in new_pairs for u in p}
    pool = set(state.get("pool", [])) - skips - busy
    return (frozenset(on_lists), frozenset(pool))


def _changed_since_preview(state):
    """True if someone in the preview skipped or left, or someone newly
    became available (unskipped or joined). Lists and pool are compared
    separately, since a returning member can be on both. Changes that don't
    touch this round, like an unpaired returning member skipping, don't count."""
    before_lists, before_pool = _preview["eligible"]
    now_lists, now_pool = _eligible(state, _preview["pairs"])
    new_people = {u for p in _preview["pairs"] for u in p}
    pool_people = {u for p in _preview["pool_pairs"] for u in p}
    return bool((new_people - now_lists) or (pool_people - now_pool)
                or (now_lists - before_lists) or (now_pool - before_pool))


def _handle_post(conn, say, client, user_id):
    global _preview
    if not _preview or not (_preview["pairs"] or _preview["pool_pairs"]):
        say("Nothing to post. Run `umhey generate` first.")
        return
    channel_id = store.get_setting(conn, "channel_id")
    if not channel_id:
        say("Set the channel first with `umhey channel #channel-name`.")
        return
    current = store.load_state(conn)
    if _changed_since_preview(current):
        _preview = None
        say("Someone joined, skipped or left since you generated this preview. Run `umhey generate` again.")
        return
    pairs, pool_pairs, label = _preview["pairs"], _preview["pool_pairs"], _preview["label"]
    try:
        client.chat_postMessage(
            channel=channel_id,
            text=logic.format_post(pairs, label, pool_pairs),
        )
    except Exception as e:
        print(f"🔴 Error posting umheys: {e}")
        say(f"Couldn't post — is UMABot invited to <#{channel_id}>?")
        return
    _preview = None  # posted: never allow the same preview to post twice
    total = len(pairs) + len(logic.pool_groups(pool_pairs))
    try:
        # Advance the week counter in the same transaction save_round commits.
        store.set_setting(conn, "week_number", _week_number(conn) + 1)
        store.save_round(conn, user_id, pairs, label, pool_pairs,
                         sorted(current.get("skips", set())))
    except Exception as e:
        print(f"🔴 Umheys posted but not saved to history: {e}")
        say(f"Posted {total} umheys in <#{channel_id}>, but they were not saved to history, "
            "so next week's pairings may repeat some. Don't post again.")
    else:
        say(f"Posted {total} umheys in <#{channel_id}>. DMing everyone their pairings...")
    say(_send_pairing_dms(client, pairs, label, pool_pairs))


def _leave_blocks(text):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "umhey_leave",
             "text": {"type": "plain_text", "text": "Leave umheys"}},
        ]},
    ]


def _send_pairing_dms(client, pairs, label, pool_pairs=()):
    failed = []
    messages = [(uid, text, None) for uid, text in logic.format_dms(pairs, label).items()]
    messages += [(uid, text, _leave_blocks(text))
                 for uid, text in logic.format_pool_dms(pool_pairs, label).items()]
    for uid, text, blocks in messages:
        try:
            dm_channel = client.conversations_open(users=uid)["channel"]["id"]
            if blocks:
                client.chat_postMessage(channel=dm_channel, text=text, blocks=blocks)
            else:
                client.chat_postMessage(channel=dm_channel, text=text)
        except Exception as e:
            print(f"🔴 Couldn't DM umhey pairing to {uid}: {e}")
            failed.append(uid)
    sent = len(messages) - len(failed)
    if failed:
        return f"DMed {sent} of {len(messages)} people. Couldn't DM: {_mentions(failed)}"
    return f"DMed all {sent} people their pairings."
