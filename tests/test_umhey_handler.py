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
    monkeypatch.setattr(mod, "INVITE_DELAY", 0)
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

    def users_list(self, cursor=None, limit=200):
        return {"members": [{"id": "A"}, {"id": "M"}, {"id": "BOT", "is_bot": True},
                            {"id": "GONE", "deleted": True}, {"id": "USLACKBOT"}]}

    def chat_update(self, **k):
        self.posts.append({"update": True, **k})

    def reactions_add(self, **k):
        self.posts.append({"reaction": k["name"], "channel": k["channel"], "ts": k["timestamp"]})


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


from datetime import datetime, timedelta, timezone

NOW = datetime(2027, 1, 13, 20, 0, tzinfo=timezone.utc)  # a Wednesday, noon PT


def fake_round(h, monkeypatch, posted_days_ago=3, reminded=False, done=()):
    rnd = {"id": 7, "label": "Week 2", "posted_at": NOW - timedelta(days=posted_days_ago),
           "reminded_at": NOW if reminded else None,
           "pairs": [("A", "X"), ("A", "Y"), ("B", "X")], "done": set(done)}
    marked, reminded_ids = [], []
    monkeypatch.setattr(h.store, "latest_round", lambda c: rnd, raising=False)
    monkeypatch.setattr(h.store, "mark_done", lambda c, rid, pairs: marked.extend(pairs) or len(pairs), raising=False)
    monkeypatch.setattr(h.store, "mark_reminded", lambda c, rid: reminded_ids.append(rid), raising=False)
    return rnd, marked, reminded_ids


def photo(user, text, channel="C1"):
    return {"channel_type": "group", "channel": channel, "user": user, "text": text,
            "ts": "111.222", "files": [{"id": "F1"}]}


def test_photo_matcher(h):
    assert h.is_umhey_photo(photo("A", "hung out with <@X>!"))
    assert not h.is_umhey_photo(photo("A", "hung out with <@X>!", channel="C2"))
    assert not h.is_umhey_photo({**photo("A", "<@X>"), "files": []})
    assert not h.is_umhey_photo(photo("A", "no tags here"))
    assert not h.is_umhey_photo({**photo("A", "<@X>"), "bot_id": "B1"})


def test_photo_marks_pairs_done_and_reacts(h, monkeypatch):
    _, marked, _ = fake_round(h, monkeypatch)
    client = Client()
    h.handle_umhey_photo(photo("A", "umhey with <@X> and <@Y>"), client)
    assert marked == [("A", "X"), ("A", "Y")]
    assert client.posts == [{"reaction": "white_check_mark", "channel": "C1", "ts": "111.222"}]


def test_photo_from_non_pair_does_nothing(h, monkeypatch):
    _, marked, _ = fake_round(h, monkeypatch)
    client = Client()
    h.handle_umhey_photo(photo("Q", "with <@X>"), client)
    assert marked == [] and client.posts == []


def test_progress_command(h, monkeypatch):
    fake_round(h, monkeypatch, done={("A", "X")})
    said = []
    dm(h, "umhey progress", said, Client())
    assert "1/3" in said[-1] and "✅ <@X>" in said[-1]


def test_wednesday_reminders(h, monkeypatch):
    _, _, reminded = fake_round(h, monkeypatch, done={("A", "X")})
    client = Client()
    h.send_wednesday_reminders(client, NOW)
    dms = {p["channel"]: p["text"] for p in client.posts}
    assert set(dms) == {"DA", "DY", "DB", "DX", "DU05STUG8CRL", "DU9"}
    assert "<@Y>" in dms["DA"] and "<@X>" not in dms["DA"]
    assert "hang out" in dms["DB"]
    assert "1/3" in dms["DU9"] and "1/3" in dms["DU05STUG8CRL"]
    assert reminded == [7]


@pytest.mark.parametrize("kwargs", [{"reminded": True}, {"posted_days_ago": 1}])
def test_wednesday_reminders_skip(h, monkeypatch, kwargs):
    _, _, reminded = fake_round(h, monkeypatch, **kwargs)
    client = Client()
    h.send_wednesday_reminders(client, NOW)
    assert client.posts == [] and reminded == []


def test_wednesday_all_done_only_summary(h, monkeypatch):
    fake_round(h, monkeypatch, done={("A", "X"), ("A", "Y"), ("B", "X")})
    client = Client()
    h.send_wednesday_reminders(client, NOW)
    assert {p["channel"] for p in client.posts} == {"DU05STUG8CRL", "DU9"}


