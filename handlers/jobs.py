"""UMA Jobs v2, member side: the alerts form, the Home tab and the `jobs` DM commands."""
import os
import re

import psycopg2

from bot import jobs_app
import jobs_store as store
from jobs_v2 import format_prefs, matching_listings, parse_terms, slack_escape, validate_prefs

COMMAND_PATTERN = re.compile(r"^\s*jobs\b", re.IGNORECASE)

LEVEL_OPTIONS = {"intern": "Internships", "newgrad": "New grad roles"}
FIELD_OPTIONS = {"marketing": "Marketing", "pm": "Product management", "design": "Design"}
ALERT_OPTIONS = {"on": "On", "paused": "Paused"}

NOT_SET_UP_TEXT = "You haven't set up job alerts yet."
PAUSED_TEXT = "Alerts paused. DM me `jobs` to turn them back on."
SCHEDULE_TEXT = "Daily at noon, only on days with matches."
ERROR_TEXT = "Sorry, something went wrong. Please try again."
SAVE_FAILED_TEXT = "Sorry, your job alerts didn't save. DM me `jobs` to try again."
HELP_TEXT = """*UMA Jobs* (DM these to me):
• `jobs`: see your alerts and edit them
• `jobs stop`: pause your alerts
• `jobs help`: this message"""


def _connect():
    return psycopg2.connect(os.environ.get("DATABASE_URL"))


def _load_prefs(uid):
    conn = _connect()
    try:
        return store.get_prefs(conn, uid)
    finally:
        conn.close()


def _send_dm(client, uid, text):
    dm = client.conversations_open(users=uid)
    client.chat_postMessage(channel=dm["channel"]["id"], text=text)


# --- Form and Home tab -------------------------------------------------------

def _plain(text):
    return {"type": "plain_text", "text": text}


def _option(value, label):
    return {"text": _plain(label), "value": value}


def _input(block_id, label, element, optional=False, hint=None):
    block = {"type": "input", "block_id": block_id, "label": _plain(label),
             "element": {**element, "action_id": block_id}, "optional": optional}
    if hint:
        block["hint"] = _plain(hint)
    return block


def _checkboxes(labels, selected):
    element = {"type": "checkboxes", "options": [_option(v, t) for v, t in labels.items()]}
    initial = [_option(v, t) for v, t in labels.items() if v in selected]
    if initial:  # Slack rejects an empty initial_options
        element["initial_options"] = initial
    return element


def _text_input(terms):
    element = {"type": "plain_text_input", "multiline": True}
    if terms:
        element["initial_value"] = ", ".join(terms)
    return element


def build_form(prefs):
    """The "UMA Jobs alerts" modal, pre-filled from prefs (None for a new member)."""
    prefs = prefs or {"levels": list(LEVEL_OPTIONS), "fields": [], "keywords": [],
                      "excludes": [], "active": True}
    alerts = "on" if prefs["active"] else "paused"
    return {
        "type": "modal",
        "callback_id": "jobs_prefs_form",
        "title": _plain("UMA Jobs alerts"),
        "submit": _plain("Save"),
        "close": _plain("Cancel"),
        "blocks": [
            _input("level", "Level", _checkboxes(LEVEL_OPTIONS, prefs["levels"])),
            _input("fields", "Fields", _checkboxes(FIELD_OPTIONS, prefs["fields"]), optional=True),
            _input("keywords", "Your own keywords", _text_input(prefs["keywords"]), optional=True,
                   hint="Comma-separated, e.g. legal, brand, social media"),
            _input("excludes", "Exclude", _text_input(prefs["excludes"]), optional=True,
                   hint="Comma-separated, e.g. sales"),
            _input("alerts", "Alerts", {
                "type": "radio_buttons",
                "options": [_option(v, t) for v, t in ALERT_OPTIONS.items()],
                "initial_option": _option(alerts, ALERT_OPTIONS[alerts]),
            }),
        ],
    }


def parse_form(view_state):
    """Turns the submitted view["state"]["values"] into prefs."""
    def element(block_id):
        return view_state[block_id][block_id]

    def checked(block_id):
        return [o["value"] for o in element(block_id).get("selected_options") or []]

    return {
        "levels": checked("level"),
        "fields": checked("fields"),
        "keywords": parse_terms(element("keywords").get("value")),
        "excludes": parse_terms(element("excludes").get("value")),
        "active": element("alerts")["selected_option"]["value"] == "on",
    }


def form_button(text):
    """An actions block whose button opens the form, usable in any message or view."""
    return {"type": "actions", "elements": [
        {"type": "button", "action_id": "jobs_open_form", "style": "primary", "text": _plain(text)},
    ]}


