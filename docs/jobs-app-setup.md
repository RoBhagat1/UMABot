# Setting up UMA Jobs (Rohan does these steps)

UMA Jobs sends the internship digests so UMABot's DMs stay for umheys and games.
It runs inside the same UMABot process on Fly: no extra machine, no extra cost.
Until both tokens below are set, digests keep coming from UMABot.

1. Go to https://api.slack.com/apps -> **Create New App** -> **From a manifest**.
2. Pick the UMA workspace. Paste `docs/jobs-app-manifest.yml`. Create.
3. **Basic Information -> App-Level Tokens -> Generate Token and Scopes**.
   Name it `socket`, add scope `connections:write`, Generate. This is the
   `xapp-...` token.
4. **Install App -> Install to Workspace**, Allow. Copy the
   **Bot User OAuth Token** (`xoxb-...`).
5. (Optional) **Basic Information -> Display Information**: add an icon.
6. In your terminal, run this yourself (don't paste the tokens into chat):

   ```
   fly secrets set -a umabot-uma-berkeley JOBS_SLACK_BOT_TOKEN=xoxb-... JOBS_SLACK_APP_TOKEN=xapp-...
   ```

   Setting secrets restarts the bot. The log should show "💼 UMA Jobs is connected."
7. The next noon digest comes from UMA Jobs, with one line saying it moved.
   Until Feb 1, 2027, UMABot still answers `internship unsubscribe` and yes/no
   replies in the old DM threads.

After this, DM `internship ask` and `internship announce` to **UMA Jobs**, not
UMABot. (If you DM them to UMABot, it replies telling you to use UMA Jobs.)

To undo: `fly secrets unset -a umabot-uma-berkeley JOBS_SLACK_BOT_TOKEN JOBS_SLACK_APP_TOKEN`
and digests go back to UMABot.

## v2: pick-your-own job alerts

Nothing changes for members until you run `jobs launch`.

1. In the UMA Jobs app settings (https://api.slack.com/apps), either:
   - turn on **Interactivity** (Socket Mode needs no URL), turn on the **Home
     tab** under **App Home**, and add the `app_home_opened` bot event under
     **Event Subscriptions**; or
   - open **App Manifest** and paste `docs/jobs-app-manifest.yml`.

   Save, and reinstall if Slack asks.
2. Test it: DM `jobs` to UMA Jobs, fill out the form, then DM `jobs preview`.
   The preview uses the latest daily fetch, so it shows no matches before the
   first noon run of the new code.
3. DM `jobs launch` and click **Launch**. This switches the daily digest to the
   new alerts and DMs current subscribers to set theirs up. It only runs once,
   and `internship ask` / `internship announce` are retired afterwards.
4. `/invite @UMA Jobs` to the channel, DM `jobs announce #channel` to preview,
   then `jobs announce #channel confirm` to post.
