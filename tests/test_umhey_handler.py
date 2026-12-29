import sys
import types

import pytest


@pytest.fixture
def h(monkeypatch):
    class App:
        def message(self, *a, **k):
            return lambda f: f
    bot = types.ModuleType("bot"); bot.app = App(); bot.BOT_USER_ID = "B"
    pg = types.ModuleType("psycopg2")

    class Conn:
        def commit(self): pass
        def close(self): pass
    pg.connect = lambda url: Conn()
    tz = types.ModuleType("pytz"); tz.timezone = lambda z: None
    monkeypatch.setitem(sys.modules, "bot", bot)
    monkeypatch.setitem(sys.modules, "psycopg2", pg)
    monkeypatch.setitem(sys.modules, "pytz", tz)
    sys.modules.pop("handlers.umhey", None)
    import handlers.umhey as mod
    state = {"count_overrides": {}, "new_counts": {"A": 1}, "channel_id": "C1",
             "default_count": 1, "old_ids": ["X", "Y"], "must_meet": [],
             "avoid": set(), "history": {}, "old_max": {}, "max_overrides": {}, "default_max": None}
    monkeypatch.setattr(mod.store, "list_admins", lambda c: ["U9"])
    monkeypatch.setattr(mod.store, "load_state", lambda c: state)
    monkeypatch.setattr(mod.store, "get_setting", lambda c, k, d=None: {"channel_id": "C1"}.get(k, d))
    monkeypatch.setattr(mod.store, "get_role", lambda c, u: {"A": "new", "X": "old", "Y": "old"}.get(u))
    for name in ("add_pref", "remove_pref", "set_members", "remove_member", "set_count", "set_setting"):
        monkeypatch.setattr(mod.store, name, lambda *a, **k: True)
    yield mod
    sys.modules.pop("handlers.umhey", None)


class Client:
    def __init__(self, unreachable=()):
        self.posts = []
        self.unreachable = set(unreachable)

    def conversations_open(self, users):
        if users in self.unreachable:
            raise RuntimeError("cannot_dm_bot")
        return {"channel": {"id": "D" + users}}

    def chat_postMessage(self, **k):
        self.posts.append(k)


def dm(h, text, said, client):
    h.handle_umhey({"channel_type": "im", "user": "U9", "text": text}, said.append, client)


def test_failed_save_does_not_allow_double_post(h, monkeypatch):
    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(h.store, "save_round", boom)
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    dm(h, "umhey post", said, client)
    channel_posts = [p for p in client.posts if p["channel"] == "C1"]
    assert len(channel_posts) == 1
    assert any("not saved" in m for m in said)
    dm(h, "umhey post", said, client)
    assert len([p for p in client.posts if p["channel"] == "C1"]) == 1


@pytest.mark.parametrize("cmd", ["umhey avoid <@A> <@X>", "umhey remove <@X>",
                                 "umhey old <@Y>", "umhey count 2", "umhey meet <@A> <@Y>"])
def test_changes_after_generate_invalidate_preview(h, cmd):
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    dm(h, cmd, said, client)
    dm(h, "umhey post", said, client)
    assert client.posts == []
    assert "generate" in said[-1]


def test_post_dms_each_paired_person(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    said, client = [], Client(unreachable={"X", "Y"})
    dm(h, "umhey generate", said, client)
    dm(h, "umhey post", said, client)
    channels = [p["channel"] for p in client.posts]
    assert channels == ["C1", "DA"]  # channel post, then A's DM; the old member can't be DMed
    assert "Posted" in said[-2] and "DMed 1 of 2" in said[-1] and "<@" in said[-1]


def test_channel_help_points_to_dm(h):
    said = []
    h.handle_umhey({"channel_type": "channel", "user": "U9", "text": "umhey help"}, said.append, Client())
    assert len(said) == 1 and "DM" in said[0] and "umhey generate" in said[0]


def test_channel_command_redirects_without_acting(h, monkeypatch):
    calls = []
    monkeypatch.setattr(h.store, "set_members", lambda *a: calls.append(a))
    said = []
    h.handle_umhey({"channel_type": "channel", "user": "U9", "text": "umhey new <@A>"}, said.append, Client())
    assert calls == [] and len(said) == 1 and "DM me" in said[0]


def test_bot_messages_ignored_everywhere(h):
    said = []
    h.handle_umhey({"channel_type": "channel", "user": "U9", "bot_id": "B1", "text": "umhey help"}, said.append, Client())
    assert said == []


def test_casual_channel_chatter_ignored(h):
    said = []
    for text in ("umhey with sasha was fun!", "umhey"):
        h.handle_umhey({"channel_type": "channel", "user": "U9", "text": text}, said.append, Client())
    assert said == []


def test_multiple_command_lines_in_one_message(h, monkeypatch):
    calls = []
    monkeypatch.setattr(h.store, "set_members", lambda conn, ids, role: calls.append((ids, role)))
    said = []
    dm(h, "umhey new <@A> <@B>\numhey old <@X> <@Y>", said, Client())
    assert calls == [(["A", "B"], "new"), (["X", "Y"], "old")]
    assert len(said) == 2


def test_continuation_line_belongs_to_previous_command(h, monkeypatch):
    calls = []
    monkeypatch.setattr(h.store, "set_members", lambda conn, ids, role: calls.append((ids, role)))
    dm(h, "umhey new <@A>\n<@B> <@C>", [], Client())
    assert calls == [(["A", "B", "C"], "new")]


def test_max_commands(h, monkeypatch):
    settings, counts, deleted = [], [], []
    monkeypatch.setattr(h.store, "set_setting", lambda c, k, v: settings.append((k, v)))
    monkeypatch.setattr(h.store, "delete_setting", lambda c, k: deleted.append(k), raising=False)
    monkeypatch.setattr(h.store, "set_count", lambda c, u, n: counts.append((u, n)) or True)
    said = []
    dm(h, "umhey max 2", said, Client())
    dm(h, "umhey max <@X> 3", said, Client())
    dm(h, "umhey max <@A> 3", said, Client())
    dm(h, "umhey max off", said, Client())
    dm(h, "umhey max 9", said, Client())
    assert settings == [("default_max", 2)]
    assert counts == [("X", 3)]
    assert "returning" in said[2]
    assert deleted == ["default_max"]
    assert "1 to 5" in said[4]


def test_week_number_label_and_increment(h, monkeypatch):
    settings = {"channel_id": "C1"}
    monkeypatch.setattr(h.store, "get_setting", lambda c, k, d=None: settings.get(k, d))
    monkeypatch.setattr(h.store, "set_setting", lambda c, k, v: settings.__setitem__(k, str(v)))
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    assert "Week 1" in said[-1]
    dm(h, "umhey week 3", said, client)
    assert settings["week_number"] == "3"
    dm(h, "umhey week", said, client)
    assert "Week 3" in said[-1]
    dm(h, "umhey generate", said, client)
    assert "Week 3" in said[-1]
    dm(h, "umhey post", said, client)
    assert "Week 3" in client.posts[0]["text"]
    assert settings["week_number"] == "4"
    dm(h, "umhey week 0", said, client)
    assert settings["week_number"] == "4" and "1 to 52" in said[-1]
