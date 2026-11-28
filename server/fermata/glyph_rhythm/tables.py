"""The calibrated glyph tables (Maestro GIDs and digests, Opus glyph names,
SMuFL codepoints) and the categories a decoded glyph falls into."""



# Finale "Maestro": keyed by glyph ID, checked per file against
# MAESTRO_GLYF_DIGESTS. Each entry was confirmed against its rendered outline.
MAESTRO_GID_MAP = {
    2: "sharp", 4: "segno", 13: "dot", 16: "digit1", 17: "digit2", 32: "flat_paren",
    18: "digit3", 19: "digit4", 20: "digit5", 21: "digit6", 22: "digit7",
    23: "digit8", 24: "digit9",
    29: "accent", 31: "tremolo", 40: "flag8", 44: "natural_paren",
    48: "flag16", 51: "fermata", 52: "clef", 63: "sharp_paren", 64: "flat",
    68: "arpeggio", 71: "flag8", 75: "natural", 79: "flag16",
    84: "notehead_whole", 144: "notehead_x", 149: "rest8", 156: "rest_quarter",
    157: "notehead_filled", 171: "coda", 174: "notehead_diamond",
    177: "rest8", 187: "rest_half_whole", 199: "notehead_half",
    # GID 4 is a segno, not a simile mark; GID 68 is one arpeggio wiggle segment.
    # digit0, flag32, rest16 and rest32 are unmapped: no outline to confirm.
}

# GID -> first 32 hex of sha256 of its raw `glyf` bytes (tools/tab_extract/
# maestro_fingerprint.py). A GID whose outline varies leaves MAESTRO_GID_MAP.
MAESTRO_GLYF_DIGESTS = {
    2: "b1a6a7f41a95299ae7e202f516bf4bc7",    # sharp
    4: "2059d6889199a9f0571c6e40fee0c290",    # segno
    13: "40ef7e3b3885505e494c4f0dec79658c",   # dot
    16: "152d31c9b5e40ab0539d160169275898",   # digit1
    17: "f9ca473a695b291e40c5bac5b7f3cfe6",   # digit2
    18: "cbced50db620d753006c042f084b5546",   # digit3
    19: "8c5ace11fbfc52c77dd81e54b38b06bb",   # digit4
    20: "72b2de92c1c416d4239d353296d9bfaa",   # digit5
    21: "ef7fec6580fcca8154d2f362144388d3",   # digit6
    22: "67600f18ae76e04fe717da268c261601",   # digit7
    23: "73b2bd7ce294af1c77aeb386a60f962a",   # digit8
    24: "6367756e6ac0cd6892dc4b6fd721fb01",   # digit9
    29: "7151fc1ceeb1aeed288e983dd5888747",   # accent
    31: "629849f3f098ce089d6650e3c60ce9ed",   # tremolo
    32: "15f7413bc8625899d004d718ad4b6f68",   # flat_paren
    40: "70dc78474f57a292667d3592396e2bfc",   # flag8
    44: "74c25bac50f95abc6209e8d41a842322",   # natural_paren
    48: "6a309bf9f214ccf8f422100d2b7ff895",   # flag16
    51: "adbf149070ffc18e23ba4fb6717e5c27",   # fermata
    52: "1fa841a0b3eb8a6673fc13d366e37df1",   # clef
    63: "bac9dfd483f772988b7e5358e6a71be4",   # sharp_paren
    64: "b00221382cd74b15334900b26553eecb",   # flat
    68: "b715d3151adf935bc682e468678fa03d",   # arpeggio
    71: "10bb28c200130375856c77df9eb121f3",   # flag8
    75: "0673bb60e4da121a63dfa85729eb6c19",   # natural
    79: "c4359488ce017b1ad641b490da02de01",   # flag16
    84: "368cd201d95c7e04087f6149041599ad",   # notehead_whole
    144: "7fbeef923265d262e5bf99ad0bafbe2f",  # notehead_x
    149: "cf000d46da83213c7b63839dc833f1d3",  # rest8
    156: "d94168738746833369f25895b7b07c74",  # rest_quarter
    157: "edcabbe42ef4b5de459c509dc3369ad0",  # notehead_filled
    171: "d11286002e1745d8022cea364a72a9cd",  # coda
    174: "a067ef7952bb79db83022d7ad10340d7",  # notehead_diamond
    177: "ddb719cb7993fc9b6a8fcfbc24a647a4",  # rest8
    187: "9481ae81a0d54cdd4928b53fb2f5530c",  # rest_half_whole
    199: "981e44ec5ae96637cbb5d4449a3ea8b7",  # notehead_half
}