def test_manual_remind_sends_now_without_marking(h, monkeypatch):
    # posted 1 hour ago and already reminded: the manual command still sends
    _, _, reminded = fake_round(h, monkeypatch, posted_days_ago=0.04, reminded=True, done={("A", "X")})
    said, client = [], Client()
    dm(h, "umhey remind", said, client)
    assert {p["channel"] for p in client.posts} == {"DA", "DY", "DB", "DX"}
    assert reminded == []  # Wednesday's automatic reminder still runs
    assert "Sent reminders to 4" in said[-1] and "1/3" in said[-1]


def test_manual_remind_requires_coordinator(h, monkeypatch):
    fake_round(h, monkeypatch)
    said, client = [], Client()
    h.handle_umhey({"channel_type": "im", "user": "U0", "text": "umhey remind"}, said.append, client)
    assert client.posts == [] and "coordinators" in said[-1]


def test_manual_done_and_undone(h, monkeypatch):
    _, marked, _ = fake_round(h, monkeypatch)
    undone = []
    monkeypatch.setattr(h.store, "mark_undone", lambda c, rid, pairs: undone.extend(pairs) or len(pairs), raising=False)
    said, client = [], Client()
    dm(h, "umhey done <@X> <@A>", said, client)          # either order
    assert marked == [("A", "X")]
    dm(h, "umhey done <@A>", said, client)               # all of A's pairs
    assert marked[1:] == [("A", "X"), ("A", "Y")]
    dm(h, "umhey done <@Q> <@A>", said, client)          # not a pair this round
    assert len(marked) == 3 and "weren't paired" in said[-1]
    dm(h, "umhey undone <@A> <@Y>", said, client)
    assert undone == [("A", "Y")]
    h.handle_umhey({"channel_type": "im", "user": "U0", "text": "umhey done <@A>"}, said.append, client)
    assert len(marked) == 3 and "coordinators" in said[-1]



# --- Open pool: member commands, buttons, invite ---

def test_invite_dms_only_unanswered_members(h, monkeypatch):
    monkeypatch.setattr(h.store, "pool_answered", lambda c: {"A"})
    said, client = [], Client()
    dm(h, "umhey invite all", said, client)
    assert [p["channel"] for p in client.posts] == ["DM"], said
    ids = [e["action_id"] for b in client.posts[0]["blocks"] if b["type"] == "actions" for e in b["elements"]]
    assert ids == ["umhey_join", "umhey_decline"]
    assert "Sent the invite to 1 member" in said[-1]


def test_invite_needs_coordinator(h):
    said, client = [], Client()
    h.handle_umhey({"channel_type": "im", "user": "Z", "text": "umhey invite all"}, said.append, client)
    assert client.posts == [] and said == ["Only umhey coordinators can do that."]


def test_skip_and_unskip_by_any_member(h, monkeypatch):
    calls = []
    monkeypatch.setattr(h.store, "add_skip", lambda c, u: calls.append(("skip", u)) or True)
    monkeypatch.setattr(h.store, "remove_skip", lambda c, u: calls.append(("unskip", u)) or True)
    said = []
    for text in ("skip week", "Skip", "unskip"):
        h.handle_skip({"channel_type": "im", "user": "Z", "text": text}, said.append)
    h.handle_umhey({"channel_type": "im", "user": "Z", "text": "umhey skip"}, said.append, Client())
    assert calls == [("skip", "Z"), ("skip", "Z"), ("unskip", "Z"), ("skip", "Z")]
    assert "skipping next week" in said[0] and "back in" in said[2]


def test_skip_ignored_in_channels(h, monkeypatch):
    calls = []
    monkeypatch.setattr(h.store, "add_skip", lambda c, u: calls.append(u) or True)
    said = []
    h.handle_skip({"channel_type": "channel", "user": "Z", "text": "skip week"}, said.append)
    assert calls == [] and said == []


def test_join_leave_commands(h, monkeypatch):
    statuses = []
    monkeypatch.setattr(h.store, "set_pool_status", lambda c, u, s: statuses.append((u, s)))
    said = []
    h.handle_umhey({"channel_type": "im", "user": "Z", "text": "umhey join"}, said.append, Client())
    h.handle_umhey({"channel_type": "im", "user": "Z", "text": "umhey leave"}, said.append, Client())
    assert statuses == [("Z", "in"), ("Z", "out")]
    assert "You're in" in said[0] and "left" in said[1]


