# Open umhey pool + UMA Jobs app Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let any UMA member opt in to a weekly anyone↔anyone umhey (posted with the coordinator's weekly round, at most one umhey per person per week from the pool, with `skip week`), and move the internship digest to a second Slack app run by the same process.

**Architecture:** Pool pairing is a pure function in `umhey_logic.py`. A group of three is stored as three pairs, so check-ins, reminders and `done` work unchanged. `umhey generate` builds both kinds; `umhey post` posts both in one message. The Jobs app is a second Bolt `App` in `bot.py` (`jobs_app`), which falls back to `app` when its tokens are unset.

**Tech Stack:** Python 3, slack_bolt (Socket Mode), psycopg2 on Supabase Postgres, APScheduler, pytest.

**Spec:** `docs/superpowers/specs/2026-12-30-umhey-pool-and-jobs-app-design.md`

## Global Constraints

- One repo, one Fly machine. No new paid services. Fly bill stays under $5/month.
- Nothing is pushed or deployed without Rohan's approval of that push/deploy.
- Tokens never pass through chat. Rohan sets `JOBS_SLACK_BOT_TOKEN` and `JOBS_SLACK_APP_TOKEN` with `fly secrets set` himself.
- With the Jobs env vars unset, behavior is exactly today's (digest from UMABot).
- Tests: `../venv-umhey/bin/python -m pytest -q` from the repo root (43 tests pass at BASE).
- Test data uses made-up Slack ids (`A`, `B`, `U1`...), never real members.

## Review Focus

1. Someone skips or leaves after `generate` and before `post`: `post` must refuse and ask for a new `generate`.
2. Pool of 0, 1, 2, 3 eligible people (no pairs, no pairs, one pair, one trio). An odd pool must never leave one person alone.
3. A restart (every 4 hours) drops `_preview`; button clicks and `skip week` must still work from the DB alone.
4. Pool history in both orientations: (A,B) and (B,A) count as the same meeting, including new-member history.
5. Jobs app: the `is_internship_reply` matcher uses the right bot user id per app, so neither bot answers its own messages.

---

### Task 1: Pool pairing logic

**Files:**
- Modify: `umhey_logic.py`
- Test: `tests/test_umhey_logic.py`

**Interfaces:**
- Produces: `make_pool_pairings(pool: List[str], history: Dict[Pair, int], avoid: Set[Pair], busy: Set[str], rng: random.Random) -> List[Pair]`. Returns pairs with each member once; with an odd number of eligible people, the last person is added to one pair, giving three pairs `(a,b),(a,c),(b,c)`. Eligible = `pool` minus `busy`. Pair tuples are `(min(a,b), max(a,b))`.
- Produces: `pool_groups(pairs: List[Pair]) -> List[List[str]]` (recovers groups of 2 or 3, in order), `format_pool_lines(pairs) -> List[str]` (`• <@a> ↔ <@b>` / `• <@a> ↔ <@b> ↔ <@c>`), `format_pool_dms(pairs, label) -> Dict[str, str]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_pool_pairs_everyone_once():
    pairs = logic.make_pool_pairings(["A","B","C","D"], {}, set(), set(), random.Random(1))
    people = [u for p in pairs for u in p]
    assert sorted(people) == ["A","B","C","D"] and len(pairs) == 2

def test_pool_odd_makes_one_trio():
    pairs = logic.make_pool_pairings(["A","B","C","D","E"], {}, set(), set(), random.Random(1))
    groups = logic.pool_groups(pairs)
    assert sorted(len(g) for g in groups) == [2, 3]
    assert sorted(u for g in groups for u in g) == ["A","B","C","D","E"]

def test_pool_small_sizes():
    assert logic.make_pool_pairings([], {}, set(), set(), random.Random(1)) == []
    assert logic.make_pool_pairings(["A"], {}, set(), set(), random.Random(1)) == []
    assert len(logic.pool_groups(logic.make_pool_pairings(["A","B","C"], {}, set(), set(), random.Random(1)))) == 1

def test_pool_skips_busy_people():
    pairs = logic.make_pool_pairings(["A","B","C"], {}, set(), {"C"}, random.Random(1))
    assert pairs == [("A","B")]

def test_pool_prefers_unmet_either_orientation():
    # A met B (stored as new→old B,A) and C; A has never met D.
    hist = {("B","A"): 1, ("A","C"): 1, ("B","C"): 0}
    for seed in range(20):
        pairs = logic.make_pool_pairings(["A","B","C","D"], hist, set(), set(), random.Random(seed))
        assert ("A","D") in pairs

def test_pool_respects_avoid_either_orientation():
    for seed in range(20):
        pairs = logic.make_pool_pairings(["A","B"," C".strip(),"D"], {}, {("B","A")}, set(), random.Random(seed))
        assert ("A","B") not in pairs

def test_format_pool_lines_and_dms():
    pairs = [("A","B"), ("C","D"), ("C","E"), ("D","E")]
    assert logic.format_pool_lines(pairs) == ["• <@A> ↔ <@B>", "• <@C> ↔ <@D> ↔ <@E>"]
    dms = logic.format_pool_dms(pairs, "Week 3")
    assert set(dms) == {"A","B","C","D","E"} and "<@D>" in dms["C"] and "<@E>" in dms["C"]
```

