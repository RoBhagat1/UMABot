import random

from umhey_logic import (
    PairingResult, extract_channel_id, extract_user_ids, format_post,
    format_preview, make_pairings,
)


def run(new_counts, old_ids, history=None, must_meet=None, avoid=None, seed=0):
    return make_pairings(new_counts, old_ids, history or {}, must_meet or [],
                         avoid or set(), random.Random(seed))


def partners(result, n):
    return [o for (nn, o) in result.pairs if nn == n]


def test_extract_ids_with_labels():
    assert extract_user_ids("umhey new <@U1> <@U2|amy> <@U1>") == ["U1", "U2"]
    assert extract_channel_id("umhey channel <#C9|umhey>") == "C9"
    assert extract_channel_id("<#C9>") == "C9"
    assert extract_channel_id("x") is None


def test_counts_respected_and_no_duplicate_pairs():
    r = run({"A": 2, "B": 1}, ["X", "Y", "Z"])
    assert len(partners(r, "A")) == 2
    assert len(set(partners(r, "A"))) == 2
    assert len(partners(r, "B")) == 1
    assert len(r.pairs) == 3
    assert r.shortfalls == {}


def test_load_spread_evenly():
    for seed in range(10):
        r = run({"A": 1, "B": 1, "C": 1}, ["X", "Y", "Z"], seed=seed)
        olds = sorted(o for _, o in r.pairs)
        assert olds == ["X", "Y", "Z"]


def test_must_meet_first():
    for seed in range(10):
        r = run({"A": 1}, ["X", "Y", "Z"], must_meet=[("A", "Z")], seed=seed)
        assert r.pairs == [("A", "Z")]


def test_must_meet_skipped_if_avoided_or_unknown():
    r = run({"A": 1}, ["X", "Y"], must_meet=[("A", "X"), ("A", "Q")], avoid={("A", "X")})
    assert ("A", "X") in r.skipped_meets
    assert ("A", "Q") in r.skipped_meets
    assert ("A", "X") not in r.pairs


def test_avoid_respected():
    r = run({"A": 2}, ["X", "Y"], avoid={("A", "X")})
    assert r.pairs == [("A", "Y")]
    assert r.shortfalls == {"A": 1}


def test_shortfall_when_not_enough_old():
    r = run({"A": 5}, ["X", "Y", "Z"])
    assert sorted(partners(r, "A")) == ["X", "Y", "Z"]
    assert r.shortfalls == {"A": 2}


def test_least_met_preferred_then_repeats_allowed():
    for seed in range(20):
        r = run({"A": 1}, ["X", "Y", "Z"], history={("A", "X"): 1, ("A", "Y"): 1}, seed=seed)
        assert r.pairs == [("A", "Z")]
    r = run({"A": 1}, ["X", "Y", "Z"], history={("A", "X"): 1, ("A", "Y"): 1, ("A", "Z"): 1})
    assert len(r.pairs) == 1


def test_different_seeds_vary():
    sets = {tuple(sorted(run({"A": 1, "B": 1, "C": 1, "D": 1}, ["W", "X", "Y", "Z"], seed=s).pairs))
            for s in range(1, 11)}
    assert len(sets) >= 2


def test_format_post_mentions():
    text = format_post([("A", "X")], "Jan 4")
    assert "<@A> → <@X>" in text
    assert "Jan 4" in text


def test_format_groups_by_new_member():
    pairs = [("A", "X"), ("B", "Y"), ("A", "Y"), ("B", "Z"), ("A", "Z")]
    for text in (format_post(pairs, "Jan 4"),
                 format_preview(PairingResult(pairs=pairs), "Jan 4")):
        assert "• <@A> → <@X>, <@Y>, <@Z>" in text
        assert "• <@B> → <@Y>, <@Z>" in text
        assert "↔" not in text
        assert text.index("<@A> →") < text.index("<@B> →")


def test_format_preview_reports_problems():
    res = PairingResult(pairs=[("A", "X")], shortfalls={"A": 2}, skipped_meets=[("B", "Y")])
    text = format_preview(res, "Jan 4")
    assert "<@A>" in text
    assert "short by 2" in text
    assert "<@B>" in text and "<@Y>" in text