# Mapped GIDs a Maestro resource must fill before its fingerprint counts as
# evidence; real subsets fill at least 6.
MAESTRO_FINGERPRINT_MIN_GLYPHS = 4

# Sibelius "Opus" fonts: keyed by glyph name, as GIDs vary per file. Digits
# "uniF03X" by ASCII code, seen for 2, 3, 4, 6 and 8 and assumed for the rest.
OPUS_NAME_MAP = {
    "uniF023": "sharp", "uniF026": "clef", "uniF02E": "dot",
    "uniF030": "digit0", "uniF031": "digit1", "uniF032": "digit2",
    "uniF033": "digit3", "uniF034": "digit4", "uniF035": "digit5",
    "uniF036": "digit6", "uniF037": "digit7", "uniF038": "digit8",
    "uniF039": "digit9",
    "uniF03E": "accent",
    "uniF043": "cut_time", "uniF04A": "flag8", "uniF055": "fermata",
    "uniF062": "flat", "uniF063": "common_time", "uniF065": "note_pictograph",
    "uniF068": "note_pictograph", "uniF06A": "note_pictograph",
    "uniF071": "note_pictograph", "uniF06E": "natural",
    "uniF077": "notehead_whole", "uniF0B2": "up_bow",
    "uniF0B3": "bracket", "uniF0B7": "rest_half_whole",
    "uniF0CE": "flag8_or_rest_quarter",  # disambiguated by stem proximity
    "uniF0CF": "notehead_filled", "uniF0DC": "notehead_x",
    "uniF0E4": "rest8", "uniF0EE": "rest_half_whole", "uniF0FA": "notehead_half",
    # flag16, rest16 and rest32 are unmapped: no Opus subset seen draws them,
    # and a guessed PUA name could collide with a real glyph.
}
OPUS_SPECIAL_NAME_MAP = {
    "uniF0AA": "dot", "uniF0DA": "tab_label", "uniF0A1": "tuplet_bracket",
    "uniF0A2": "tuplet_bracket", "uniF083": "down_stroke", "uniF089": "up_stroke",
    "uniF0DC": "digit8",
    "uniF0E1": "string1", "uniF0E2": "string2", "uniF0E3": "string3",
    "uniF0E4": "string4", "uniF0E5": "string5", "uniF0E6": "string6",
}

# SMuFL: keyed by ToUnicode codepoint, which the spec fixes, so no fingerprint.
# Diamond heads and Bravura's half-value X head are unmapped (unconfirmed).
SMUFL_CODE_MAP = {
    0xE000: "brace",
    0xE050: "clef",            # gClef
    0xE052: "clef",            # gClef8vb - the octave-transposing guitar clef
    0xE062: "clef",            # fClef
    0xE06D: "clef",            # 6stringTabClef
    0xE080: "digit0", 0xE081: "digit1", 0xE082: "digit2", 0xE083: "digit3",
    0xE084: "digit4", 0xE085: "digit5", 0xE086: "digit6", 0xE087: "digit7",
    0xE088: "digit8", 0xE089: "digit9",
    0xE08A: "common_time", 0xE08B: "cut_time",
    0xE0A2: "notehead_whole",
    0xE0A3: "notehead_half",
    0xE0A4: "notehead_filled",
    0xE0A9: "notehead_x",
    0xE1E7: "dot",             # augmentationDot
    0xE047: "segno",           # segno - the landing point a "D.S." names.
    0xE048: "coda",            # coda - the landing point a "To Coda" names.
                               # Both are read for position only (furniture).
    0xE043: "repeat_dot",      # repeatDot
    0xE044: "repeat_dot",      # repeatDots: drawn one glyph per dot.
    0xE240: "flag8", 0xE241: "flag8",
    0xE242: "flag16", 0xE243: "flag16",
    0xE244: "flag32", 0xE245: "flag32",
    0xE260: "flat", 0xE261: "natural", 0xE262: "sharp",
    0xE4E3: "rest_whole",
    0xE4E4: "rest_half",
    0xE4E5: "rest_quarter",
    0xE4E6: "rest8",
    0xE4E7: "rest16",
    0xE4E8: "rest32",
}

