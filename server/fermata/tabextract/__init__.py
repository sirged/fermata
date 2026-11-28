"""Guitar tablature extraction from vector-engraved PDF scores; see pipeline for
the stages a page goes through."""

from .frets import (
    DEFAULT_TUNING, DROP_D_TUNING, TUNING_ASSUMED_STANDARD, TUNING_FROM_INSTRUMENT,
    TUNING_FROM_LABEL, read_tuning, unread_tuning_instructions,
)
from .issues import ARITHMETIC_KINDS, IssueKind
from .navigation import NAV_BAND_SPACES
from .pipeline import CRASHED_REASON, RASTER_REASON, UNOPENABLE_REASON, analyze, extract
from .repeats import ANCHOR_MARK_SNAP_SPACES
from .result import ExtractionResult
from .rhythm import PROV_GLYPHS, PROV_GLYPHS_DEGRADED, PROV_SPACING
from .staves import (
    BARLINE_STROKE_MERGE_SPACES, REPEAT_DOT_OFFSET_TAB, SHORT_STAFF_LEN_RATIO,
    STAFF_CLUSTER_WINDOW_DEFAULT_PT, STAFF_CLUSTER_WINDOW_SPACES, STAFF_LINE_MIN_SPACING,
)

__all__ = [
    "ARITHMETIC_KINDS", "IssueKind",
    "ANCHOR_MARK_SNAP_SPACES", "BARLINE_STROKE_MERGE_SPACES", "CRASHED_REASON",
    "DEFAULT_TUNING", "DROP_D_TUNING", "ExtractionResult", "NAV_BAND_SPACES", "PROV_GLYPHS",
    "PROV_GLYPHS_DEGRADED", "PROV_SPACING", "RASTER_REASON", "REPEAT_DOT_OFFSET_TAB",
    "SHORT_STAFF_LEN_RATIO", "STAFF_CLUSTER_WINDOW_DEFAULT_PT", "STAFF_CLUSTER_WINDOW_SPACES",
    "STAFF_LINE_MIN_SPACING", "TUNING_ASSUMED_STANDARD", "TUNING_FROM_INSTRUMENT",
    "TUNING_FROM_LABEL", "UNOPENABLE_REASON", "analyze", "extract", "read_tuning",
    "unread_tuning_instructions",
]
