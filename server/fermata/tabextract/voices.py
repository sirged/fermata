"""Stem groups and voices: which noteheads sound together, and how a bar
whose stems overlap in time splits into concurrent voices."""

from __future__ import annotations

import collections

from .. import glyph_rhythm as glyph
from .. import musicxml as mxl
from . import harmonics


def _cluster_pitched_glyph_events(events, cluster_x_tol=1.5):
    """Group note events at about one x, matched to tab columns as one beat:
    matched per member, a chord's later heads would claim a neighbour's column."""
    events = sorted(events, key=lambda n: n.x)
    clusters = []
    for ev in events:
        if clusters and abs(ev.x - clusters[-1][0].x) <= cluster_x_tol:
            clusters[-1].append(ev)
        else:
            clusters.append([ev])
    return clusters


# Classical guitar uses up to three voices; a fourth stem is more likely a
# missed chord stem, so extra groups join the lowest voice.
_MAX_VOICES = 3


class _StemGroup:
    """One beat: every notehead hanging off ONE engraved stem (a chord), or a
    notehead with no stem to hang off."""

    __slots__ = ("members", "x", "y", "stem_dir", "signal", "voice")

    def __init__(self, members):
        self.members = list(members)
        first = self.members[0]
        self.stem_dir = first.stem_dir
        # Two groups sounding together are two voices only if signals differ.
        if first.stem_dir:
            self.signal = first.stem_dir
        elif first.notehead_kind == "notehead_whole":
            self.signal = "whole"  # never takes a stem in any notation
        else:
            self.signal = None  # a stem that should exist and was not found
        self.voice = 0
        self._recentre()

    def absorb(self, other):
        self.members.extend(other.members)
        self._recentre()

    def _recentre(self):
        self.x = sum(m.x for m in self.members) / len(self.members)
        self.y = sum(m.y for m in self.members) / len(self.members)


def _stem_groups(events, onset_tol):
    """A measure's pitched events as one group per beat, in x order; only stems tell a
    chord from two voices. A stemless head, and same-direction stems at one onset,
    fold into one group."""
    by_stem = {}
    member_lists = []
    for ev in sorted(events, key=lambda e: e.x):
        if ev.stem_key is None:
            member_lists.append([ev])
            continue
        runs = by_stem.setdefault(ev.stem_key, [])
        target = None
        for run in runs:
            if abs(ev.x - run[0].x) <= onset_tol:
                target = run
                break
        if target is None:
            target = []
            runs.append(target)
            member_lists.append(target)
        target.append(ev)
    pending = [_StemGroup(m) for m in member_lists]

    # Stem-bearing groups settle first, so a notehead with no stem has
    # something real to attach itself to.
    groups = []
    for g in sorted(pending, key=lambda g: (g.signal is None, g.x)):
        host = None
        best = None
        for h in groups:
            if abs(h.x - g.x) > onset_tol:
                continue
            if g.signal is not None and h.signal != g.signal:
                continue
            d = abs(h.y - g.y)
            if best is None or d < best:
                host, best = h, d
        if host is None:
            groups.append(g)
        else:
            host.absorb(g)
    groups.sort(key=lambda g: g.x)
    return groups


def _stem_group_duration(group):
    """One (duration_code, dots) for a chord: the most flags and dots of any
    member, since only the stem-end head sees the flag and none is invented."""
    counts = collections.Counter(m.base_units for m in group.members)
    base = max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
    flags = max(m.flags for m in group.members)
    dots = max(m.dotted for m in group.members)
    plain = base / (2 ** flags)
    codes = glyph.DURATION_CODE
    code = codes.get(plain) or codes[min(codes, key=lambda k: abs(k - plain))]
    return code, min(dots, 2)


def _onsets(groups, onset_tol):
    """Cluster x-sorted stem groups into the onsets they sound at."""
    onsets = []
    for g in groups:
        if onsets and (g.x - onsets[-1][0].x) <= onset_tol:
            onsets[-1].append(g)
        else:
            onsets.append([g])
    return onsets


def _stemless_voice(group, up_y, down_y):
    """Voice for a stemless head (mainly a whole note), by its height against
    the stemmed voices. Page y grows downward."""
    if up_y is not None and down_y is not None:
        return 0 if abs(group.y - up_y) <= abs(group.y - down_y) else 1
    if up_y is not None:
        return 1 if group.y > up_y else 0
    if down_y is not None:
        return 0 if group.y < down_y else 1
    return 0