def test_join_button_sets_status_and_updates_message(h, monkeypatch):
    statuses, acks = [], []
    monkeypatch.setattr(h.store, "set_pool_status", lambda c, u, s: statuses.append((u, s)))
    client = Client()
    body = {"user": {"id": "Z"}, "channel": {"id": "DZ"}, "message": {"ts": "1.0"}}
    h.handle_umhey_join(lambda: acks.append(1), body, client)
    h.handle_umhey_decline(lambda: acks.append(1), body, client)
    assert statuses == [("Z", "in"), ("Z", "declined")] and acks == [1, 1]
    assert client.posts[0]["update"] and "You're in" in client.posts[0]["text"]
    assert "umhey join" in client.posts[1]["text"]


# --- Open pool: generate and post ---

def _pool_people(said_text):
    import re as _re
    return set(_re.findall(r"<@(\w+)>", said_text.split("Returning member umheys", 1)[1])) if "Returning member umheys" in said_text else set()


def test_generate_keeps_new_member_umheys_out_of_pool(h):
    state = h.store.load_state(None)
    state["pool"] = ["X", "P", "Q", "R"]
    for _ in range(10):
        said = []
        dm(h, "umhey generate", said, Client())
        pool_part = said[-1].split("Returning member umheys", 1)[1]
        # A→X or A→Y; whoever got A sits out the pool
        paired_old = h._preview["pairs"][0][1]
        assert paired_old not in {u for p in h._preview["pool_pairs"] for u in p}
        if paired_old == "X":
            assert sorted(h.logic.pool_groups(h._preview["pool_pairs"])[0]) == ["P", "Q", "R"]


def test_generate_leaves_skippers_out_of_everything(h):
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q", "R"]
    state["skips"] = {"P", "A"}
    said = []
    dm(h, "umhey generate", said, Client())
    assert h._preview["pairs"] == []
    assert h._preview["pool_pairs"] == [("Q", "R")]