def test_new_old_member_not_overloaded():
    new = {n: 1 for n in "ABCDEF"}
    history = {(n, o): 1 for n in "ABCDEF" for o in "XYZ"}
    for seed in range(10):
        r = run(new, ["X", "Y", "Z", "W"], history=history, seed=seed)
        loads = [sum(1 for _, o in r.pairs if o == x) for x in "XYZW"]
        assert len(r.pairs) == 6
        assert max(loads) <= 2  # ceil(6 / 4)


def run_max(new_counts, old_ids, old_max, history=None, must_meet=None, seed=0):
    return make_pairings(new_counts, old_ids, history or {}, must_meet or [],
                         set(), random.Random(seed), old_max=old_max)


def test_max_respected():
    for seed in range(10):
        r = run_max({"A": 2, "B": 2}, ["X", "Y"], {"X": 1, "Y": 1}, seed=seed)
        assert len(r.pairs) == 2
        assert sum(r.shortfalls.values()) == 2
        assert sorted(o for _, o in r.pairs) == ["X", "Y"]


def test_max_only_limits_listed_members():
    r = run_max({"A": 1, "B": 1, "C": 1}, ["X", "Y"], {"X": 1})
    loads = {o: sum(1 for _, oo in r.pairs if oo == o) for o in "XY"}
    assert loads == {"X": 1, "Y": 2}
    assert r.shortfalls == {}


def test_fewest_past_umheys_get_priority_when_short():
    for seed in range(20):
        r = run_max({"A": 1, "B": 1}, ["X"], {"X": 1}, history={("A", "Z"): 2}, seed=seed)
        assert r.pairs == [("B", "X")]
        assert r.shortfalls == {"A": 1}


def test_must_meet_respects_max():
    r = run_max({"A": 1, "B": 1}, ["X", "Y"], {"X": 1}, must_meet=[("A", "X"), ("B", "X")])
    assert ("B", "X") in r.skipped_meets
    assert ("A", "X") in r.pairs and ("B", "Y") in r.pairs


def test_format_dms_for_everyone_paired():
    from umhey_logic import format_dms
    dms = format_dms([("A", "X"), ("A", "Y"), ("B", "X")], "Jan 4")
    assert set(dms) == {"A", "B", "X", "Y"}
    assert "<@X>" in dms["A"] and "<@Y>" in dms["A"]
    assert "<@A>" in dms["X"] and "<@B>" in dms["X"]
    assert "<@A>" in dms["Y"] and "<@B>" not in dms["Y"]
    assert "Jan 4" in dms["A"]


def test_no_coffee_wording():
    from umhey_logic import format_dms
    pairs = [("A", "X")]
    texts = [format_post(pairs, "Week 1"), format_preview(PairingResult(pairs=pairs), "Week 1")]
    texts += list(format_dms(pairs, "Week 1").values())
    for t in texts:
        assert "coffee" not in t.lower()
    assert "hang out" in texts[0]
    assert all("hang out" in t for t in texts[2:])


def test_pairs_completed_by_photo():
    from umhey_logic import pairs_completed_by
    pairs = [("A", "X"), ("A", "Y"), ("B", "X")]
    assert pairs_completed_by("A", ["X", "Y", "Q"], pairs) == [("A", "X"), ("A", "Y")]
    assert pairs_completed_by("X", ["A", "B"], pairs) == [("A", "X"), ("B", "X")]
    assert pairs_completed_by("Q", ["A", "X"], pairs) == []


def test_reminders_for_unfinished_pairs():
    from umhey_logic import reminders_for
    pairs = [("A", "X"), ("A", "Y"), ("B", "X")]
    r = reminders_for(pairs, done={("A", "X")})
    assert r == {"A": ["Y"], "Y": ["A"], "B": ["X"], "X": ["B"]}


def test_format_reminder_and_progress():
    from umhey_logic import format_progress, format_reminder
    t = format_reminder(["Y", "Z"], "Week 2", "C1")
    assert "<@Y>" in t and "<@Z>" in t and "<#C1>" in t and "hang out" in t and "Week 2" in t
    p = format_progress([("A", "X"), ("A", "Y"), ("B", "X")], {("A", "X")}, "Week 2")
    assert "1/3" in p and "Week 2" in p
    assert "• <@A> → ✅ <@X>, ❌ <@Y>" in p
    assert "• <@B> → ❌ <@X>" in p


# --- Open pool ---
import umhey_logic as logic


