"""Pure logic for umheys (UMA hangouts): parsing and weekly pairing.

No Slack, bot, or database imports here, so it can be unit-tested directly.
"""
import math
import random
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

USER_MENTION = re.compile(r"<@(\w+)(?:\|[^>]*)?>")
CHANNEL_MENTION = re.compile(r"<#(\w+)(?:\|[^>]*)?>")

Pair = Tuple[str, str]  # (new member id, returning member id)


def extract_user_ids(text: str) -> List[str]:
    seen = []
    for uid in USER_MENTION.findall(text or ""):
        if uid not in seen:
            seen.append(uid)
    return seen


def extract_channel_id(text: str) -> Optional[str]:
    m = CHANNEL_MENTION.search(text or "")
    return m.group(1) if m else None


@dataclass
class PairingResult:
    pairs: List[Pair] = field(default_factory=list)
    shortfalls: Dict[str, int] = field(default_factory=dict)
    skipped_meets: List[Pair] = field(default_factory=list)


def make_pairings(new_counts: Dict[str, int], old_ids: List[str],
                  history: Dict[Pair, int], must_meet: List[Pair],
                  avoid: Set[Pair], rng: random.Random,
                  old_max: Optional[Dict[str, int]] = None) -> PairingResult:
    """old_max: weekly limit per returning member (missing = no limit)."""
    old_max = old_max or {}
    result = PairingResult()
    old_set = set(old_ids)
    paired: Set[Pair] = set()
    have = {n: 0 for n in new_counts}
    load = {o: 0 for o in old_ids}

    def has_room(o):
        return o not in old_max or load[o] < old_max[o]

    def add(n, o):
        paired.add((n, o))
        result.pairs.append((n, o))
        have[n] += 1
        load[o] += 1

    for n, o in must_meet:
        if (n not in new_counts or o not in old_set or (n, o) in avoid
                or (n, o) in paired or have[n] >= new_counts[n] or not has_room(o)):
            result.skipped_meets.append((n, o))
        else:
            add(n, o)

    # Cap each returning member's load this round so a newly added (never-met)
    # returning member doesn't absorb every new member at once.
    total = sum(new_counts.values())
    cap = math.ceil(total / len(old_ids)) if old_ids else 0

    # New members with the fewest past umheys pick first, so when returning
    # members' limits leave too few slots, the same people don't miss out twice.
    past = {n: 0 for n in new_counts}
    for (n, _), c in history.items():
        if n in past:
            past[n] += c
    order = sorted(new_counts, key=lambda n: (past[n], rng.random()))
    active = [n for n in order if have[n] < new_counts[n]]
    while active:
        still = []
        for n in active:
            eligible = [o for o in old_ids
                        if (n, o) not in paired and (n, o) not in avoid and has_room(o)]
            if not eligible:
                continue
            best = min(eligible, key=lambda o: (load[o] >= cap, history.get((n, o), 0), load[o], rng.random()))
            add(n, best)
            if have[n] < new_counts[n]:
                still.append(n)
        active = still

    for n, count in new_counts.items():
        if have[n] < count:
            result.shortfalls[n] = count - have[n]
    return result


def _pair_lines(pairs: List[Pair]) -> List[str]:
    """One line per new member, in order of first appearance: • @new → @old1, @old2"""
    grouped: Dict[str, List[str]] = {}
    for n, o in pairs:
        grouped.setdefault(n, []).append(o)
    return [f"• <@{n}> → " + ", ".join(f"<@{o}>" for o in olds)
            for n, olds in grouped.items()]


def format_post(pairs: List[Pair], label: str, pool_pairs: List[Pair] = ()) -> str:
    lines = [f":wave: *Umheys for {label}*"]
    lines += _pair_lines(pairs)
    if pool_pairs:
        lines.append("*Returning member umheys*")
        lines += format_pool_lines(pool_pairs)
    lines.append("Reach out and find a time to hang out this week!")
    return "\n".join(lines)


