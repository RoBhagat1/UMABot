import pathlib
import sys
import types

import pytest


@pytest.fixture
def h(monkeypatch):
    class App:
        def message(self, *a, **k):
            return lambda f: f

        def action(self, *a, **k):
            return lambda f: f

        def view(self, *a, **k):
            return lambda f: f

        def event(self, *a, **k):
            return lambda f: f
    bot = types.ModuleType("bot"); bot.jobs_app = App()
    pg = types.ModuleType("psycopg2")

    class Conn:
        def __init__(self):
            self.commits = 0
            self.closed = False

        def commit(self): self.commits += 1
        def close(self): self.closed = True

    conns = []

    def connect(url):
        conns.append(Conn())
        return conns[-1]
    pg.connect = connect
    monkeypatch.setitem(sys.modules, "bot", bot)
    monkeypatch.setitem(sys.modules, "psycopg2", pg)
    sys.modules.pop("handlers.jobs", None)
    import handlers.jobs as mod
    db = {"prefs": {}, "listings": [], "conns": conns}
    monkeypatch.setattr(mod.store, "get_prefs", lambda c, u: db["prefs"].get(u))

    def save_prefs(c, uid, levels, fields, keywords, excludes, active):
        db["prefs"][uid] = {"levels": levels, "fields": fields, "keywords": keywords,
                            "excludes": excludes, "active": active}

    def set_active(c, uid, active):
        if uid not in db["prefs"]:
            return False
        db["prefs"][uid]["active"] = active
        return True
    monkeypatch.setattr(mod.store, "save_prefs", save_prefs)
    monkeypatch.setattr(mod.store, "set_active", set_active)
    monkeypatch.setattr(mod.store, "latest_listings", lambda c: db["listings"])
    db.update(launched=False, legacy=[], slept=[])
    monkeypatch.setattr(mod.store, "pref_user_ids", lambda c: set(db["prefs"]), raising=False)

    def mark_launched(c):
        first = not db["launched"]
        db["launched"] = True
        return first
    monkeypatch.setattr(mod.store, "is_launched", lambda c: db["launched"])
    monkeypatch.setattr(mod.store, "mark_launched", mark_launched)
    monkeypatch.setattr(mod.store, "legacy_subscriber_ids", lambda c: list(db["legacy"]))
    monkeypatch.setattr(mod.time, "sleep", db["slept"].append)
    mod.db = db
    yield mod
    sys.modules.pop("handlers.jobs", None)


class Client:
    def __init__(self):
        self.opened, self.published, self.posts = [], [], []
        self.updates = []

    def views_open(self, **k):
        self.opened.append(k)

    def views_publish(self, **k):
        self.published.append(k)

    def conversations_open(self, users):
        return {"channel": {"id": "D" + users}}

    def chat_postMessage(self, **k):
        self.posts.append(k)

    def chat_update(self, **k):
        self.updates.append(k)


class Ack:
    def __init__(self):
        self.calls = []

    def __call__(self, **k):
        self.calls.append(k)


PREFS = {"levels": ["intern"], "fields": ["marketing"], "keywords": ["legal", "brand"],
         "excludes": ["sales"], "active": True}

LISTING = {"id": "1", "title": "Marketing Intern", "company": "Acme", "location": "NY",
           "redirect_url": "https://x.test", "levels": ["intern"], "categories": []}


def state(levels=("intern",), fields=("marketing",), keywords=None, excludes=None, alerts="on"):
    checked = lambda values: {"selected_options": [{"value": v} for v in values]}
    return {
        "level": {"level": checked(levels)},
        "fields": {"fields": checked(fields)},
        "keywords": {"keywords": {"value": keywords}},
        "excludes": {"excludes": {"value": excludes}},
        "alerts": {"alerts": {"selected_option": {"value": alerts}}},
    }


def submit(h, values, client, ack=None):
    ack = ack or Ack()
    h.handle_prefs_submit(ack, {"user": {"id": "U1"}}, {"state": {"values": values}}, client)
    return ack


