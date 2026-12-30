"""Workspace member listing shared by features that DM everyone."""


def all_workspace_user_ids(client):
    """Real people in the workspace: no bots, no deactivated accounts, no Slackbot."""
    members = []
    cursor = None
    while True:
        response = client.users_list(cursor=cursor, limit=200)
        members.extend(response["members"])
        cursor = response.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    return [m["id"] for m in members
            if not m.get("is_bot") and not m.get("deleted") and m["id"] != "USLACKBOT"]
