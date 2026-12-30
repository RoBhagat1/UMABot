"""Postgres access for umheys. Every function takes an open psycopg2 connection.

Only save_round commits; callers commit after other mutating calls.
"""

DEFAULT_COUNT = 1


def add_admin(conn, user_id, added_by):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO umhey_admins (user_id, added_by) VALUES (%s, %s) "
            "ON CONFLICT (user_id) DO NOTHING",
            (user_id, added_by),
        )


def remove_admin(conn, user_id):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM umhey_admins WHERE user_id = %s", (user_id,))
        return cur.rowcount > 0


def list_admins(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT user_id FROM umhey_admins ORDER BY added_at")
        return [row[0] for row in cur.fetchall()]


def set_members(conn, user_ids, role):
    with conn.cursor() as cur:
        for uid in user_ids:
            cur.execute(
                "INSERT INTO umhey_members (user_id, role) VALUES (%s, %s) "
                "ON CONFLICT (user_id) DO UPDATE SET role = EXCLUDED.role, "
            # weekly_count is a new member's count or a returning member's
            # max, so it resets when someone switches lists.
            "weekly_count = CASE WHEN umhey_members.role = EXCLUDED.role "
            "THEN umhey_members.weekly_count ELSE NULL END",
                (uid, role),
            )


def remove_member(conn, user_id):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM umhey_members WHERE user_id = %s", (user_id,))
        return cur.rowcount > 0


def get_setting(conn, key, default=None):
    with conn.cursor() as cur:
        cur.execute("SELECT value FROM umhey_settings WHERE key = %s", (key,))
        row = cur.fetchone()
        return row[0] if row else default


def set_setting(conn, key, value):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO umhey_settings (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, str(value)),
        )


def delete_setting(conn, key):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM umhey_settings WHERE key = %s", (key,))


def set_count(conn, user_id, n):
    """Per-member weekly number: a new member's count or a returning member's max.
    user_id None sets the default new-member count.

    Returns False if user_id is given but isn't a member.
    """
    if user_id is None:
        set_setting(conn, "default_count", n)
        return True
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE umhey_members SET weekly_count = %s WHERE user_id = %s",
            (n, user_id),
        )
        return cur.rowcount > 0


def add_pref(conn, new_id, old_id, kind):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO umhey_prefs (new_id, old_id, kind) VALUES (%s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (new_id, old_id, kind),
        )


def remove_pref(conn, new_id, old_id, kind):
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM umhey_prefs WHERE new_id = %s AND old_id = %s AND kind = %s",
            (new_id, old_id, kind),
        )
        return cur.rowcount > 0


