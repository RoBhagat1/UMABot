import os
import psycopg2


def setup_database():
    spots_table_command = """
    CREATE TABLE IF NOT EXISTS spots (
        id SERIAL PRIMARY KEY,
        spotter_id TEXT NOT NULL,
        spotted_id TEXT NOT NULL,
        channel_id TEXT NOT NULL,
        message_ts TEXT NOT NULL,
        image_url TEXT NOT NULL,
        spotter_points INTEGER NOT NULL DEFAULT 1,
        caught_points INTEGER NOT NULL DEFAULT 1,
        season_id TEXT NOT NULL,
        is_valid BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (message_ts, spotted_id)
    );
    """
    assassin_players_table_command = """
    CREATE TABLE IF NOT EXISTS assassin_players (
        id SERIAL PRIMARY KEY,
        channel_id TEXT NOT NULL,
        player_id TEXT NOT NULL,
        target_id TEXT NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        kill_count INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    assassin_eliminations_table_command = """
    CREATE TABLE IF NOT EXISTS assassin_eliminations (
        id SERIAL PRIMARY KEY,
        channel_id TEXT NOT NULL,
        killer_id TEXT NOT NULL,
        victim_id TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    channel_seasons_table_command = """
    CREATE TABLE IF NOT EXISTS channel_seasons (
        id SERIAL PRIMARY KEY,
        channel_id TEXT NOT NULL,
        season_start TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    birthdays_table_command = """
    CREATE TABLE IF NOT EXISTS birthdays (
        user_id TEXT PRIMARY KEY,
        birth_month INTEGER NOT NULL,
        birth_day INTEGER NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    internship_subscriptions_table_command = """
    CREATE TABLE IF NOT EXISTS internship_subscriptions (
        user_id TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('subscribed', 'declined')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (user_id, category)
    );
    """
    internship_ask_pending_table_command = """
    CREATE TABLE IF NOT EXISTS internship_ask_pending (
        user_id TEXT PRIMARY KEY,
        pending_category TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    sent_internship_listings_table_command = """
    CREATE TABLE IF NOT EXISTS sent_internship_listings (
        listing_id TEXT PRIMARY KEY,
        sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    umhey_tables_commands = [
        """CREATE TABLE IF NOT EXISTS umhey_admins (
            user_id TEXT PRIMARY KEY,
            added_by TEXT NOT NULL,
            added_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );""",
        """CREATE TABLE IF NOT EXISTS umhey_members (
            user_id TEXT PRIMARY KEY,
            role TEXT NOT NULL CHECK (role IN ('new', 'old')),
            weekly_count INTEGER
        );""",
        """CREATE TABLE IF NOT EXISTS umhey_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );""",
        """CREATE TABLE IF NOT EXISTS umhey_prefs (
            new_id TEXT NOT NULL,
            old_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('meet', 'avoid')),
            PRIMARY KEY (new_id, old_id, kind)
        );""",
        """CREATE TABLE IF NOT EXISTS umhey_rounds (
            id SERIAL PRIMARY KEY,
            posted_by TEXT NOT NULL,
            posted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );""",
        """CREATE TABLE IF NOT EXISTS umhey_pairings (
            round_id INTEGER NOT NULL REFERENCES umhey_rounds(id),
            new_id TEXT NOT NULL,
            old_id TEXT NOT NULL
        );""",
        "ALTER TABLE umhey_pairings ADD COLUMN IF NOT EXISTS done_at TIMESTAMPTZ;",
        "ALTER TABLE umhey_rounds ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMPTZ;",
        "ALTER TABLE umhey_rounds ADD COLUMN IF NOT EXISTS label TEXT;",
        "ALTER TABLE umhey_pairings ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'new';",
        """CREATE TABLE IF NOT EXISTS umhey_pool (
            user_id TEXT PRIMARY KEY,
            status TEXT NOT NULL CHECK (status IN ('in', 'out', 'declined')),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );""",
        """CREATE TABLE IF NOT EXISTS umhey_skips (
            user_id TEXT PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );""",
        """CREATE TABLE IF NOT EXISTS job_prefs (
            user_id TEXT PRIMARY KEY,
            levels TEXT[] NOT NULL,
            fields TEXT[] NOT NULL,
            keywords TEXT[] NOT NULL,
            excludes TEXT[] NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );""",
        """CREATE TABLE IF NOT EXISTS job_listings (
            listing_id TEXT PRIMARY KEY,
            title TEXT,
            company TEXT,
            location TEXT,
            redirect_url TEXT,
            levels TEXT[],
            categories TEXT[],
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );""",
    ]
    conn = None
    cur = None
    try:
        db_url = os.environ.get("DATABASE_URL")
        if not db_url:
            print("🔴 DATABASE_URL is not set. Please check your .env file.")
            return
        conn = psycopg2.connect(db_url)
        cur = conn.cursor()
        cur.execute(spots_table_command)
        cur.execute(assassin_players_table_command)
        cur.execute(assassin_eliminations_table_command)
        cur.execute(channel_seasons_table_command)
        cur.execute(birthdays_table_command)
        cur.execute(internship_subscriptions_table_command)
        cur.execute(internship_ask_pending_table_command)
        cur.execute(sent_internship_listings_table_command)
        for command in umhey_tables_commands:
            cur.execute(command)
        conn.commit()
        print("✅ All database tables are ready.")
    except (Exception, psycopg2.DatabaseError) as error:
        print(f"🔴 Error while connecting to PostgreSQL: {error}")
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()
