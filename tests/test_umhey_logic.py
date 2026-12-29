import random
from datetime import date

from umhey_logic import (
    PairingResult, extract_channel_id, extract_user_ids, format_post,
    format_preview, make_pairings, week_label,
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


def test_week_label():
    assert week_label(date(2027, 1, 7)) == "Jan 4"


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
