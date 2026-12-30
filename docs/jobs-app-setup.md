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