def test_post_refuses_when_someone_skipped_after_generate(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q"]
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    state["skips"] = {"Q"}
    dm(h, "umhey post", said, client)
    assert client.posts == []
    assert "skipped or left" in said[-1] and "generate" in said[-1]


def test_post_refuses_when_someone_left_pool_after_generate(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q"]
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    state["pool"] = ["P"]
    dm(h, "umhey post", said, client)
    assert client.posts == [] and "skipped or left" in said[-1]


def test_post_sends_both_kinds(h, monkeypatch):
    saved = []
    monkeypatch.setattr(h.store, "save_round", lambda *a: saved.append(a) or 1)
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q"]
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    dm(h, "umhey post", said, client)
    channel = [p for p in client.posts if p["channel"] == "C1"]
    assert len(channel) == 1 and "Returning member umheys" in channel[0]["text"] and "<@P> ↔ <@Q>" in channel[0]["text"]
    assert saved[0][4] == [("P", "Q")]
    pool_dms = [p for p in client.posts if p["channel"] in ("DP", "DQ")]
    assert len(pool_dms) == 2
    for p in pool_dms:
        ids = [e["action_id"] for b in p["blocks"] if b["type"] == "actions" for e in b["elements"]]
        assert ids == ["umhey_leave"]


def test_generate_with_only_pool(h, monkeypatch):
    state = h.store.load_state(None)
    state["new_counts"] = {}
    state["pool"] = ["P", "Q"]
    said = []
    dm(h, "umhey generate", said, Client())
    assert h._preview["pool_pairs"] == [("P", "Q")] and "Returning member umheys" in said[-1]


def test_generate_with_nothing(h):
    state = h.store.load_state(None)
    state["new_counts"] = {}
    said = []
    dm(h, "umhey generate", said, Client())
    assert h._preview is None and "umhey invite" in said[-1]


def test_help_mentions_open_pool(h):
    for cmd in ("umhey invite", "skip week", "umhey pool", "umhey join", "umhey leave"):
        assert cmd in h.HELP_TEXT


def test_new_members_warned_when_all_returning_skip(h):
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q"]
    state["skips"] = {"X", "Y"}
    said = []
    dm(h, "umhey generate", said, Client())
    assert "Not enough eligible returning members" in said[-1] and "<@A>" in said[-1]


def test_post_refuses_when_someone_unskipped_or_joined_after_generate(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q", "R"]
    state["skips"] = {"R"}
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    state["skips"] = set()
    dm(h, "umhey post", said, client)
    assert client.posts == [] and "generate" in said[-1]
    dm(h, "umhey generate", said, client)
    state["pool"] = ["P", "Q", "R", "S"]
    dm(h, "umhey post", said, client)
    assert client.posts == [] and "generate" in said[-1]


def test_shortfall_shown_even_when_nothing_pairs(h):
    state = h.store.load_state(None)
    state["skips"] = {"X", "Y"}
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    assert "Not enough eligible returning members" in said[-1]
    dm(h, "umhey post", said, client)
    assert client.posts == []


def test_unrelated_skip_does_not_block_post(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    state = h.store.load_state(None)
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    unpaired = ({"X", "Y"} - {h._preview["pairs"][0][1]}).pop()
    state["skips"] = {unpaired}  # a returning member who wasn't paired this week skips
    dm(h, "umhey post", said, client)
    assert any(p["channel"] == "C1" for p in client.posts)


def test_post_clears_only_skips_it_saw(h, monkeypatch):
    saved = []
    monkeypatch.setattr(h.store, "save_round", lambda *a: saved.append(a) or 1)
    state = h.store.load_state(None)
    state["skips"] = {"S1"}
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    dm(h, "umhey post", said, client)
    assert set(saved[0][5]) == {"S1"}


def test_invite_specific_people_only(h, monkeypatch):
    monkeypatch.setattr(h.store, "pool_answered", lambda c: {"A"})
    said, client = [], Client()
    dm(h, "umhey invite <@A> <@Q>", said, client)
    # Named people get it even if they already answered (handy for testing).
    assert [p["channel"] for p in client.posts] == ["DA", "DQ"]
    assert "Sent the invite to 2 members" in said[-1]


# --- Bug hunt 3/4 ---

def test_invite_without_resolved_mention_sends_nothing(h):
    for text in ("umhey invite @rohan", "umhey invite rohan", "umhey invite"):
        said, client = [], Client()
        dm(h, text, said, client)
        assert client.posts == [], text
        assert "umhey invite all" in said[-1], text


def test_invite_all_sends_to_unanswered(h, monkeypatch):
    monkeypatch.setattr(h.store, "pool_answered", lambda c: {"A"})
    said, client = [], Client()
    dm(h, "umhey invite all", said, client)
    assert [p["channel"] for p in client.posts] == ["DM"]


def test_list_member_leaving_pool_after_generate_blocks_post(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q", "X", "Y"]
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    free_old = ({"X", "Y"} - {h._preview["pairs"][0][1]}).pop()
    assert free_old in {u for p in h._preview["pool_pairs"] for u in p}
    state["pool"] = [u for u in state["pool"] if u != free_old]
    dm(h, "umhey post", said, client)
    assert client.posts == [] and "generate" in said[-1]


def test_list_member_joining_pool_after_generate_blocks_post(h, monkeypatch):
    monkeypatch.setattr(h.store, "save_round", lambda *a: 1)
    state = h.store.load_state(None)
    state["pool"] = ["P", "Q"]
    said, client = [], Client()
    dm(h, "umhey generate", said, client)
    free_old = ({"X", "Y"} - {h._preview["pairs"][0][1]}).pop()
    state["pool"] = ["P", "Q", free_old]
    dm(h, "umhey post", said, client)
    assert client.posts == [] and "joined" in said[-1]


def test_shortfall_only_preview_does_not_offer_post(h):
    state = h.store.load_state(None)
    state["skips"] = {"X", "Y"}
    said = []
    dm(h, "umhey generate", said, Client())
    assert "umhey post" not in said[-1]


@pytest.mark.parametrize("text", ["skip this week", "skip next week", "skip week please",
                                  "skipweek", "Skip wk", "unskip please"])
def test_loose_skip_phrasings(h, monkeypatch, text):
    calls = []
    monkeypatch.setattr(h.store, "add_skip", lambda c, u: calls.append("skip") or True)
    monkeypatch.setattr(h.store, "remove_skip", lambda c, u: calls.append("unskip") or True)
    assert h.SKIP_PATTERN.match(text), text
    h.handle_skip({"channel_type": "im", "user": "Z", "text": text}, [].append)
    assert calls == ["unskip" if text.startswith("unskip") else "skip"]


def test_skip_pattern_not_too_greedy(h):
    for text in ("skipping practice today lol, anyone want to grab food after the meeting?",
                 "skiing this weekend"):
        assert not h.SKIP_PATTERN.match(text)
