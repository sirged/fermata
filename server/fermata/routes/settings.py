"""User preferences, stored server-side so they follow a person between
devices."""

from typing import Annotated

from fastapi import APIRouter, Body, HTTPException

from .. import practice
from ..api_models import SettingsOut
from ..db import DEFAULT_OWNER, connect, tx
from ._common import TAG_SETTINGS

router = APIRouter(prefix="/api")

# A key missing from SETTINGS_CHOICES accepts any string. The themes must match
# web/src/lib/score-themes.js and theme.js (test_settings_api checks both).
SETTINGS_DEFAULTS = {
    "staff_theme": "parchment",
    "week_starts_on": practice.DEFAULT_WEEK_START,
    "app_theme": "practice",
}
SETTINGS_CHOICES = {
    "staff_theme": {"parchment", "noir", "print"},
    "week_starts_on": set(practice.WEEK_STARTS),
    "app_theme": {"practice", "paper"},
}


@router.get("/settings", tags=[TAG_SETTINGS], response_model=SettingsOut)
def get_settings():
    """Every user preference, with its default for anything never written."""
    conn = connect()
    rows = conn.execute(
        "SELECT key, value FROM settings WHERE owner = ?", (DEFAULT_OWNER,)
    ).fetchall()
    result = dict(SETTINGS_DEFAULTS)
    for row in rows:
        key, value = row["key"], row["value"]
        if key not in SETTINGS_DEFAULTS:
            continue  # a setting since retired - ignore rather than surface it
        choices = SETTINGS_CHOICES.get(key)
        if choices and value not in choices:
            # A stored value outlived its choices (a renamed theme, say): fall
            # back to the default rather than return one nothing can render.
            continue
        result[key] = value
    return result


@router.put("/settings", tags=[TAG_SETTINGS], response_model=SettingsOut)
def put_settings(patch: Annotated[dict[str, str], Body()]):
    """Write one or more preferences and return them all; an unknown key or value is
    a 422 and nothing is written."""
    unknown = set(patch) - set(SETTINGS_DEFAULTS)
    if unknown:
        raise HTTPException(
            422, f"unknown {'setting' if len(unknown) == 1 else 'settings'}: {sorted(unknown)}")
    for key, value in patch.items():
        choices = SETTINGS_CHOICES.get(key)
        if choices and value not in choices:
            raise HTTPException(422, f"{key} must be one of {sorted(choices)}")
    with tx() as conn:
        for key, value in patch.items():
            conn.execute(
                """INSERT INTO settings(owner, key, value) VALUES (?, ?, ?)
                   ON CONFLICT(owner, key) DO UPDATE SET value = excluded.value""",
                (DEFAULT_OWNER, key, value),
            )
    return get_settings()