- [ ] **Step 2: Run to verify they fail**

Run: `../venv-umhey/bin/python -m pytest -q tests/test_umhey_logic.py -k pool`
Expected: FAIL, `AttributeError: module 'umhey_logic' has no attribute 'make_pool_pairings'`

- [ ] **Step 3: Implement in `umhey_logic.py`**

Greedy: shuffle the eligible people with `rng`, then repeatedly take the person with the fewest unmet options and pair them with the partner minimizing `(met(a,b), rng.random())`, where `met` sums both orientations of `history` and avoided pairs are excluded. If no non-avoided partner is left for someone, they go to the leftover list. Leftover single person joins the first group whose members it doesn't avoid (a trio). `pool_groups` merges pairs that share a person.

- [ ] **Step 4: Run tests**

Run: `../venv-umhey/bin/python -m pytest -q`
Expected: all pass (43 + 7)

- [ ] **Step 5: Commit** — `git commit -am "Umhey pool: pairing logic"`

### Task 2: Storage

**Files:**
- Modify: `database.py` (umhey_tables_commands), `umhey_store.py`
- Test: `tests/test_umhey_store.py` (new; uses a fake cursor recording SQL)

**Interfaces:**
- Produces tables: `umhey_pool(user_id TEXT PRIMARY KEY, status TEXT NOT NULL CHECK (status IN ('in','out','declined')), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`, `umhey_skips(user_id TEXT PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`, `ALTER TABLE umhey_pairings ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'new'`.
- Produces in `umhey_store`: `set_pool_status(conn, user_id, status)`, `pool_members(conn) -> List[str]` (status 'in'), `pool_answered(conn) -> Set[str]` (any status), `add_skip(conn, user_id) -> bool` (False if already skipping), `remove_skip(conn, user_id) -> bool`, `skips(conn) -> Set[str]`.
- Changes: `save_round(conn, posted_by, pairs, label=None, pool_pairs=())` inserts pool pairs with `kind='pool'` and deletes `umhey_skips` rows in the same transaction. `load_state` adds `"pool": pool_members`, `"skips": skips`. `history` stays keyed by stored orientation (logic handles both).

- [ ] **Step 1:** Failing tests: `save_round` with `pool_pairs=[("A","B")]` issues an insert with `'pool'` and a `DELETE FROM umhey_skips`; `add_skip` returns False on the second call (fake cursor rowcount 0); `load_state` returns `pool` and `skips` keys.
- [ ] **Step 2:** Run `pytest -q tests/test_umhey_store.py`, Expected: FAIL (no such functions).
- [ ] **Step 3:** Implement (`INSERT ... ON CONFLICT (user_id) DO UPDATE SET status=..., updated_at=NOW()`; skips use `ON CONFLICT DO NOTHING` and rowcount).
- [ ] **Step 4:** Full suite passes.
- [ ] **Step 5: Commit** — `"Umhey pool: tables and store"`