def format_dms(pairs: List[Pair], label: str) -> Dict[str, str]:
    """A DM for everyone paired this week, keyed by user id."""
    as_new: Dict[str, List[str]] = {}
    as_old: Dict[str, List[str]] = {}
    for n, o in pairs:
        as_new.setdefault(n, []).append(o)
        as_old.setdefault(o, []).append(n)

    def names(ids):
        return ", ".join(f"<@{u}>" for u in ids)

    dms = {}
    for n, olds in as_new.items():
        dms[n] = (f":wave: Your umheys for {label}: {names(olds)}. "
                  "Reach out and find a time to hang out!")
    for o, news in as_old.items():
        dms[o] = (f":wave: You're an umhey this week ({label}) for {names(news)}, "
                  "who " + ("is" if len(news) == 1 else "are") +
                  " new to UMA. Reach out and find a time to hang out!")
    return dms


def format_preview(result: PairingResult, label: str,
                   pool_pairs: Optional[List[Pair]] = None, postable: bool = True) -> str:
    lines = [f"*Preview: umheys for {label}* ({len(result.pairs)} pairs)"]
    lines += _pair_lines(result.pairs) or ["(no new-member pairs)"]
    if pool_pairs is not None:
        if pool_pairs:
            lines.append(f"\n*Returning member umheys* ({len(pool_groups(pool_pairs))} groups)")
            lines += format_pool_lines(pool_pairs)
        else:
            lines.append("\nReturning member umheys: not enough people this week.")
    if result.shortfalls:
        lines.append("\n:warning: Not enough eligible returning members for "
                     "(add returning members or raise `umhey max`):")
        lines += [f"• <@{n}>: short by {k}" for n, k in result.shortfalls.items()]
    if result.skipped_meets:
        lines.append("\n:warning: Skipped must-meets (avoided, not on the lists, or count already full):")
        lines += [f"• <@{n}> → <@{o}>" for n, o in result.skipped_meets]
    if postable:
        lines.append("\nSend `umhey post` to post these, or `umhey generate` to reshuffle.")
    else:
        lines.append("\nNothing to post this week. Fix the warnings above, then run `umhey generate` again.")
    return "\n".join(lines)


def pairs_completed_by(poster: str, tagged: List[str], pairs: List[Pair]) -> List[Pair]:
    """Pairs a photo completes: every pair in the poster's group whose members
    all appear in the photo (the poster plus who they tagged). For a 1:1 pair
    that's the poster and their tagged partner; for a trio, one photo tagging
    both others completes all three pairs."""
    in_photo = set(tagged) | {poster}
    group = {u for p in pairs if poster in p for u in p}
    return [(n, o) for n, o in pairs
            if n in in_photo and o in in_photo and n in group and o in group and n != o]


def reminders_for(pairs: List[Pair], done: Set[Pair]) -> Dict[str, List[str]]:
    """Everyone in an unfinished pair, mapped to the partners they still owe a hangout."""
    out: Dict[str, List[str]] = {}
    for n, o in pairs:
        if (n, o) not in done:
            out.setdefault(n, []).append(o)
            out.setdefault(o, []).append(n)
    return out


def format_reminder(partners: List[str], label: str, channel_id: Optional[str]) -> str:
    who = ", ".join(f"<@{u}>" for u in partners)
    where = f" in <#{channel_id}>" if channel_id else ""
    return (f":wave: Reminder: you haven't posted your {label} umhey with {who} yet! "
            f"Find a time to hang out, then post a photo{where} tagging them.")


def format_progress(pairs: List[Pair], done: Set[Pair], label: str) -> str:
    grouped: Dict[str, List[str]] = {}
    for n, o in pairs:
        mark = "✅" if (n, o) in done else "❌"
        grouped.setdefault(n, []).append(f"{mark} <@{o}>")
    finished = sum(1 for p in pairs if p in done)
    lines = [f"*Umhey progress for {label}*: {finished}/{len(pairs)} done"]
    lines += [f"• <@{n}> → " + ", ".join(items) for n, items in grouped.items()]
    return "\n".join(lines)


