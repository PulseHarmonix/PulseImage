import sqlite3
import os

DB_FILE = "pulseimage.db"


def get_db() -> sqlite3.Connection:
    """Return a new SQLite connection to the pulseimage database."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create all required tables if they do not exist."""
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS generations (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL DEFAULT 'image',
            prompt TEXT DEFAULT '',
            filename TEXT NOT NULL DEFAULT '',
            width INTEGER DEFAULT 0,
            height INTEGER DEFAULT 0,
            aspect_ratio TEXT DEFAULT '3:2',
            duration REAL,
            parent_id TEXT,
            favorite INTEGER DEFAULT 0,
            character INTEGER DEFAULT 0,
            voice INTEGER DEFAULT 0,
            ident INTEGER DEFAULT 0,
            transmission INTEGER DEFAULT 0,
            metadata TEXT DEFAULT '{}',
            thumbnail BLOB,
            created TEXT,
            last_updated TEXT
        );
        CREATE TABLE IF NOT EXISTS music_generator_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            asset_id TEXT DEFAULT '',
            title TEXT DEFAULT '',
            style TEXT DEFAULT '',
            lyrics TEXT DEFAULT '',
            instrumental INTEGER DEFAULT 0,
            planning TEXT DEFAULT 'full',
            max_duration INTEGER DEFAULT 300,
            acoustic_steps INTEGER DEFAULT 32,
            max_score_tokens INTEGER DEFAULT 8192,
            seed INTEGER DEFAULT 0,
            temperature REAL DEFAULT 1.0,
            top_p REAL DEFAULT 0.95,
            top_k INTEGER DEFAULT 100,
            repetition_penalty REAL DEFAULT 1.2,
            guidance REAL DEFAULT 1.0,
            abc_temperature REAL DEFAULT 0.7,
            abc_top_p REAL DEFAULT 0.9,
            abc_top_k INTEGER DEFAULT 30,
            abc_repetition_penalty REAL DEFAULT 1.005,
            abc_penalty_window INTEGER DEFAULT 100,
            tile_frames INTEGER DEFAULT 1024,
            download_missing INTEGER DEFAULT 1,
            updated_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS music_projects (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT 'Untitled Music Video',
            settings TEXT DEFAULT '{}',
            audio TEXT DEFAULT '{}',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS music_slots (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            slot_number INTEGER NOT NULL,
            name TEXT DEFAULT '',
            image TEXT DEFAULT '{}',
            images TEXT DEFAULT '[]',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS music_segments (
            id TEXT PRIMARY KEY,
            slot_id TEXT NOT NULL,
            start_time REAL DEFAULT 0,
            end_time REAL DEFAULT 0,
            prompt TEXT DEFAULT '',
            status TEXT DEFAULT 'draft',
            video_asset_id TEXT,
            video_filename TEXT,
            follow_on INTEGER DEFAULT 0,
            follow_on_video INTEGER DEFAULT 0,
            error TEXT DEFAULT '',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS story_projects (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT 'Untitled Story',
            premise TEXT DEFAULT '',
            settings TEXT DEFAULT '{}',
            plan TEXT DEFAULT '{}',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS story_cast (
            story_id TEXT NOT NULL,
            character_asset_id TEXT NOT NULL,
            role_name TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            PRIMARY KEY (story_id, character_asset_id)
        );
        CREATE TABLE IF NOT EXISTS story_scenes (
            id TEXT PRIMARY KEY,
            story_id TEXT NOT NULL,
            scene_number INTEGER NOT NULL,
            title TEXT DEFAULT '',
            synopsis TEXT DEFAULT '',
            location TEXT DEFAULT '',
            time_of_day TEXT DEFAULT '',
            mood TEXT DEFAULT '',
            anchor_image_id TEXT,
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS story_shots (
            id TEXT PRIMARY KEY,
            scene_id TEXT NOT NULL,
            shot_number INTEGER NOT NULL,
            duration REAL DEFAULT 6,
            action TEXT DEFAULT '',
            camera TEXT DEFAULT '',
            image_prompt TEXT DEFAULT '',
            video_prompt TEXT DEFAULT '',
            character_asset_ids TEXT DEFAULT '[]',
            continuity_mode TEXT DEFAULT 'same_scene_frame',
            parent_shot_id TEXT,
            status TEXT DEFAULT 'draft',
            selected_image_id TEXT,
            candidate_image_ids TEXT DEFAULT '[]',
            video_asset_id TEXT,
            error TEXT DEFAULT '',
            settings TEXT DEFAULT '{}',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS story_scene_assets (
            id TEXT PRIMARY KEY,
            scene_id TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            role TEXT DEFAULT 'background',
            label TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_story_cast_story
            ON story_cast(story_id);
        CREATE INDEX IF NOT EXISTS idx_story_scenes_story
            ON story_scenes(story_id, scene_number);
        CREATE INDEX IF NOT EXISTS idx_story_shots_scene
            ON story_shots(scene_id, shot_number);
        CREATE INDEX IF NOT EXISTS idx_story_shots_video
            ON story_shots(video_asset_id);
        CREATE INDEX IF NOT EXISTS idx_story_scene_assets_scene
            ON story_scene_assets(scene_id);
        CREATE INDEX IF NOT EXISTS idx_story_scene_assets_asset
            ON story_scene_assets(asset_id);
        CREATE TABLE IF NOT EXISTS tv_shows (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT 'Untitled TV Show',
            role TEXT DEFAULT 'normal',
            settings TEXT DEFAULT '{}',
            revision INTEGER DEFAULT 0,
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS tv_show_items (
            id TEXT PRIMARY KEY,
            show_id TEXT NOT NULL,
            item_number INTEGER NOT NULL,
            asset_id TEXT,
            filename TEXT DEFAULT '',
            duration REAL DEFAULT 0,
            start_caption TEXT DEFAULT '',
            end_caption TEXT DEFAULT '',
            start_subcaption TEXT DEFAULT '',
            end_subcaption TEXT DEFAULT '',
            created TEXT DEFAULT (datetime('now')),
            last_updated TEXT DEFAULT (datetime('now')),
            UNIQUE(show_id, item_number)
        );
        CREATE INDEX IF NOT EXISTS idx_tv_show_items_show
            ON tv_show_items(show_id, item_number);
        CREATE INDEX IF NOT EXISTS idx_tv_show_items_asset
            ON tv_show_items(asset_id);
        CREATE TABLE IF NOT EXISTS tv_channel_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            mode TEXT DEFAULT 'off_air',
            active_show_id TEXT DEFAULT '',
            active_item_id TEXT DEFAULT '',
            active_item_number INTEGER DEFAULT 0,
            active_anchor_at REAL DEFAULT 0,
            active_anchor_offset REAL DEFAULT 0,
            resume_show_id TEXT DEFAULT '',
            resume_item_id TEXT DEFAULT '',
            resume_item_number INTEGER DEFAULT 0,
            resume_offset REAL DEFAULT 0,
            resume_valid INTEGER DEFAULT 0,
            version INTEGER DEFAULT 0,
            hls_session_id TEXT DEFAULT '',
            hls_item_id TEXT DEFAULT '',
            hls_mode TEXT DEFAULT '',
            hls_url TEXT DEFAULT '',
            hls_started_at REAL DEFAULT 0,
            updated_at TEXT DEFAULT (datetime('now'))
        );
    """)
    # Rename old default slot labels; no-ops once applied.
    conn.execute("UPDATE music_slots SET name = 'Group' WHERE name = 'Character 5'")
    conn.execute("UPDATE music_slots SET name = 'Piano' WHERE name = 'Character 6'")
    # Add the character flag to older databases.
    gen_cols = [r[1] for r in conn.execute("PRAGMA table_info(generations)").fetchall()]
    if "character" not in gen_cols:
        conn.execute("ALTER TABLE generations ADD COLUMN character INTEGER DEFAULT 0")
    if "voice" not in gen_cols:
        conn.execute("ALTER TABLE generations ADD COLUMN voice INTEGER DEFAULT 0")
    if "ident" not in gen_cols:
        conn.execute("ALTER TABLE generations ADD COLUMN ident INTEGER DEFAULT 0")
    if "transmission" not in gen_cols:
        conn.execute("ALTER TABLE generations ADD COLUMN transmission INTEGER DEFAULT 0")
    seg_cols = [r[1] for r in conn.execute("PRAGMA table_info(music_segments)").fetchall()]
    if "follow_on" not in seg_cols:
        conn.execute("ALTER TABLE music_segments ADD COLUMN follow_on INTEGER DEFAULT 0")
    if "follow_on_video" not in seg_cols:
        conn.execute("ALTER TABLE music_segments ADD COLUMN follow_on_video INTEGER DEFAULT 0")
    slot_cols = [r[1] for r in conn.execute("PRAGMA table_info(music_slots)").fetchall()]
    if "images" not in slot_cols:
        conn.execute("ALTER TABLE music_slots ADD COLUMN images TEXT DEFAULT '[]'")
    scene_cols = [r[1] for r in conn.execute("PRAGMA table_info(story_scenes)").fetchall()]
    scene_columns = {
        "props": "TEXT DEFAULT ''",
        "lighting": "TEXT DEFAULT ''",
        "weather": "TEXT DEFAULT ''",
        "palette": "TEXT DEFAULT ''",
        "negative_prompt": "TEXT DEFAULT ''",
        "anchor_frames": "TEXT DEFAULT '[]'",
        "anchor_source_video": "TEXT DEFAULT ''",
        "anchor_cache_key": "TEXT DEFAULT ''",
        "anchor_frame_index": "INTEGER",
    }
    for column, definition in scene_columns.items():
        if column not in scene_cols:
            conn.execute(f"ALTER TABLE story_scenes ADD COLUMN {column} {definition}")
    item_cols = [r[1] for r in conn.execute("PRAGMA table_info(tv_show_items)").fetchall()]
    if "start_subcaption" not in item_cols:
        conn.execute("ALTER TABLE tv_show_items ADD COLUMN start_subcaption TEXT DEFAULT ''")
    if "end_subcaption" not in item_cols:
        conn.execute("ALTER TABLE tv_show_items ADD COLUMN end_subcaption TEXT DEFAULT ''")
    show_cols = [r[1] for r in conn.execute("PRAGMA table_info(tv_shows)").fetchall()]
    if "role" not in show_cols:
        conn.execute("ALTER TABLE tv_shows ADD COLUMN role TEXT DEFAULT 'normal'")
    channel_cols = [
        r[1] for r in conn.execute("PRAGMA table_info(tv_channel_state)").fetchall()
    ]
    channel_columns = {
        "hls_session_id": "TEXT DEFAULT ''",
        "hls_item_id": "TEXT DEFAULT ''",
        "hls_mode": "TEXT DEFAULT ''",
        "hls_url": "TEXT DEFAULT ''",
        "hls_started_at": "REAL DEFAULT 0",
    }
    for column, definition in channel_columns.items():
        if column not in channel_cols:
            conn.execute(
                f"ALTER TABLE tv_channel_state ADD COLUMN {column} {definition}"
            )
    conn.execute("INSERT OR IGNORE INTO tv_channel_state (id) VALUES (1)")
    conn.commit()
    conn.close()