def _assign_group_voices(groups, onset_tol):
    """A bar's stem groups as voices, top to bottom. Stems flip with pitch in one
    voice, so a bar is split only where some onset holds two groups."""
    onsets = _onsets(groups, onset_tol)
    if not any(len(o) > 1 for o in onsets):
        return [groups]

    ups = [g for g in groups if g.stem_dir == "up"]
    downs = [g for g in groups if g.stem_dir == "down"]
    up_y = sum(g.y for g in ups) / len(ups) if ups else None
    down_y = sum(g.y for g in downs) / len(downs) if downs else None

    for g in groups:
        if g.stem_dir == "up":
            g.voice = 0
        elif g.stem_dir == "down":
            g.voice = 1
        else:
            g.voice = _stemless_voice(g, up_y, down_y)

    # Two groups at one onset can't be one voice: rank that onset by pitch.
    for onset in onsets:
        if len(onset) < 2 or len({g.voice for g in onset}) == len(onset):
            continue
        for rank, g in enumerate(sorted(onset, key=lambda g: g.y)):
            g.voice = min(rank, _MAX_VOICES - 1)

    voices = [[g for g in groups if g.voice == v] for v in range(_MAX_VOICES)]
    voices = [v for v in voices if v]
    return voices or [groups]


def _share_unison_digits(heads, digits, taken, per_group):
    """Give a digitless head its twin's digit in another group: a cross-voice
    unison in a complete chord is one plucked string, so the tab prints one digit.
    Extends `per_group` in place; returns (heads still unmatched, digits shared)."""
    unmatched = heads[len(digits):]
    if not unmatched:
        return 0, 0
    positions = {(round(m.x, 2), round(m.y, 2)) for m, _g in heads}
    if len(positions) < 2 or len(digits) != len(positions):
        return len(unmatched), 0
    starved_heads = []
    sharedn = 0
    for m, g in unmatched:
        shared = taken.get((round(m.x, 2), round(m.y, 2)))
        if shared is None or shared[1] == id(g):
            starved_heads.append((m, g))
            continue
        per_group[id(g)].append(shared[0])
        sharedn += 1
    if not starved_heads:
        return 0, sharedn
    starved, freed_shared = _share_top_member_unison(
        heads, digits, starved_heads, per_group)
    return starved, sharedn + freed_shared


def _share_top_member_unison(heads, digits, starved_heads, per_group):
    """A cross-voice unison on a chord's upper member, whose two copies take two
    digits and starve a lower head. In place, the second copy shares the first's
    digit and the freed one goes to a starved head. Returns (starved, shared)."""
    matched = heads[:len(digits)]
    by_pos = {}
    for i, (m, g) in enumerate(matched):
        by_pos.setdefault((round(m.x, 2), round(m.y, 2)), []).append((i, m, g))
    freed = []
    for items in by_pos.values():
        if len(items) < 2 or len({id(g) for _i, _m, g in items}) < 2:
            continue
        owner_digit = digits[items[0][0]]
        for i, m, g in items[1:]:
            slot = sum(1 for j in range(i) if heads[j][1] is g)
            per_group[id(g)][slot] = _mark_from_notehead(owner_digit, m)
            freed.append(digits[i])
    sharedn = len(freed)
    # Pair both lowest-pitch first (highest string number, largest y).
    freed.sort(key=lambda d: d[0], reverse=True)
    starved_heads = sorted(starved_heads, key=lambda mg: mg[0].y, reverse=True)
    for (m, g), digit in zip(starved_heads, freed):
        per_group[id(g)].append(_mark_from_notehead(digit, m))
    starved = max(0, len(starved_heads) - len(freed))
    return starved, sharedn


def _mark_from_notehead(note, head):
    """Copy a notehead's diamond harmonic (labelled by fret, unless the tab marks
    one already) and tie ends onto its tab digit."""
    harmonic = ...
    if head.notehead_kind == "notehead_diamond" and not mxl.note_harmonic(note):
        harmonic = harmonics.kind(note[1]) or ...
    if harmonic is ... and not head.tied_next and not head.tied_prev:
        return note
    return mxl.mark_note(note, harmonic=harmonic,
                         tie_start=True if head.tied_next else ...,
                         tie_stop=True if head.tied_prev else ...)
