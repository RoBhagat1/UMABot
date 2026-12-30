# Open umhey pool + separate Jobs app — Design

## Why

Last semester's new member class didn't get to meet many people. Rohan wants
everyone in UMA to have chances to meet each other and to build club
integration, inside UMABot (no Donut, one codebase).

UMABot also DMs every internship subscriber every day, which buries anything
else UMABot sends (like an umhey invite) and trains people to mute it.

## Goals

1. **Jobs app (option A, Rohan picked 12/30).** The internship digest and its
   commands move to a second Slack app ("UMA Jobs") that runs from the same
   code, the same Fly machine and the same database. UMABot's DMs are left for
   umheys and games. No extra Fly cost.
2. **Open umhey pool.** A coordinator triggers an invite. UMABot DMs every
   workspace member a Join button. Everyone who joins gets one partner a week,
   anyone ↔ anyone.
3. **Same weekly rhythm.** Pool pairings go out together with the coordinator's
   weekly new-member umheys (Rohan, 12/30): `umhey generate` previews both,
   `umhey post` posts both. No separate schedule.

## Non-goals

- Interest matching, profiles, points or leaderboards (Donut features).
- Calendar or Zoom scheduling.
- A paid tool of any kind.

## Anti-goals

- Spamming people: the invite goes out once per person per `invite` run, and
  only to people who haven't answered yet.
- Repeat pairs while unmet people remain.
- Pairing someone who left the pool.
- A deploy that breaks the digest: if the Jobs app's tokens are missing, the
  digest keeps sending from UMABot as it does today.

## Approaches considered (for the job DMs)

- **A. Second Slack app, same code and machine (picked).** One repo and one
  deploy, $0 more. Needs a free app slot in the workspace (free Slack caps
  workspaces at 10 apps).
- B. Post the digest to an #internships channel. Not personal anymore.
- C. A separate bot with its own Fly app. More cost, more to hand off.

## Part 1: UMA Jobs app

- Rohan creates the app in Slack from a manifest in the repo
  (`docs/jobs-app-manifest.yml`: Socket Mode on; bot scopes chat:write,
  im:write, im:history, users:read; DM message events). He installs it, then
  runs `fly secrets set JOBS_SLACK_BOT_TOKEN=... JOBS_SLACK_APP_TOKEN=...`
  himself. The tokens never go through chat.
- `app.py` starts a second Bolt app with its own Socket Mode connection in the
  same process when both env vars are set.
- These move to the Jobs app: the daily digest, `internship ask` and the
  category replies, `internship announce`, and `unsubscribe`.
- With the env vars unset, everything stays on UMABot (today's behavior).
- **Transition:** for 30 days UMABot still answers `unsubscribe` and category
  replies, so old DM threads keep working. The first digest from UMA Jobs
  opens with one line: "Internship digests now come from UMA Jobs instead of
  UMABot."

## Part 2: Open pool

### Commands (Rohan or a coordinator, by DM to UMABot)
- `umhey invite`: DMs every real workspace member (no bots, no deactivated
  accounts) who isn't in the pool and hasn't said no. The DM has **Join
  umheys** and **No thanks** buttons. It replies with how many were sent.
- `umhey pool`: how many joined, and who.
- `umhey pool remove @a`: takes someone out.

### Member side
- **Join** puts you in the pool. The message changes to "You're in. You'll
  get your first partner when the next umheys go out."
- **No thanks** is remembered, so later invites skip you. You can still DM
  `umhey join`.
- `umhey join` / `umhey leave`. Every weekly pairing DM includes a **Leave
  umheys** button.

### Keeping umheys to a minimum (Rohan, 12/30)
- Nobody does more umheys than needed. Anyone who already has a new-member
  umhey that week sits out the pool that week. Only pool members with zero
  new-member umheys get a pool partner.
- The existing `umhey max` limits still apply to new-member rounds as before.

### Skipping a week (Rohan, 12/30)
- Anyone can DM UMABot `skip week` (or `umhey skip`). They are left out of the
  next round entirely: no pool partner, and no new-member umheys if they're on
  those lists. The bot confirms: "You're skipping next week's umheys."
- `unskip` undoes it before the round is posted.
- A skip covers one round. The next round includes them again.
- If someone skips after `generate` but before `post`, `post` stops and asks
  the coordinator to run `generate` again. It doesn't post a pair with someone
  who skipped.
- `umhey status` lists who is skipping.

### Pairing (each `generate`)
- Everyone eligible in the pool (joined, not skipping, no new-member umhey
  this week) is paired once.
- Pairs that have never met come first. Meetings count from all umhey
  history, new-member rounds included.
- Never pair two people who are already paired in this week's new-member
  umheys. Never pair people on the avoid list.
- Ties are broken randomly. With an odd count, one group of three.
- Fewer than 2 in the pool: no pool pairings, and the preview says so.

### Posting
- The `generate` preview shows the new-member pairs, then "Open umheys" pairs.
  `post` posts both in the umhey channel (one message, two sections) and DMs
  everyone their partner. Re-running `generate` re-rolls both.
- Pool pairs are saved in `umhey_pairings` with `kind = 'pool'`. Photo
  check-ins, Wednesday reminders and `umhey done` work for them as they do
  today.

## Data

- New table `umhey_pool(user_id PK, status 'in'|'out'|'declined', updated_at)`.
- New table `umhey_skips(user_id PK, created_at)`, cleared for each person when a round is posted.
- `umhey_pairings` gets `kind TEXT DEFAULT 'new'`. Existing rows stay as
  new-member pairs. A group of three is stored as its three pairs (changed
  from a `third_id` column during planning), so check-ins, reminders and
  `done` work for it with no new code.

## Left to the builder

- Exact message wording, button layout, and how a group of three shows in the
  post and the DMs.
- Rate-limiting the invite DMs (Slack allows about 1 message per second per
  channel; the invite sleeps between DMs).
