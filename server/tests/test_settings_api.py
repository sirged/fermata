import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from fermata import db
from fermata.routes import settings as settings_routes


# Tests compare against SETTINGS_DEFAULTS so a new preference doesn't break
# them; the defaults themselves are pinned once, below.
def defaults(**overrides) -> dict:
    return {**settings_routes.SETTINGS_DEFAULTS, **overrides}


def test_the_defaults_are_what_a_fresh_install_behaves_as():
    """What an install with nothing stored acts on."""
    assert settings_routes.SETTINGS_DEFAULTS == {
        "staff_theme": "parchment",
        "week_starts_on": "monday",
        "app_theme": "practice",
    }
    for key, value in settings_routes.SETTINGS_DEFAULTS.items():
        choices = settings_routes.SETTINGS_CHOICES.get(key)
        assert choices is None or value in choices, f"{key}'s default is not one of its choices"


def test_defaults_when_nothing_is_stored(app_env):
    assert settings_routes.get_settings() == defaults()


def test_write_then_read_back(app_env):
    written = settings_routes.put_settings({"staff_theme": "noir"})
    assert written == defaults(staff_theme="noir")
    assert settings_routes.get_settings() == defaults(staff_theme="noir")


def test_write_is_an_upsert_not_a_duplicate_row(app_env):
    settings_routes.put_settings({"staff_theme": "noir"})
    settings_routes.put_settings({"staff_theme": "print"})
    conn = db.connect()
    rows = conn.execute(
        "SELECT value FROM settings WHERE key = 'staff_theme'"
    ).fetchall()
    assert [r["value"] for r in rows] == ["print"]


def test_unknown_key_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        settings_routes.put_settings({"favorite_color": "brass"})
    assert exc_info.value.status_code == 422


def test_unknown_key_alongside_a_known_one_rejects_the_whole_write(app_env):
    """The unknown key fails the whole call; nothing is partly applied."""
    with pytest.raises(HTTPException):
        settings_routes.put_settings({"staff_theme": "noir", "bogus": "x"})
    assert settings_routes.get_settings() == defaults()


def test_invalid_value_for_a_known_key_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        settings_routes.put_settings({"staff_theme": "psychedelic"})
    assert exc_info.value.status_code == 422


def test_owner_defaults_to_the_single_instance_owner(app_env):
    settings_routes.put_settings({"staff_theme": "noir"})
    conn = db.connect()
    row = conn.execute(
        "SELECT owner FROM settings WHERE key = 'staff_theme'"
    ).fetchone()
    assert row["owner"] == db.DEFAULT_OWNER == "local"


def test_writing_several_settings_in_one_call(app_env):
    result = settings_routes.put_settings({"staff_theme": "noir", "week_starts_on": "sunday"})
    assert result["staff_theme"] == "noir"
    assert result["week_starts_on"] == "sunday"
    assert settings_routes.get_settings() == result


# A value valid when written can stop being valid (a theme rename, a retired
# setting); these put one in the database directly, as an old client would.


def test_a_stored_value_no_longer_in_choices_falls_back_to_the_default(app_env):
    """A stored staff_theme='slate' (renamed 'noir') reads back as the default."""
    conn = db.connect()
    conn.execute(
        "INSERT INTO settings(owner, key, value) VALUES (?, 'staff_theme', 'slate')",
        (db.DEFAULT_OWNER,),
    )
    conn.commit()
    assert settings_routes.get_settings() == defaults()


def test_a_stored_unknown_key_is_omitted_not_surfaced(app_env):
    conn = db.connect()
    conn.execute(
        "INSERT INTO settings(owner, key, value) VALUES (?, 'retired_setting', 'x')",
        (db.DEFAULT_OWNER,),
    )
    conn.commit()
    assert settings_routes.get_settings() == defaults()


def test_staff_theme_choices_match_the_frontends_score_themes():
    """Nothing connects them at runtime, and the interface can't show the 422 a drift
    would cause."""
    js_path = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "score-themes.js"
    source = js_path.read_text(encoding="utf-8")
    match = re.search(r'SCORE_THEMES\s*=\s*\[([^\]]*)\]', source)
    assert match, "could not find SCORE_THEMES in score-themes.js"
    frontend_themes = set(re.findall(r'"([^"]+)"', match.group(1)))
    assert frontend_themes == settings_routes.SETTINGS_CHOICES["staff_theme"]


def test_week_start_choices_match_the_frontends():
    """A week start the picker offers and the server refuses would leave
    somebody unable to set a goal."""
    js_path = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "settings.svelte.js"
    source = js_path.read_text(encoding="utf-8")
    match = re.search(r"WEEK_STARTS\s*=\s*\[([^\]]*)\]", source)
    assert match, "could not find WEEK_STARTS in settings.svelte.js"
    frontend = set(re.findall(r'"([^"]+)"', match.group(1)))
    assert frontend == settings_routes.SETTINGS_CHOICES["week_starts_on"]


def test_app_theme_choices_match_the_frontends():
    """APP_THEMES in theme.js: a look the server refuses would snap back on reload."""
    js_path = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "theme.js"
    source = js_path.read_text(encoding="utf-8")
    match = re.search(r"APP_THEMES\s*=\s*\[([^\]]*)\]", source)
    assert match, "could not find APP_THEMES in theme.js"
    frontend = set(re.findall(r'"([^"]+)"', match.group(1)))
    assert frontend == settings_routes.SETTINGS_CHOICES["app_theme"]


def test_app_theme_is_its_own_setting(app_env):
    """Choosing paper leaves the staff theme as it was, and a look that does
    not exist is refused without changing the one stored."""
    written = settings_routes.put_settings({"app_theme": "paper"})
    assert written == defaults(app_theme="paper")
    assert settings_routes.get_settings()["staff_theme"] == "parchment"
    with pytest.raises(HTTPException) as exc_info:
        settings_routes.put_settings({"app_theme": "neon"})
    assert exc_info.value.status_code == 422
    assert settings_routes.get_settings()["app_theme"] == "paper"