# --- Open pool: anyone <-> anyone, one partner a week ---

POOL_ATTEMPTS = 60


def _key(a: str, b: str) -> Pair:
    return (a, b) if a < b else (b, a)


def make_pool_pairings(pool: List[str], history: Dict[Pair, int], avoid: Set[Pair],
                       busy: Set[str], rng: random.Random) -> List[Pair]:
    """Pair everyone eligible in the pool once (an odd one out makes a trio).

    Eligible = pool minus busy. Pairs come back as (smaller id, larger id); a
    trio comes back as its three pairs. History and avoid count in both
    orientations. Tries several random orders and keeps the one that leaves
    the fewest people out, then has the fewest repeat meetings.
    """
    people = sorted(set(pool) - set(busy))
    if len(people) < 2:
        return []
    met: Dict[Pair, int] = {}
    for (a, b), c in history.items():
        # Pool meetings are stored both ways round, so take the larger
        # orientation instead of adding them (that would count one meeting twice).
        met[_key(a, b)] = max(met.get(_key(a, b), 0), c)
    blocked = {_key(a, b) for a, b in avoid}

    def ok(a, b):
        return _key(a, b) not in blocked

    def seen(a, b):
        return met.get(_key(a, b), 0)

    best = None
    for _ in range(POOL_ATTEMPTS):
        order = people[:]
        rng.shuffle(order)
        groups: List[List[str]] = []
        leftover: List[str] = []
        while len(order) >= 2:
            a = order.pop(0)
            options = [b for b in order if ok(a, b)]
            if not options:
                leftover.append(a)
                continue
            b = min(options, key=lambda x: (seen(a, x), rng.random()))
            order.remove(b)
            groups.append([a, b])
        leftover += order
        alone = 0
        for p in leftover:
            fits = [g for g in groups if len(g) == 2 and all(ok(p, m) for m in g)]
            if not fits:
                alone += 1
                continue
            g = min(fits, key=lambda g: (sum(seen(p, m) for m in g), rng.random()))
            g.append(p)
        repeats = sum(seen(g[i], g[j]) for g in groups
                      for i in range(len(g)) for j in range(i + 1, len(g)))
        score = (alone, repeats)
        if best is None or score < best[0]:
            best = (score, groups)
    pairs: List[Pair] = []
    for g in best[1]:
        g = sorted(g)
        pairs += [(g[i], g[j]) for i in range(len(g)) for j in range(i + 1, len(g))]
    return pairs


def pool_groups(pairs: List[Pair]) -> List[List[str]]:
    """Recover the groups (2 or 3 people) from pool pairs, in order of first appearance."""
    groups: List[List[str]] = []
    where: Dict[str, int] = {}
    for a, b in pairs:
        i = where.get(a, where.get(b))
        if i is None:
            groups.append([])
            i = len(groups) - 1
        for u in (a, b):
            if u not in where:
                where[u] = i
                groups[i].append(u)
    return [sorted(g) for g in groups]


def format_pool_lines(pairs: List[Pair]) -> List[str]:
    return ["• " + " ↔ ".join(f"<@{u}>" for u in g) for g in pool_groups(pairs)]


def format_pool_dms(pairs: List[Pair], label: str) -> Dict[str, str]:
    dms = {}
    for g in pool_groups(pairs):
        for u in g:
            others = ", ".join(f"<@{o}>" for o in g if o != u)
            dms[u] = (f":wave: Your returning member umhey for {label}: {others}. "
                      "Reach out and find a time to hang out this week! When you meet, post a "
                      "photo in the umhey channel tagging them. DM me `skip week` to sit out next week.")
    return dms