def _summary_blocks(prefs):
    text = slack_escape(format_prefs(prefs)) if prefs else NOT_SET_UP_TEXT
    button = form_button("Edit my alerts" if prefs else "Set up job alerts")
    return text, [{"type": "section", "text": {"type": "mrkdwn", "text": text}}, button]


def build_home(prefs):
    _, blocks = _summary_blocks(prefs)
    context = {"type": "context", "elements": [{"type": "mrkdwn", "text": SCHEDULE_TEXT}]}
    return {"type": "home", "blocks": blocks + [context]}


def _publish_home(client, uid, prefs):
    try:
        client.views_publish(user_id=uid, view=build_home(prefs))
    except Exception as error:
        print(f"🔴 Error publishing the UMA Jobs Home tab for {uid}: {error}")


# --- Listeners ---------------------------------------------------------------

def handle_open_form(ack, body, client):
    ack()
    uid = body["user"]["id"]
    try:
        # Never fall back to a blank form: saving it would overwrite their picks.
        prefs = _load_prefs(uid)
        client.views_open(trigger_id=body["trigger_id"], view=build_form(prefs))
    except Exception as error:
        print(f"🔴 Error opening the job alerts form for {uid}: {error}")
        _send_dm(client, uid, ERROR_TEXT)


def handle_prefs_submit(ack, body, view, client):
    prefs = parse_form(view["state"]["values"])
    errors = validate_prefs(prefs["levels"], prefs["fields"], prefs["keywords"], prefs["excludes"])
    if errors:
        ack(response_action="errors", errors=errors)
        return
    ack()

    uid = body["user"]["id"]
    try:
        conn = _connect()
        try:
            store.save_prefs(conn, uid, **prefs)
            conn.commit()
        finally:
            conn.close()
    except Exception as error:
        print(f"🔴 Error saving job alerts for {uid}: {error}")
        _send_dm(client, uid, SAVE_FAILED_TEXT)
        return

    text = "You're set! " + slack_escape(format_prefs(prefs))
    try:
        conn = _connect()
        try:
            listings = store.latest_listings(conn)
        finally:
            conn.close()
        if listings:
            count = len(matching_listings(listings, prefs))
            noun = "job" if count == 1 else "jobs"
            text += f" In the last 24 hours that would have been {count} {noun}."
    except Exception as error:
        print(f"🔴 Error counting matching jobs for {uid}: {error}")

    try:
        _send_dm(client, uid, text)
    except Exception as error:
        print(f"🔴 Error confirming job alerts to {uid}: {error}")
    _publish_home(client, uid, prefs)


def handle_home_opened(event, client):
    if event.get("tab", "home") != "home":  # also fires for the Messages tab
        return
    uid = event["user"]
    try:
        prefs = _load_prefs(uid)
    except Exception as error:
        print(f"🔴 Error loading job alerts for {uid}'s Home tab: {error}")
        return
    _publish_home(client, uid, prefs)


def is_member_dm(message):
    return (message.get("channel_type") == "im" and "bot_id" not in message
            and message.get("subtype") != "bot_message")


def _reply_summary(say, prefs):
    text, blocks = _summary_blocks(prefs)
    say(text=text, blocks=blocks)


def _show_alerts(message, say):
    _reply_summary(say, _load_prefs(message["user"]))


def _stop_alerts(message, say):
    conn = _connect()
    try:
        found = store.set_active(conn, message["user"], False)
        conn.commit()
    finally:
        conn.close()
    if found:
        say(PAUSED_TEXT)
    else:
        _reply_summary(say, None)


def _show_help(message, say):
    say(HELP_TEXT)


# Keyed by the word after `jobs`; anything unknown gets help.
SUBCOMMANDS = {"": _show_alerts, "stop": _stop_alerts, "help": _show_help}


def handle_jobs_command(message, say):
    if not is_member_dm(message):
        return
    words = COMMAND_PATTERN.sub("", message["text"], count=1).split()
    subcommand = words[0].lower().strip(".,!?") if words else ""
    try:
        SUBCOMMANDS.get(subcommand, _show_help)(message, say)
    except Exception as error:
        print(f"🔴 Error in `jobs {subcommand}` for {message['user']}: {error}")
        say(ERROR_TEXT)


# The matcher keeps channel messages starting with "jobs" from being swallowed
# here when UMA Jobs shares UMABot's app.
jobs_app.message(COMMAND_PATTERN, matchers=[is_member_dm])(handle_jobs_command)
jobs_app.action("jobs_open_form")(handle_open_form)
jobs_app.view("jobs_prefs_form")(handle_prefs_submit)
jobs_app.event("app_home_opened")(handle_home_opened)