def dm(h, text, channel_type="im", user="U1", client=None, **extra):
    said = []
    message = {"channel_type": channel_type, "user": user, "text": text, **extra}
    h.handle_jobs_command(message, lambda *a, **k: said.append(a[0] if a else k), client or Client())
    return said


def blocks_by_id(view):
    return {b["block_id"]: b for b in view["blocks"] if "block_id" in b}


def buttons(blocks):
    return [e for b in blocks if b["type"] == "actions" for e in b["elements"]]


def state_from_view(view):
    values = {}
    for block_id, block in blocks_by_id(view).items():
        element = block["element"]
        values[block_id] = {element["action_id"]: {
            "selected_options": element.get("initial_options", []),
            "value": element.get("initial_value"),
            "selected_option": element.get("initial_option"),
        }}
    return values


# --- form ---

def test_button_click_opens_form(h):
    ack, client = Ack(), Client()
    h.handle_open_form(ack, {"trigger_id": "T1", "user": {"id": "U1"}}, client)
    assert ack.calls == [{}]
    assert client.opened[0]["trigger_id"] == "T1"
    view = client.opened[0]["view"]
    assert view["type"] == "modal" and view["callback_id"] == "jobs_prefs_form"
    assert view["title"]["text"] == "UMA Jobs alerts"
    assert view["submit"]["text"] == "Save" and view["close"]["text"] == "Cancel"


def test_failed_load_does_not_open_a_blank_form(h, monkeypatch):
    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(h.store, "get_prefs", boom)
    client = Client()
    h.handle_open_form(Ack(), {"trigger_id": "T1", "user": {"id": "U1"}}, client)
    assert not client.opened
    assert client.posts[0]["channel"] == "DU1"
    assert all(c.closed for c in h.db["conns"])


def test_form_defaults(h):
    blocks = blocks_by_id(h.build_form(None))
    assert list(blocks) == ["level", "fields", "keywords", "excludes", "alerts"]
    for block_id, block in blocks.items():
        assert block["element"]["action_id"] == block_id
    assert [o["value"] for o in blocks["level"]["element"]["initial_options"]] == ["intern", "newgrad"]
    assert blocks["alerts"]["element"]["initial_option"]["value"] == "on"
    assert "initial_options" not in blocks["fields"]["element"]
    assert "initial_value" not in blocks["keywords"]["element"]
    assert [blocks[b].get("optional", False) for b in blocks] == [False, True, True, True, False]


def test_form_prefills_keywords(h):
    blocks = blocks_by_id(h.build_form(PREFS))
    assert blocks["keywords"]["element"]["initial_value"] == "legal, brand"
    assert blocks["excludes"]["element"]["initial_value"] == "sales"


def test_form_omits_initial_options_without_fields(h):
    blocks = blocks_by_id(h.build_form({**PREFS, "fields": []}))
    assert "initial_options" not in blocks["fields"]["element"]


@pytest.mark.parametrize("prefs", [PREFS, {**PREFS, "fields": [], "excludes": [], "active": False,
                                           "levels": ["intern", "newgrad"]}])
def test_parse_form_round_trips_prefill(h, prefs):
    assert h.parse_form(state_from_view(h.build_form(prefs))) == prefs


# --- submit ---

def test_submit_with_no_level_shows_error_and_saves_nothing(h):
    client = Client()
    ack = submit(h, state(levels=()), client)
    assert ack.calls[0]["response_action"] == "errors"
    assert "level" in ack.calls[0]["errors"]
    assert not h.db["prefs"] and not client.posts and not client.published