# SMuFL's music range: E000-F3FF standard, F400-F8FF optional. Unknown codes
# inside it count as decode gaps; codes outside it are text and are ignored.
SMUFL_RANGE = (0xE000, 0xF8FF)

# Blocks holding duration-bearing symbols: only an unknown code in these
# gates confidence. A code in no listed block counts as duration-bearing.
SMUFL_NOTEHEAD_BLOCK = (0xE0A0, 0xE0FF)
SMUFL_DURATION_BLOCKS = (
    SMUFL_NOTEHEAD_BLOCK,
    (0xE1D0, 0xE1FF),   # individual notes, including the augmentation dot
    (0xE240, 0xE25F),   # flags
    (0xE4E0, 0xE4FF),   # rests
)
SMUFL_FURNITURE_BLOCKS = (
    (0xE000, 0xE09F),   # staff brackets, barlines and repeats, clefs, time signatures
    (0xE260, 0xE28F),   # accidentals
    (0xE4A0, 0xE4DF),   # articulations, holds and pauses
    (0xE500, 0xE5FF),   # rehearsal marks, octave lines, dynamics, ornaments
    (0xE600, 0xE8FF),   # instrument-specific techniques, fingering, tuplet numerals
)

# Recognised codepoints a font must draw on a page to count as its music font;
# one or two PUA codes could be anything.
SMUFL_MIN_MAPPED_GLYPHS = 4


def _in_blocks(code, blocks):
    return any(lo <= code <= hi for lo, hi in blocks)


def smufl_unknown_kind(code):
    """Classify an unrecognised SMuFL codepoint: "notehead", "duration" or "furniture".
    A missing notehead is called out because its note silently vanishes."""
    if _in_blocks(code, (SMUFL_NOTEHEAD_BLOCK,)):
        return "notehead"
    if _in_blocks(code, SMUFL_FURNITURE_BLOCKS) and not _in_blocks(code, SMUFL_DURATION_BLOCKS):
        return "furniture"
    return "duration"

DIGIT_CATS = {f"digit{d}": d for d in range(10)}

NOTEHEAD_CATS = {"notehead_filled", "notehead_half", "notehead_whole", "notehead_x", "notehead_diamond"}
# Duration halvings per flag glyph. Opus draws an eighth's hook with its
# quarter-rest glyph, so that counts too, at a stem's free end only.
FLAG_HOOKS = {"flag8": 1, "flag16": 2, "flag32": 3, "flag8_or_rest_quarter": 1}
FLAG_CATS = set(FLAG_HOOKS)
# Maestro and Opus draw half and whole rests with one glyph, told apart by the
# line it hangs from ("rest_half_whole"); SMuFL has a codepoint for each.
REST_VALUES = {"rest_whole": 4.0, "rest_half": 2.0, "rest_quarter": 1.0,
               "rest8": 0.5, "rest16": 0.25, "rest32": 0.125}
REST_CATS = set(REST_VALUES) | {"rest_half_whole", "flag8_or_rest_quarter"}
DOT_CATS = {"dot"}
# Maestro and Opus draw repeat dots with the augmentation-dot glyph; only SMuFL
# names them. Repeat-dot scans use DOT_LIKE_CATS, the rhythm decoder DOT_CATS.
REPEAT_DOT_CATS = {"repeat_dot"}
DOT_LIKE_CATS = DOT_CATS | REPEAT_DOT_CATS
# The signs a "D.S." or "To Coda" sends the player to; no other symbol
# shares their glyphs.
NAVIGATION_CATS = {"segno", "coda"}
