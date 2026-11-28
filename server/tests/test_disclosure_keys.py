"""Keeps web/tests/disclosure-keys.json in sync with routes.transcription._BAR_KEYS
(the web spec that reads it can't import the server)."""

import json
from pathlib import Path

from fermata.routes import transcription as transcription_routes

_VENDORED_PATH = (
    Path(__file__).resolve().parents[2] / "web" / "tests" / "disclosure-keys.json"
)

# The two conformance figures the bar-count headline reads; every other
# _BAR_KEYS member is a disclosure and belongs in the vendored file (#294).
_RULE8_CONFORMANCE_KEYS = {
    "bars_defective", "bars_measured",
}


def test_vendored_disclosure_keys_stay_in_sync_with_api_pys_bar_keys():
    """A key added to or removed from _BAR_KEYS changes the vendored file too."""
    expected = set(transcription_routes._BAR_KEYS) - _RULE8_CONFORMANCE_KEYS
    vendored = set(json.loads(_VENDORED_PATH.read_text(encoding="utf-8")))
    missing = expected - vendored
    extra = vendored - expected
    assert not missing, (
        f"{_VENDORED_PATH} is missing disclosure key(s) that routes.transcription._BAR_KEYS "
        f"now carries: {sorted(missing)}"
    )
    assert not extra, (
        f"{_VENDORED_PATH} has stale key(s) no longer in routes.transcription._BAR_KEYS (or "
        f"reclassified as Rule 8 conformance above): {sorted(extra)}"
    )