def test_valid_submit_saves_dms_and_refreshes_home(h):
    h.db["listings"] = [LISTING]
    client = Client()
    ack = submit(h, state(keywords="Legal, brand"), client)
    assert ack.calls == [{}]
    assert h.db["prefs"]["U1"]["keywords"] == ["legal", "brand"]
    assert sum(c.commits for c in h.db["conns"]) == 1
    assert all(c.closed for c in h.db["conns"])
    assert client.posts[0]["channel"] == "DU1"
    text = client.posts[0]["text"]
    assert text.startswith("You're set! Internships in marketing")
    assert text.endswith(" In the last 24 hours that would have been 1 job.")
    assert client.published[0]["user_id"] == "U1"
    assert client.published[0]["view"]["type"] == "home"


@pytest.mark.parametrize("copies, phrase", [(0, "0 jobs"), (2, "2 jobs")])
def test_count_is_plural_unless_one(h, copies, phrase):
    h.db["listings"] = [LISTING] * copies if copies else [{**LISTING, "levels": ["newgrad"]}]
    client = Client()
    submit(h, state(), client)
    assert client.posts[0]["text"].endswith(f" would have been {phrase}.")


def test_count_left_out_without_listings(h):
    client = Client()
    submit(h, state(), client)
    assert "last 24 hours" not in client.posts[0]["text"]


def test_keywords_are_escaped(h):
    client = Client()
    submit(h, state(keywords="<!channel>"), client)
    assert "<!channel>" not in client.posts[0]["text"]
    assert "&lt;!channel&gt;" in client.posts[0]["text"]


def test_failed_save_tells_the_member(h, monkeypatch):
    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(h.store, "save_prefs", boom)
    client = Client()
    submit(h, state(), client)
    assert "didn't save" in client.posts[0]["text"]
    assert not client.published
    assert all(c.closed and not c.commits for c in h.db["conns"])


def test_failed_count_still_confirms_save(h, monkeypatch):
    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(h.store, "latest_listings", boom)
    client = Client()
    submit(h, state(), client)
    assert client.posts[0]["text"].startswith("You're set!")
    assert client.published


# --- Home tab ---

def test_home_without_prefs(h):
    client = Client()
    h.handle_home_opened({"user": "U1", "tab": "home"}, client)
    view = client.published[0]["view"]
    assert view["type"] == "home"
    assert "You haven't set up job alerts yet." in str(view)
    assert "Daily at noon, only on days with matches." in str(view)
    assert buttons(view["blocks"])[0]["action_id"] == "jobs_open_form"
    assert buttons(view["blocks"])[0]["text"]["text"] == "Set up job alerts"


def test_home_with_prefs(h):
    h.db["prefs"]["U1"] = dict(PREFS)
    client = Client()
    h.handle_home_opened({"user": "U1"}, client)
    view = client.published[0]["view"]
    assert "legal, brand" in str(view)
    assert buttons(view["blocks"])[0]["text"]["text"] == "Edit my alerts"


def test_opening_messages_tab_does_nothing(h):
    client = Client()
    h.handle_home_opened({"user": "U1", "tab": "messages"}, client)
    assert not client.published and not h.db["conns"]


# --- commands ---

@pytest.mark.parametrize("text", ["jobs", "  Jobs ", "jobs?"])
def test_jobs_shows_summary_and_button(h, text):
    h.db["prefs"]["U1"] = dict(PREFS)
    reply = dm(h, text)[0]
    assert "legal, brand" in reply["text"]
    assert buttons(reply["blocks"])[0]["text"]["text"] == "Edit my alerts"
    assert buttons(reply["blocks"])[0]["action_id"] == "jobs_open_form"


def test_jobs_without_prefs_offers_setup(h):
    reply = dm(h, "jobs")[0]
    assert reply["text"] == "You haven't set up job alerts yet."
    assert buttons(reply["blocks"])[0]["text"]["text"] == "Set up job alerts"


@pytest.mark.parametrize("text", ["jobs stop", "Jobs Stop."])
def test_jobs_stop_pauses(h, text):
    h.db["launched"] = True
    h.db["prefs"]["U1"] = dict(PREFS)
    assert dm(h, text) == ["Alerts paused. DM me `jobs` to turn them back on."]
    assert h.db["prefs"]["U1"]["active"] is False
    assert sum(c.commits for c in h.db["conns"]) == 1


