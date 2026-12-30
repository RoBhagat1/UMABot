# UMA Jobs v2: pick-your-own job alerts — Design

## Why

UMA Jobs (the internship digest) has 28 subscribers, almost all "marketing
intern". People don't know it exists, signing up is a chain of one-at-a-time
yes/no DMs, nobody can see or change their picks, and everyone gets a DM every
day even when there's nothing ("There weren't any new ... roles today").

Rohan will announce a revamped UMA Jobs at the start of next semester. Members
should be able to sign up in a few taps and say what they actually want, with
their own keywords (e.g. "legal", "brand", "social media"). UMA is a marketing
club, so most people want marketing and PM roles; keywords mainly narrow or
widen within that.

## Goals

1. **Easy sign-up:** a "Set up job alerts" button (in Rohan's announcement, in a
   DM, and on UMA Jobs' Home tab) opens a Slack form.
2. **Pick your own:** level (internships / new grad), fields (marketing, PM,
   design), your own keywords, and words to exclude.
3. **Less noise:** daily at noon, and only to people with at least one match.
4. **Clean reset at launch (Rohan, 12/30):** when Rohan runs `jobs launch`, the
   old category subscriptions stop being used; the 28 current subscribers are
   DMed to set up the new alerts. Only people who fill out the form get jobs.
5. **Everything stays changeable:** reopen the form any time, or turn alerts off.

## Non-goals

- New job sources. Same ~1,300 company boards (mostly tech/startups), which
  fits a marketing/PM club. Law-firm or bank boards are out of scope.
- Location preferences beyond today's US-only filter.
- A weekly option (Rohan chose daily-on-match-days only).
- Matching on job descriptions (titles and company names only).

## Anti-goals

- Deleting people's data. Old subscriptions stay in `internship_subscriptions`,
  unused. (The `job_listings` scratch table is the one thing cleared each day.)
- Messaging people who didn't ask: before launch nothing changes for members;
  after launch only form-fillers get digests. The announcement is posted only
  when Rohan runs the command himself.
- A digest wall: at most 20 jobs per DM, with "+N more" and a hint to narrow.

## Approaches (sign-up)

- **A. Slack form (modal), picked by Rohan 12/30.** Easiest for members; needs
  Interactivity and the Home tab turned on in the UMA Jobs app.
- B. Text commands (`jobs add legal`). No settings change; members must learn commands.
- C. Google Form + sheet. Another account to hand off; hard to see/edit picks.

## The form (Slack modal, "UMA Jobs alerts")

- **Level** (checkboxes, at least one): Internships, New grad roles.
- **Fields** (checkboxes, optional): Marketing, Product management, Design.
- **Your own keywords** (text, optional): comma-separated, e.g. `legal, brand,
  social media`. Up to 15 keywords, each up to 40 characters.
- **Exclude** (text, optional): comma-separated words; jobs with these are skipped.
- **Alerts** (radio): On / Paused.
- At least one field or keyword is required (otherwise nothing could match);
  the form shows an inline error.
- Opens pre-filled with the person's current picks.

After saving, UMA Jobs DMs a summary: "You're set! Daily alerts (only on days
with matches) for internships in marketing + `legal`, `brand`. In the last
24 hours that would have been N jobs." N comes from the latest daily fetch
(below); if there isn't one yet, it's left out.

## Where the button appears

- `jobs` (DM to UMA Jobs): replies with your current picks and an **Edit my
  alerts** button. (Slack only opens forms from button clicks, not plain DMs.)
- **Home tab** of UMA Jobs: current picks + the button, always there.
- Launch DM to the 28 and Rohan's channel announcement: **Set up job alerts**.
- Every digest ends with "Change your alerts: DM me `jobs`" instead of the old
  unsubscribe line. `jobs stop` pauses alerts; `internship unsubscribe` keeps
  working as a pause.

## Matching

A job is sent to a person if all of:
- its title matches one of their levels (existing intern / new-grad patterns),
- its title matches one of their fields (existing marketing/PM/design patterns)
  **or** one of their keywords (case-insensitive, whole word or phrase, in the
  title or company name),
- it matches none of their exclude words (title or company),
- it's new (never sent before), US, and posted in the last 24 hours — same as today.

## Fetching

Today the board fetchers drop any title that isn't one of the 6 categories.
v2 keeps every US intern/new-grad title from the last 24 hours (tagged with
its levels), so keywords like "legal" can match. Each run replaces the
contents of a small `job_listings` table with just that run's listings (title,
company, location, url, levels, fetched_at), used for the "last 24 hours"
count and `jobs preview`. Older rows are dropped each run (Rohan, 12/30), so
it only ever holds one day's listings.

## Commands

Anyone (DM to UMA Jobs): `jobs`, `jobs stop`, `jobs help`.

Rohan only:
- `jobs preview`: DMs Rohan what his own v2 digest would be from the latest
  fetched listings. Works before launch, for testing.
- `jobs launch`: shows a confirm button; on confirm, switches the daily digest
  to v2 and DMs each current subscriber (status 'subscribed' in the old table)
  a "UMA Jobs changed: set up your alerts to keep getting jobs" message with
  the button. Runs once; a second run says it's already launched.
- `jobs announce #channel`: first replies with a preview of the announcement;
  `jobs announce #channel confirm` posts it with the button. UMA Jobs must be
  invited to that channel first. Draft copy (Rohan edits before launch):
  > :briefcase: *UMA Jobs is back, and it's yours to customize.* Every day at
  > noon, get new internships and new-grad roles that match what *you* want:
  > marketing, PM, design, or your own keywords (legal, brand, sports...).
  > Only on days with matches. Tap below to set it up in 30 seconds.
- `internship ask` / `internship announce` are retired after launch (they reply
  "Use `jobs` now").

## Before launch

Nothing changes for members. The old digest keeps running. Rohan can fill out
the form himself and run `jobs preview` to test.

## Data

- New table `job_prefs(user_id PK, levels TEXT[], fields TEXT[], keywords
  TEXT[], excludes TEXT[], active BOOLEAN, updated_at TIMESTAMPTZ)`.
- New table `job_listings(listing_id PK, title, company, location, url,
  levels TEXT[], fetched_at)`.
- Setting `jobs_v2_launched` (in `umhey_settings`, as the moved notice does).
- `internship_subscriptions` is untouched.

## Slack setup (Rohan, about 1 minute)

In the UMA Jobs app settings: turn on **Interactivity** (Socket Mode needs no
URL), turn on the **Home tab**, and add the `app_home_opened` event. Or paste
an updated manifest from the repo. Reinstall if Slack asks.

## Left to the builder

- Exact form layout and Home tab layout.
- Digest wording beyond the rules above.