### Task 3: Member commands, buttons, and invite

**Files:**
- Modify: `handlers/umhey.py`
- Test: `tests/test_umhey_handler.py` (fake `App` gains `.action`)

**Interfaces:**
- Consumes: Task 2 store functions.
- Produces member commands (no coordinator check, DM only): `umhey join`, `umhey leave`, `umhey skip`, `umhey unskip`, plus a listener for bare `skip week` / `skip` / `unskip` (regex `^\s*(un)?skip( week)?\s*$`, DM only).
- Produces coordinator commands: `umhey invite`, `umhey pool`, `umhey pool remove @a`.
- Produces actions: `umhey_join`, `umhey_decline`, `umhey_leave` (Bolt `@app.action`, `ack()` then update store, then `client.chat_update` the message text).
- `_all_workspace_user_ids` moves from `handlers/internships.py` to `utils.py` and both import it.

Copy (exact):
- Invite DM: ":wave: UMA is starting open umheys: each week you'd get paired with one other member to hang out. Want in?" with buttons **Join umheys** / **No thanks**.
- After Join: "You're in! You'll get your first partner when the next umheys go out. DM me `skip week` to sit out a week, or `umhey leave` to stop."
- After No thanks: "No problem. If you change your mind, DM me `umhey join`."
- `skip week`: "You're skipping next week's umheys. Changed your mind? DM me `unskip`." / already: "You're already skipping next week."
- `unskip`: "You're back in for next week's umheys." / not skipping: "You weren't skipping."

- [ ] **Step 1:** Failing tests:
  - `umhey invite` DMs only users not in `pool_answered` (fake `users_list` with A, B, a bot, a deleted user; A answered → only B is DMed, with blocks containing action ids `umhey_join` and `umhey_decline`), and replies "Sent the invite to 1 member."
  - a non-coordinator `umhey invite` → "Only umhey coordinators can do that."
  - `skip week` from a non-coordinator calls `add_skip` and replies with the skip copy; `unskip` calls `remove_skip`.
  - a `skip week` or `umhey skip` clears `_preview` only if that user is in it (preview stale) — covered in Task 4.
  - `umhey_join` action sets status 'in' and updates the message.
- [ ] **Step 2:** Run, Expected FAIL.
- [ ] **Step 3:** Implement. The invite sleeps 1.1s between DMs. Member commands are handled before the coordinator check. Status text adds "Open pool (N): ..." and "Skipping next round: ...".
- [ ] **Step 4:** Full suite passes.
- [ ] **Step 5: Commit** — `"Umhey pool: join, leave, skip, invite"`

### Task 4: Generate and post both kinds

**Files:**
- Modify: `handlers/umhey.py`, `umhey_logic.py` (`format_post`, `format_preview` get an optional `pool_pairs`)
- Test: `tests/test_umhey_handler.py`, `tests/test_umhey_logic.py`

**Interfaces:**
- Consumes: `make_pool_pairings`, `format_pool_lines`, `format_pool_dms` (Task 1); `load_state()["pool"|"skips"]` (Task 2).
- `_preview` becomes `{"pairs", "pool_pairs", "label", "people": Set[str]}`.

Rules:
- Skippers are removed from `new_counts` and `old_ids` before `make_pairings`.
- `busy` = everyone in this round's new-member pairs, plus skippers. Pool pairing runs on `state["pool"]` with that `busy`.
- `generate` works when either the new-member lists or the pool has people; the old "add members first" message shows only when both are empty. If fewer than 2 pool members are eligible, the preview says "Open umheys: not enough people this week."
- Post message: today's header and new-member lines, then "*Open umheys*" and the pool lines, then the closing line. With no new-member pairs, only the open section.
- `post` reloads `skips` and `pool`; if anyone in `_preview["people"]` is now skipping or out of the pool, it replies "Someone in this preview skipped or left since you generated it. Run `umhey generate` again." and posts nothing.
- Pool DMs are sent with a **Leave umheys** button (`umhey_leave`). A person in both kinds can't happen (busy rule).
- `save_round(..., pool_pairs=...)` clears skips.