def test_jobs_stop_without_prefs_offers_setup(h):
    h.db["launched"] = True
    reply = dm(h, "jobs stop")[0]
    assert reply["text"] == "You haven't set up job alerts yet."


@pytest.mark.parametrize("text", ["jobs help", "jobs xyz"])
def test_help_and_unknown(h, text):
    h.db["prefs"]["U1"] = dict(PREFS)
    assert dm(h, text) == [h.HELP_TEXT]
    assert h.db["prefs"]["U1"]["active"] is True


@pytest.mark.parametrize("kwargs", [{"channel_type": "channel"}, {"bot_id": "B1"},
                                    {"subtype": "bot_message"}])
def test_channel_and_bot_messages_ignored(h, kwargs):
    h.db["prefs"]["U1"] = dict(PREFS)
    assert dm(h, "jobs stop", **kwargs) == []
    assert h.db["prefs"]["U1"]["active"] is True
    assert not h.is_member_dm({"channel_type": "im", **kwargs})


# --- admin commands ---

ADMIN = "U05STUG8CRL"
REFUSED = "Sorry, only the UMA Jobs admin can do that."
COPY = (":briefcase: *UMA Jobs is back, and it's yours to customize.* Every day at noon, "
        "get new internships and new-grad roles that match what *you* want: marketing, PM, "
        "design, or your own keywords (legal, brand, sports...). Only on days with matches. "
        "Tap below to set it up in 30 seconds.")
LAUNCH_DM = ("UMA Jobs changed: set up your alerts to keep getting jobs. Pick your levels, "
             "fields and your own keywords; you'll only hear from me on days with matches.")


def admin(h, text, client=None):
    return dm(h, text, user=ADMIN, client=client)


def confirm(h, client, uid=ADMIN):
    ack = Ack()
    body = {"user": {"id": uid}, "container": {"channel_id": "D9", "message_ts": "1.2"}}
    h.handle_launch_confirm(ack, body, client)
    assert ack.calls == [{}]


@pytest.mark.parametrize("text", ["jobs preview", "jobs launch",
                                  "jobs announce <#C1|general> confirm"])
def test_non_admin_is_refused(h, text):
    client = Client()
    assert dm(h, text, client=client) == [REFUSED]
    assert not client.posts and not h.db["launched"] and not h.db["conns"]


def test_preview_without_prefs(h):
    assert admin(h, "jobs preview") == ["Fill out the form first: DM me `jobs`."]


def test_preview_shows_digest_before_launch(h):
    h.db["prefs"][ADMIN] = dict(PREFS)
    h.db["listings"] = [LISTING]
    assert admin(h, "jobs preview") == [h.format_digest([LISTING])]
    assert not h.db["launched"]


def test_preview_without_matches(h):
    h.db["prefs"][ADMIN] = dict(PREFS)
    assert admin(h, "jobs preview") == ["No matches in the latest run."]


def test_launch_asks_for_confirmation_and_sends_nothing(h):
    h.db["legacy"] = ["U2", "U3"]
    client = Client()
    reply = admin(h, "jobs launch", client)[0]
    assert "2 current subscribers" in reply["text"]
    button = buttons(reply["blocks"])[0]
    assert button["action_id"] == "jobs_launch_confirm"
    assert button["text"]["text"] == "Launch"
    assert not client.posts and not h.db["launched"]


def test_launch_when_already_launched(h):
    h.db["launched"] = True
    assert admin(h, "jobs launch") == ["Already launched."]


def test_confirm_by_non_admin_is_refused(h):
    h.db["legacy"] = ["U2"]
    client = Client()
    confirm(h, client, uid="U1")
    assert [(p["channel"], p["text"]) for p in client.posts] == [("DU1", REFUSED)]
    assert not h.db["launched"] and not client.updates


