import os
from dotenv import load_dotenv
from slack_bolt import App

load_dotenv()

app = App(token=os.environ.get("SLACK_BOT_TOKEN"))
BOT_USER_ID = app.client.auth_test()["user_id"]

# Internship digests run on a second Slack app ("UMA Jobs") when both of its
# tokens are set, so UMABot's DMs stay for umheys and games. Without them,
# everything runs on UMABot as before.
jobs_app = app
JOBS_BOT_USER_ID = BOT_USER_ID
if os.environ.get("JOBS_SLACK_BOT_TOKEN") and os.environ.get("JOBS_SLACK_APP_TOKEN"):
    try:
        jobs_app = App(token=os.environ["JOBS_SLACK_BOT_TOKEN"])
        JOBS_BOT_USER_ID = jobs_app.client.auth_test()["user_id"]
    except Exception as e:
        # A bad UMA Jobs token must not take UMABot down with it.
        print(f"🔴 UMA Jobs token rejected ({e}); internship digests stay on UMABot.")
        jobs_app = app
        JOBS_BOT_USER_ID = BOT_USER_ID
JOBS_SEPARATE = jobs_app is not app