def test_pool_pairs_everyone_once():
    pairs = logic.make_pool_pairings(["A", "B", "C", "D"], {}, set(), set(), random.Random(1))
    people = [u for p in pairs for u in p]
    assert sorted(people) == ["A", "B", "C", "D"] and len(pairs) == 2


def test_pool_odd_makes_one_trio():
    for seed in range(20):
        pairs = logic.make_pool_pairings(["A", "B", "C", "D", "E"], {}, set(), set(), random.Random(seed))
        groups = logic.pool_groups(pairs)
        assert sorted(len(g) for g in groups) == [2, 3]
        assert sorted(u for g in groups for u in g) == ["A", "B", "C", "D", "E"]


def test_pool_small_sizes():
    assert logic.make_pool_pairings([], {}, set(), set(), random.Random(1)) == []
    assert logic.make_pool_pairings(["A"], {}, set(), set(), random.Random(1)) == []
    trio = logic.make_pool_pairings(["A", "B", "C"], {}, set(), set(), random.Random(1))
    assert logic.pool_groups(trio) == [["A", "B", "C"]]
    assert sorted(trio) == [("A", "B"), ("A", "C"), ("B", "C")]


def test_pool_skips_busy_people():
    pairs = logic.make_pool_pairings(["A", "B", "C"], {}, set(), {"C"}, random.Random(1))
    assert pairs == [("A", "B")]


def test_pool_prefers_unmet_either_orientation():
    # A met B (stored as B,A) and C; B met C. Only pairing that's all-new: A-D, B-C? B met C.
    hist = {("B", "A"): 1, ("A", "C"): 1}
    for seed in range(20):
        pairs = logic.make_pool_pairings(["A", "B", "C", "D"], hist, set(), set(), random.Random(seed))
        assert ("A", "D") in pairs


def test_pool_respects_avoid_either_orientation():
    for seed in range(20):
        pairs = logic.make_pool_pairings(["A", "B", "C", "D"], {}, {("B", "A")}, set(), random.Random(seed))
        assert ("A", "B") not in pairs


def test_pool_trio_respects_avoid():
    # Odd pool where the leftover avoids one pair's members.
    for seed in range(30):
        pairs = logic.make_pool_pairings(["A", "B", "C", "D", "E"], {},
                                         {("E", "A"), ("E", "B")}, set(), random.Random(seed))
        for g in logic.pool_groups(pairs):
            if "E" in g:
                assert "A" not in g and "B" not in g


def test_format_pool_lines_and_dms():
    pairs = [("A", "B"), ("C", "D"), ("C", "E"), ("D", "E")]
    assert logic.format_pool_lines(pairs) == ["• <@A> ↔ <@B>", "• <@C> ↔ <@D> ↔ <@E>"]
    dms = logic.format_pool_dms(pairs, "Week 3")
    assert set(dms) == {"A", "B", "C", "D", "E"}
    assert "<@D>" in dms["C"] and "<@E>" in dms["C"] and "<@B>" in dms["A"]


def test_format_post_pool_only_and_both():
    only = logic.format_post([], "Week 2", pool_pairs=[("A", "B")])
    assert "Returning member umheys" in only and "<@A> ↔ <@B>" in only and "→" not in only
    both = logic.format_post([("N", "O")], "Week 2", pool_pairs=[("A", "B")])
    assert both.index("<@N> → <@O>") < both.index("Returning member umheys")


def test_trio_photo_completes_all_three_pairs():
    trio = [("A", "B"), ("A", "C"), ("B", "C")]
    done = logic.pairs_completed_by("A", ["B", "C"], trio + [("X", "Y")])
    assert sorted(done) == trio
    assert logic.reminders_for(trio, set(done)) == {}
    # Tagging a pair you're not grouped with does nothing.
    assert logic.pairs_completed_by("X", ["B", "C"], trio) == []


def test_pool_repeat_counts_once_not_twice():
    # load_state stores a pool meeting both ways; it must still count as one.
    hist = {("A", "B"): 1, ("B", "A"): 1, ("A", "C"): 1, ("B", "D"): 1, ("A", "D"): 1, ("B", "C"): 1}
    for seed in range(50):
        pairs = logic.make_pool_pairings(["A", "B", "C", "D"], hist, set(), set(), random.Random(seed))
        assert sorted(pairs) == [("A", "B"), ("C", "D")]
