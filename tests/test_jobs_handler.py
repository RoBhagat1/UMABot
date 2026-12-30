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
    mod.db = db
    yield mod
    sys.modules.pop("handlers.jobs", None)


class Client:
    def __init__(self):
        self.opened, self.published, self.posts = [], [], []

    def views_open(self, **k):
        self.opened.append(k)

    def views_publish(self, **k):
        self.published.append(k)

    def conversations_open(self, users):
        return {"channel": {"id": "D" + users}}

    def chat_postMessage(self, **k):
        self.posts.append(k)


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


def dm(h, text, channel_type="im", **extra):
    said = []
    message = {"channel_type": channel_type, "user": "U1", "text": text, **extra}
    h.handle_jobs_command(message, lambda *a, **k: said.append(a[0] if a else k))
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
    h.db["prefs"]["U1"] = dict(PREFS)
    assert dm(h, text) == ["Alerts paused. DM me `jobs` to turn them back on."]
    assert h.db["prefs"]["U1"]["active"] is False
    assert sum(c.commits for c in h.db["conns"]) == 1


def test_jobs_stop_without_prefs_offers_setup(h):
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
