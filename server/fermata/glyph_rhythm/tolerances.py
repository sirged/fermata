"""Geometric tolerances, in staff spaces, and the per-staff _Tol that turns
them into points for the staff being decoded."""



# Tolerances in staff spaces. The figure beside each is its value in points on
# this reference spacing, which is also the fallback when a staff has none.
REFERENCE_STAFF_SPACING = 5.125

_SP = {
    # stems / barlines
    "stem_min_height": 0.78,      # 4.0pt
    "stem_max_height": 8.78,      # 45.0pt
    "stem_line_max_dx": 0.03,     # 0.15pt
    "stem_rect_max_width": 0.20,  # 1.0pt
    # A barline's ends meet the outer staff lines exactly; a stem spanning
    # nearly the same range ends roughly 1pt out.
    "barline_tol": 0.10,
    # beams
    "beam_min_width": 0.39,       # 2.0pt
    "beam_min_thickness": 0.16,   # 0.8pt
    "beam_max_thickness": 1.56,   # 8.0pt
    "beam_rect_max_height": 1.56, # 8.0pt
    "beam_level_gap": 0.39,       # 2.0pt
    "beam_x_tol": 0.59,           # 3.0pt
    "beam_y_tol": 1.17,           # 6.0pt
    # Step to each next stroke of a beam stack; strokes sit 0.75 apart, and much
    # wider lets a two-level beam chain twice and read as four.
    "beam_stack_pitch": 1.10,
    # notehead <-> stem attachment
    "stem_x_tol": 0.68,           # 3.5pt
    "stem_y_tol": 1.17,           # 6.0pt
    # How far outside a stem's y-span a chord notehead may still be on it: under
    # half a notehead, so never the next staff position.
    "stem_span_slack": 0.35,
    # flags
    "flag_x_tol": 0.98,           # 5.0pt
    "flag_y_tol": 1.76,           # 9.0pt
    # Slack outside a flag's ink for the stem tip it hangs from
    # (_at_stem_end), for a stem that stops a hair short of its hook.
    "flag_ink_pad": 0.25,
    # augmentation dots
    "dot_x_tol": 1.17,            # 6.0pt
    "dot_x_back": 0.20,           # 1.0pt
    # A dot's vertical window is not a symmetric tolerance - see _DOT_TIERS.
    # ties
    "tie_gap_max": 7.80,          # 40.0pt
    "tie_height_max": 1.56,       # 8.0pt
    "tie_y_tol": 0.10,            # 0.5pt
    # search bands
    "drawing_band_pad": 7.80,     # 40.0pt
    "drawing_x_pad": 0.98,        # 5.0pt
    "glyph_x_pad": 0.59,          # 3.0pt
    # rest disambiguation (wider window - see decode_note_events)
    "rest_stem_x_tol": 1.17,      # 6.0pt
    "rest_stem_y_tol": 2.34,      # 12.0pt
    "rest_stem_pad": 0.59,        # 3.0pt
}

# A beam never spans half a staff's width; a staff line does, and some
# exporters draw staff lines as thin filled rectangles that pass the beam test.
BEAM_MAX_STAFF_WIDTH_FRACTION = 0.5


class _Tol:
    """Every geometric tolerance for one staff, resolved from staff spaces
    into points using that staff's own line spacing."""

    __slots__ = ("spacing", "staff_height", "staff_width") + tuple(_SP)

    def __init__(self, spacing, staff_height=0.0, staff_width=0.0):
        spacing = float(spacing) if spacing and spacing > 0 else REFERENCE_STAFF_SPACING
        self.spacing = spacing
        self.staff_height = staff_height
        self.staff_width = staff_width
        for name, sp in _SP.items():
            setattr(self, name, sp * spacing)

    @property
    def beam_max_width(self):
        if self.staff_width > 0:
            return self.staff_width * BEAM_MAX_STAFF_WIDTH_FRACTION
        return float("inf")


def _spacing_from_lines(line_ys):
    if line_ys and len(line_ys) > 1:
        return (line_ys[-1] - line_ys[0]) / (len(line_ys) - 1)
    return REFERENCE_STAFF_SPACING