def test_launch_dms_only_legacy_subscribers(h):
    h.db["legacy"] = ["U2", "U3"]
    h.db["prefs"]["U7"] = dict(PREFS)  # filled the form, never subscribed the old way
    client = Client()
    confirm(h, client)
    assert [p["channel"] for p in client.posts] == ["DU2", "DU3", "D" + ADMIN]
    first = client.posts[0]
    assert first["text"] == LAUNCH_DM
    assert first["blocks"][0]["text"]["text"] == LAUNCH_DM
    assert buttons(first["blocks"])[0]["action_id"] == "jobs_open_form"
    assert client.posts[-1]["text"] == "Launched. Sent 2 setup messages (0 failed, 0 already set up)."
    assert h.db["slept"] == [1.3]
    assert client.updates == [{"channel": "D9", "ts": "1.2", "text": "Launching…", "blocks": []}]


def test_launch_commits_before_the_first_dm(h):
    h.db["legacy"] = ["U2"]
    commits = []

    class Watching(Client):
        def chat_postMessage(self, **k):
            commits.append(sum(c.commits for c in h.db["conns"]))
            super().chat_postMessage(**k)
    confirm(h, Watching())
    assert commits[0] == 1
    assert all(c.closed for c in h.db["conns"])


def test_second_confirm_sends_no_dms(h):
    h.db["legacy"] = ["U2"]
    confirm(h, Client())
    client = Client()
    confirm(h, client)
    assert [(p["channel"], p["text"]) for p in client.posts] == [("D" + ADMIN, "Already launched.")]


def test_one_failed_dm_does_not_stop_the_rest(h):
    h.db["legacy"] = ["U2", "U3", "U4"]

    class Flaky(Client):
        def chat_postMessage(self, **k):
            if k["channel"] == "DU3":
                raise RuntimeError("user gone")
            super().chat_postMessage(**k)
    client = Flaky()
    confirm(h, client)
    assert [p["channel"] for p in client.posts] == ["DU2", "DU4", "D" + ADMIN]
    assert client.posts[-1]["text"] == "Launched. Sent 2 setup messages (1 failed, 0 already set up)."


def test_failed_button_update_still_launches(h):
    h.db["legacy"] = ["U2"]

    class NoUpdate(Client):
        def chat_update(self, **k):
            raise RuntimeError("nope")
    client = NoUpdate()
    confirm(h, client)
    assert [p["channel"] for p in client.posts] == ["DU2", "D" + ADMIN]


def test_failed_subscriber_load_does_not_use_up_the_launch(h, monkeypatch):
    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(h.store, "legacy_subscriber_ids", boom)
    client = Client()
    confirm(h, client)
    assert not h.db["launched"]
    assert [p["text"] for p in client.posts] == [h.ERROR_TEXT]


@pytest.mark.parametrize("text", ["jobs announce <#C1|general>", "jobs announce <#C1>",
                                  "jobs announce <#C1|>"])
def test_announce_without_confirm_only_previews(h, text):
    client = Client()
    reply = admin(h, text, client)[0]
    assert COPY in reply and "Add `confirm` to post it." in reply
    assert not client.posts


@pytest.mark.parametrize("text", ["jobs announce", "jobs announce general confirm",
                                  "jobs announce confirm", "jobs announce <@U1> confirm",
                                  "jobs announce <#C1> don't confirm"])
def test_announce_usage(h, text):
    client = Client()
    assert admin(h, text, client) == [h.ANNOUNCE_USAGE]
    assert not client.posts


@pytest.mark.parametrize("launched", [False, True])
def test_announce_confirm_posts_with_button(h, launched):
    h.db["launched"] = launched
    client = Client()
    assert admin(h, "jobs announce <#C1|general> confirm", client) == ["Posted."]
    post = client.posts[0]
    assert post["channel"] == "C1" and post["text"] == COPY
    assert post["blocks"][0]["text"]["text"] == COPY
    assert buttons(post["blocks"])[0]["action_id"] == "jobs_open_form"
    assert buttons(post["blocks"])[0]["text"]["text"] == "Set up job alerts"