- [ ] **Step 1:** Failing tests:
  - generate with state new A→X, pool [X, P, Q, R] → preview: X not in any pool pair; P, Q, R in one trio.
  - skipper P: generate leaves P out of both kinds.
  - post after `add_skip("Q")` since generate → refusal message, `client.posts` empty.
  - post success → one channel message containing "Open umheys", `save_round` called with `pool_pairs`, DMs to pool members include an `umhey_leave` button.
  - empty new lists + pool of 2 → generate works.
  - `format_post([], "Week 2", pool_pairs=[("A","B")])` has no new-member section.
- [ ] **Step 2:** Run, Expected FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Full suite passes.
- [ ] **Step 5: Commit** — `"Umhey pool: generate and post with new-member round"`

### Task 5: UMA Jobs app

**Files:**
- Modify: `bot.py`, `handlers/internships.py`, `jobs.py`, `app.py`
- Create: `docs/jobs-app-manifest.yml`, `tests/test_jobs_app.py`

**Interfaces:**
- `bot.py` produces `jobs_app` and `JOBS_BOT_USER_ID`. If `JOBS_SLACK_BOT_TOKEN` is set, `jobs_app = App(token=...)` and its own `auth_test`; otherwise `jobs_app = app`, `JOBS_BOT_USER_ID = BOT_USER_ID`. `JOBS_SEPARATE = jobs_app is not app`.
- `handlers/internships.py`: all four listeners register on `jobs_app`. `is_internship_reply` checks against the id of the bot that received the message (`context["bot_user_id"]`), falling back to the module constants. Until `TRANSITION_UNTIL = date(2027, 2, 1)` and only when `JOBS_SEPARATE`, the reply and `unsubscribe` listeners also register on `app`.
- `jobs.py`: the digest sends with `jobs_app.client`. When `JOBS_SEPARATE` and a setting `jobs_moved_notice_sent` is unset, every digest that day starts with "Internship digests now come from UMA Jobs instead of UMABot.", then the setting is saved (in `umhey_settings`? no: new key in a tiny `bot_settings` table, or reuse `umhey_settings` with key `jobs_moved_notice_sent`; use `umhey_settings`, ruling: avoids a new table).
- `app.py`: when `JOBS_SEPARATE`, `SocketModeHandler(jobs_app, os.environ["JOBS_SLACK_APP_TOKEN"]).connect()` before the main `handler.start()`.
- Manifest: name "UMA Jobs", socket mode on, bot scopes `chat:write, im:write, im:history, im:read, users:read`, bot events `message.im`, App Home messages tab enabled.

- [ ] **Step 1:** Failing tests (import `bot` with env vars patched and `slack_bolt.App` stubbed): unset env → `jobs_app is app`; set env → different objects; `is_internship_reply` ignores a message whose `user` is that app's bot id.
- [ ] **Step 2:** Run, Expected FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Full suite passes; `python -c "import ast,sys; [ast.parse(open(f).read()) for f in ['app.py','bot.py','jobs.py']]"` prints nothing.
- [ ] **Step 5: Commit** — `"UMA Jobs: internship digest from a second Slack app"`

### Task 6: Help text, spec ruling, handoff notes

**Files:**
- Modify: `handlers/umhey.py` (HELP_TEXT), spec (trio stored as three pairs instead of `third_id`), `docs/jobs-app-setup.md` (new: Rohan's click-by-click steps to create the app from the manifest, install it, and run `fly secrets set` himself).

- [ ] **Step 1:** Test: `HELP_TEXT` contains `umhey invite`, `skip week`, `umhey pool`.
- [ ] **Step 2–4:** FAIL → update → suite passes.
- [ ] **Step 5: Commit** — `"Umhey pool + UMA Jobs: help and setup docs"`
