"""Decode note durations and time signatures from a PDF's embedded music-font glyphs
(Maestro, Opus or SMuFL); tabextract falls back to note spacing without one."""

from .events import (
    GlyphEvent, PageGlyphs, dot_like_glyph_events, extract_glyph_events,
    navigation_digit_events, navigation_glyph_events, page_drawings,
)
from .fonts import MusicFont, load_music_fonts, maestro_fingerprint_ok
from .meter import (
    TS_LEAD_SPACINGS, UNREADABLE_DIGIT_REASON, VALID_TS_DENOMINATORS,
    decode_key_signature, decode_meter_after_barline, decode_time_signature,
    time_signature_is_valid,
)
from .notes import DURATION_CODE, NoteEvent, decode_note_events, half_or_whole_rest
from .primitives import Beam, Stem, beam_y_at, extract_stems_beams_curves
from .tables import (
    DIGIT_CATS, DOT_LIKE_CATS, FLAG_HOOKS, MAESTRO_FINGERPRINT_MIN_GLYPHS, MAESTRO_GID_MAP,
    MAESTRO_GLYF_DIGESTS, NOTEHEAD_CATS, OPUS_NAME_MAP, REPEAT_DOT_CATS, SMUFL_CODE_MAP,
    smufl_unknown_kind,
)
from .tolerances import REFERENCE_STAFF_SPACING

__all__ = [
    "Beam", "DIGIT_CATS", "DOT_LIKE_CATS", "DURATION_CODE", "FLAG_HOOKS", "GlyphEvent",
    "MAESTRO_FINGERPRINT_MIN_GLYPHS", "MAESTRO_GID_MAP", "MAESTRO_GLYF_DIGESTS",
    "MusicFont", "NOTEHEAD_CATS", "NoteEvent", "OPUS_NAME_MAP", "PageGlyphs",
    "REFERENCE_STAFF_SPACING", "REPEAT_DOT_CATS", "SMUFL_CODE_MAP", "Stem",
    "TS_LEAD_SPACINGS", "UNREADABLE_DIGIT_REASON", "VALID_TS_DENOMINATORS", "beam_y_at",
    "decode_key_signature", "decode_meter_after_barline", "decode_note_events",
    "decode_time_signature", "dot_like_glyph_events", "extract_glyph_events",
    "extract_stems_beams_curves", "half_or_whole_rest", "load_music_fonts",
    "maestro_fingerprint_ok", "navigation_digit_events", "navigation_glyph_events",
    "page_drawings", "smufl_unknown_kind", "time_signature_is_valid",
]