class SlackError(Exception):
    def __init__(self, code):
        self.response = {"error": code}


@pytest.mark.parametrize("code, expected", [
    ("not_in_channel", "Invite UMA Jobs to that channel first (/invite @UMA Jobs)."),
    ("channel_not_found", "Invite UMA Jobs to that channel first (/invite @UMA Jobs)."),
    ("is_archived", "Sorry, something went wrong. Please try again."),
])
def test_announce_errors(h, code, expected):
    class Refusing(Client):
        def chat_postMessage(self, **k):
            raise SlackError(code)
    assert admin(h, "jobs announce <#C1> confirm", Refusing()) == [expected]


# --- final review fixes ---

OLD_DIGEST_NOTE = "To stop the current daily internship digest, DM me `internship unsubscribe`."


def test_jobs_stop_before_launch_mentions_the_old_digest(h):
    h.db["prefs"]["U1"] = dict(PREFS)
    assert dm(h, "jobs stop") == [f"{h.PAUSED_TEXT}\n{OLD_DIGEST_NOTE}"]
    assert h.db["prefs"]["U1"]["active"] is False


def test_jobs_stop_before_launch_without_prefs_mentions_the_old_digest(h):
    reply = dm(h, "jobs stop")[0]
    assert reply["text"] == f"{h.NOT_SET_UP_TEXT}\n{OLD_DIGEST_NOTE}"
    assert OLD_DIGEST_NOTE in str(reply["blocks"])
    assert buttons(reply["blocks"])[0]["action_id"] == "jobs_open_form"


def test_launch_skips_subscribers_who_already_set_up(h):
    h.db["legacy"] = ["U2", "U3", "U4"]
    h.db["prefs"]["U3"] = {**PREFS, "active": False}
    client = Client()
    confirm(h, client)
    assert [p["channel"] for p in client.posts] == ["DU2", "DU4", "D" + ADMIN]
    assert client.posts[-1]["text"] == "Launched. Sent 2 setup messages (0 failed, 1 already set up)."
    assert h.db["slept"] == [1.3]


def test_launch_flags_itself_running_and_logs_each_dm(h, capsys):
    h.db["legacy"] = ["U2", "U3"]
    running = []

    class Watching(Client):
        def chat_postMessage(self, **k):
            running.append(h.LAUNCH_RUNNING.is_set())
            if k["channel"] == "DU3":
                raise RuntimeError("user gone")
            super().chat_postMessage(**k)
    confirm(h, Watching())
    assert running == [True, True, True]  # both DMs and the report
    assert not h.LAUNCH_RUNNING.is_set()
    out = capsys.readouterr().out
    assert "Launch DM sent to U2" in out and "Launch DM sent to U3" not in out


def test_launch_flag_is_cleared_if_the_loop_dies(h, monkeypatch):
    h.db["legacy"] = ["U2", "U3"]

    def boom(seconds):
        raise KeyboardInterrupt
    monkeypatch.setattr(h.time, "sleep", boom)
    with pytest.raises(KeyboardInterrupt):
        confirm(h, Client())
    assert not h.LAUNCH_RUNNING.is_set()


def test_restart_waits_while_launch_is_running(h, monkeypatch):
    exits = []
    monkeypatch.setattr(h.os, "_exit", exits.append)
    h.LAUNCH_RUNNING.set()
    h.restart_unless_launching()
    assert exits == []
    h.LAUNCH_RUNNING.clear()
    h.restart_unless_launching()
    assert exits == [1]


def test_app_schedules_the_guarded_restart():
    source = (pathlib.Path(__file__).parent.parent / "app.py").read_text()
    assert "add_job(restart_unless_launching, 'interval', hours=4)" in source
    assert "os._exit(1)" not in source