def get_role(conn, user_id):
    with conn.cursor() as cur:
        cur.execute("SELECT role FROM umhey_members WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
        return row[0] if row else None


def load_state(conn):
    default_count = int(get_setting(conn, "default_count", DEFAULT_COUNT))
    raw_max = get_setting(conn, "default_max")
    default_max = int(raw_max) if raw_max else None
    with conn.cursor() as cur:
        cur.execute("SELECT user_id, role, weekly_count FROM umhey_members ORDER BY user_id")
        members = cur.fetchall()
        cur.execute("SELECT new_id, old_id, kind FROM umhey_prefs ORDER BY new_id, old_id")
        prefs = cur.fetchall()
        cur.execute("SELECT new_id, old_id, kind, COUNT(*) FROM umhey_pairings "
                    "GROUP BY new_id, old_id, kind")
        history = {}
        for n, o, kind, c in cur.fetchall():
            history[(n, o)] = history.get((n, o), 0) + c
            if kind == "pool":
                # Pool pairs are stored (smaller id, larger id); count them both
                # ways so new-member pairing sees them too.
                history[(o, n)] = history.get((o, n), 0) + c
    state = {
        "new_counts": {uid: (wc if wc is not None else default_count)
                       for uid, role, wc in members if role == "new"},
        "count_overrides": {uid: wc for uid, role, wc in members
                            if role == "new" and wc is not None},
        "old_ids": [uid for uid, role, _ in members if role == "old"],
        "max_overrides": {uid: wc for uid, role, wc in members
                          if role == "old" and wc is not None},
        "old_max": {uid: (wc if wc is not None else default_max)
                    for uid, role, wc in members
                    if role == "old" and (wc is not None or default_max is not None)},
        "default_max": default_max,
        "must_meet": [(n, o) for n, o, k in prefs if k == "meet"],
        "avoid": {(n, o) for n, o, k in prefs if k == "avoid"},
        "history": history,
        "channel_id": get_setting(conn, "channel_id"),
        "default_count": default_count,
    }
    state["pool"] = pool_members(conn)
    state["skips"] = skips(conn)
    return state


def save_round(conn, posted_by, pairs, label=None, pool_pairs=(), clear_skips=()):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO umhey_rounds (posted_by, label) VALUES (%s, %s) RETURNING id",
            (posted_by, label),
        )
        round_id = cur.fetchone()[0]
        for n, o in pairs:
            cur.execute(
                "INSERT INTO umhey_pairings (round_id, new_id, old_id) VALUES (%s, %s, %s)",
                (round_id, n, o),
            )
            cur.execute(
                "DELETE FROM umhey_prefs WHERE new_id = %s AND old_id = %s AND kind = 'meet'",
                (n, o),
            )
        for a, b in pool_pairs:
            cur.execute(
                "INSERT INTO umhey_pairings (round_id, new_id, old_id, kind) VALUES (%s, %s, %s, 'pool')",
                (round_id, a, b),
            )
        # A skip covers one round. Only clear the skips this round honored, so
        # a `skip week` sent while the post was going out still counts next time.
        if clear_skips:
            cur.execute("DELETE FROM umhey_skips WHERE user_id = ANY(%s)", (list(clear_skips),))
    conn.commit()
    return round_id


def latest_round(conn):
    """The most recently posted round with its pairs and which are done, or None."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, posted_at, reminded_at, label FROM umhey_rounds "
            "ORDER BY posted_at DESC, id DESC LIMIT 1"
        )
        row = cur.fetchone()
        if not row:
            return None
        round_id, posted_at, reminded_at, label = row
        cur.execute(
            "SELECT new_id, old_id, done_at FROM umhey_pairings WHERE round_id = %s",
            (round_id,),
        )
        rows = cur.fetchall()
    return {
        "id": round_id,
        "posted_at": posted_at,
        "reminded_at": reminded_at,
        "label": label or f"round {round_id}",
        "pairs": [(n, o) for n, o, _ in rows],
        "done": {(n, o) for n, o, d in rows if d is not None},
    }


def mark_done(conn, round_id, pairs):
    """Mark pairs done (only ones not already done); returns how many changed."""
    changed = 0
    with conn.cursor() as cur:
        for n, o in pairs:
            cur.execute(
                "UPDATE umhey_pairings SET done_at = NOW() "
                "WHERE round_id = %s AND new_id = %s AND old_id = %s AND done_at IS NULL",
                (round_id, n, o),
            )
            changed += cur.rowcount
    return changed


def mark_reminded(conn, round_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE umhey_rounds SET reminded_at = NOW() WHERE id = %s", (round_id,))


def mark_undone(conn, round_id, pairs):
    changed = 0
    with conn.cursor() as cur:
        for n, o in pairs:
            cur.execute(
                "UPDATE umhey_pairings SET done_at = NULL "
                "WHERE round_id = %s AND new_id = %s AND old_id = %s",
                (round_id, n, o),
            )
            changed += cur.rowcount
    return changed


def set_pool_status(conn, user_id, status):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO umhey_pool (user_id, status) VALUES (%s, %s) "
            "ON CONFLICT (user_id) DO UPDATE SET status = EXCLUDED.status, updated_at = NOW()",
            (user_id, status),
        )


def pool_members(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT user_id FROM umhey_pool WHERE status = 'in' ORDER BY updated_at")
        return [row[0] for row in cur.fetchall()]


def pool_answered(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT user_id FROM umhey_pool")
        return {row[0] for row in cur.fetchall()}


def add_skip(conn, user_id):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO umhey_skips (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,))
        return cur.rowcount > 0


def remove_skip(conn, user_id):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM umhey_skips WHERE user_id = %s", (user_id,))
        return cur.rowcount > 0


def skips(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT user_id FROM umhey_skips")
        return {row[0] for row in cur.fetchall()}
