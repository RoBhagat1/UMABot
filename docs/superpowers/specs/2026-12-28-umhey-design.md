# Umheys (coffee chats) — Design

## Purpose

UMA pairs new members with returning members for 1:1 coffee chats called
"umheys". Right now this is done by hand. UMABot should let a designated
coordinator load the member lists and preferences, then generate a fresh
set of pairings each week (on demand) and post them in the umhey channel.

Why: help new members get to know returning members quickly, without the
coordinator building pairings by hand every week.

## Goals

- Rohan can grant/revoke umhey coordinator permission to specific people.
- A coordinator can DM the bot a list of new members and a list of returning members.
- Each new member gets a configurable number of umheys per week
  (a default for everyone, overridable per person, e.g. 2 for one, 1 for others).
- A coordinator can add preferences: "X should meet Y" (one-time must-pair)
  and "X should not be paired with Y" (permanent avoid).
- A coordinator manually triggers each week's pairings; the bot posts them in the umhey channel.
- Pairings change every week.

## Non-goals (for now)

- Interest tags / automatic matching by interest (option B — maybe later).
- Automatic weekly scheduling (it's manual on purpose).
- Tracking whether umheys actually happened.
- New-member-to-new-member pairings.

## Anti-goals

- Posting pairings nobody reviewed: the coordinator always sees a preview first.
- Overloading a few returning members while others get none.
- Anyone besides Rohan and coordinators changing lists or posting.

## Approach

New module `handlers/umhey.py` in the existing bot, with new tables in
the existing Postgres and the same DM regex-command pattern as the other
features. A separate bot or a Google Sheet backend were ruled out: more
accounts and more to hand off before Rohan graduates.

## Commands (all by DM to UMABot)

Rohan only:
- `umhey admin add @person` / `umhey admin remove @person` / `umhey admins`

Rohan or a coordinator:
- `umhey new @a @b @c` adds new members (repeatable; adds to the list)
- `umhey old @d @e @f` adds returning members
- `umhey remove @a` removes someone from either list (history is kept)
- `umhey count 2` sets the default umheys per new member per week
- `umhey count @a 1` sets one new member's override
- `umhey meet @a @d` one-time must-pair for the next round
- `umhey avoid @a @d` never pair these two; `umhey unavoid @a @d`
- `umhey channel #umhey` sets where pairings are posted
- `umhey status` shows the lists, counts, pending must-meets, avoids, and channel
- `umhey generate` builds this week's pairings and DMs a preview to the coordinator
- `umhey post` posts the last preview to the umhey channel and saves it to history
- `umhey help`

Members are given as Slack @mentions, so the bot stores real user IDs.

## Pairing rules

For each round:
1. Must-meet pairs go in first (if both people are still on the lists and
   the pair isn't in the avoid list). Each one counts toward that new
   member's weekly number.
2. Fill each new member up to their count with returning members, in random
   order, choosing at each step from the returning members who
   - aren't already paired with that new member this round,
   - aren't on an avoid list with them,
   - have met that new member the fewest times before (so there are no repeats
     until they've met everyone),
   - and, among those, have the fewest umheys so far this round (spreads the load).
   Ties are broken randomly, so each week's pairings are different.
3. If a new member can't get their full count (too few eligible returning
   members), the preview says so; the post still goes ahead with what fits.

Must-meets are used up only when `umhey post` runs, not on generate.
Running `generate` again re-rolls the preview.

## Channel post format

> :coffee: *Umheys for the week of Jan 5*
> • @newA ↔ @oldD
> • @newA ↔ @oldE
> • @newB ↔ @oldF
> Reach out and grab a coffee this week!

The bot must be invited to the umhey channel; if posting fails,
it tells the coordinator so.

## Data (new tables)

- `umhey_admins(user_id PK, added_by, added_at)`
- `umhey_members(user_id PK, role 'new'|'old', weekly_count INT NULL)`, where NULL means use the default
- `umhey_settings(key PK, value)`, holding default_count (default 1) and channel_id
- `umhey_prefs(new_id, old_id, kind 'meet'|'avoid', PK(new_id, old_id, kind))`
- `umhey_rounds(id SERIAL, posted_at, posted_by)` and
  `umhey_pairings(round_id, new_id, old_id)`, which is the history used to avoid repeats
- The preview lives in memory until it's posted. A restart, which the bot does
  every 4 hours, means running `generate` again.

## Left to the builder

- Exact wording of bot replies.
- Splitting the pairing algorithm into a pure function (`make_pairings`) so it
  can be unit-tested without Slack or a database.

## Calls I made (Rohan can override)

- Preview-then-post, instead of posting straight away.
- Must-meets are one-time; avoids are permanent.
- Default count is 1.
- Rohan is always an admin, and is the only one who can add or remove coordinators.
- Only new↔returning pairings.
- Anyone can be on only one list at a time (adding someone to `old` moves them out of `new`).

---

## Addendum (2026-12-28): week numbers, check-ins, Wednesday reminders

Approved by Rohan in conversation.

- **Wording:** umheys are "hang out", not coffee, everywhere (posts, DMs, help, reminders).
- **Week numbers:** `umhey week N` sets the label ("Week N"), and each successful post advances it.
- **Photo check-in:** in the configured umhey channel, a message with a file that @mentions someone the poster
  was paired with in the latest round marks that pair done and gets a ✅ reaction. One photo can complete
  several pairs. The poster must be in the pair. Captions that start with "umhey" still count. Captions with
  the word "spot" are taken by the spot listener first (known limitation).
- **Reminder:** Wednesdays at 12:00 PT. For the latest round, if it was posted at least 2 days earlier and
  has not been reminded yet, DM both people in every unfinished pair. Rohan and the coordinators get a summary
  of done (✅) and not done (❌). It runs at most once per round.
- **`umhey progress`:** coordinators can see the same done/not-done list at any time.
- **Data:** `umhey_pairings.done_at`, `umhey_rounds.reminded_at`, and `umhey_rounds.label`
  (all added with `ADD COLUMN IF NOT EXISTS`).
- **Risk:** reading a private channel needs the `message.groups` event and `groups:history`. Check this in #umabot-test.
