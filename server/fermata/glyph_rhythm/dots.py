"""Which note or rest each augmentation dot belongs to. A dot that can't be
placed is left unattached and counted, never bound to the nearest notehead."""

import collections

from .stems import _bounds
from .tables import NOTEHEAD_CATS


# A dot's y offset from its note (spaces), in engraving preference. Rank by tier,
# not nearest |dy|: a dot above a line note is as near the note a space higher.
_DOT_TIERS = (0.0, -0.5, 0.5)
# Jitter around each tier, in spaces; tiers are half a space apart.
_DOT_Y_SLACK = 0.25

# Dots this close in x (spaces) are one mark drawn twice; content streams can
# repeat a notehead and its dot at identical coordinates.
_DOT_X_DUP_TOL = 0.05

# A note's extra dots sit one dot-advance right of the first and bind as one
# run. Double-dot gaps are under 1 space; different notes' dots 2.5 or more.
_DOT_RUN_X_TOL = 1.10
# Half a space apart in y is two chord members' dots, not one run.
_DOT_RUN_Y_TOL = 0.15
# At most three dots per note; chaining is transitive, so cap the run.
_DOT_RUN_MAX = 3

# A chord's seconds sit side by side, lower head left, touching at the stem; the
# dots stay right of both (_reach_anchors). Spaces; a notehead is about 1.3 wide.
_DOT_COLUMN_ABUT_TOL = 0.25
# A second is half a space; the window excludes a unison and a third.
_DOT_COLUMN_STEP_LO = 0.25
_DOT_COLUMN_STEP_HI = 0.75

# A shared stem on the boundary between the boxes makes the pair one chord, not
# two consecutive notes.
_DOT_COLUMN_STEM_SLACK = 0.60

# A seconds pair's dots are pushed down a step, the lower head's a full space
# below it: not a tier (it would reach two notes), so only _pushed_down_pairs.
_DOT_PUSHED_STEP = 1.0
# Tier for a jointly resolved member: outside _dot_fit's range, so that owner
# can't also take an ordinary dot.
_TIER_PUSHED_DOWN = len(_DOT_TIERS)


def _dot_runs(dot_events, spacing):
    """Group dot glyphs into runs of one to three dots side by side.
    Returns [(indices in x order, anchor_x, yc)], anchored on the leftmost dot."""
    runs = []
    used = [False] * len(dot_events)
    order = sorted(range(len(dot_events)), key=lambda i: dot_events[i].xc)
    for i in order:
        if used[i]:
            continue
        used[i] = True
        members = [i]
        last = dot_events[i]
        while len(members) < _DOT_RUN_MAX:
            nxt = None
            for j in order:
                if used[j]:
                    continue
                gap = dot_events[j].xc - last.xc
                if (_DOT_X_DUP_TOL * spacing < gap <= _DOT_RUN_X_TOL * spacing
                        and abs(dot_events[j].yc - last.yc) <= _DOT_RUN_Y_TOL * spacing):
                    if nxt is None or gap < dot_events[nxt].xc - last.xc:
                        nxt = j
            if nxt is None:
                break
            used[nxt] = True
            members.append(nxt)
            last = dot_events[nxt]
        anchor = dot_events[members[0]]
        runs.append((members, anchor.xc, anchor.yc))
    runs.sort(key=lambda r: r[1])
    return runs


def _displaced_pairs(owners, stems, spacing):
    """Every displaced seconds pair among `owners`, as (lower_i, upper_i). Stems get
    missed, so lacking a shared one refutes a pair only if a stem was read in its span."""
    heads = [i for i, e in enumerate(owners) if e.category in NOTEHEAD_CATS]
    abut = _DOT_COLUMN_ABUT_TOL * spacing
    lo = _DOT_COLUMN_STEP_LO * spacing
    hi = _DOT_COLUMN_STEP_HI * spacing
    slack = _DOT_COLUMN_STEM_SLACK * spacing
    pairs = []
    for a in heads:
        ea = owners[a]
        for b in heads:
            if a == b:
                continue
            eb = owners[b]
            # `a` is the left, lower head; `b` up and right. Page y grows down.
            if not (lo <= ea.yc - eb.yc <= hi):
                continue
            if not (abs(ea.x1 - eb.x0) <= abut and eb.x1 > ea.x1):
                continue
            shared = any(ea.x1 - abut <= s.x <= eb.x0 + abut
                         and min(s.y0, s.y1) - slack <= eb.yc
                         and max(s.y0, s.y1) + slack >= ea.yc
                         for s in stems)
            if not shared and any(ea.x0 - abut <= s.x <= eb.x1 + abut
                                  for s in stems):
                continue
            pairs.append((a, b))
    return pairs


def _reach_anchors(owners, pairs, spacing):
    """Sorted (anchor_x, owner_index) a dot's reach is measured from: each right
    edge, plus a seconds pair's upper right edge for heads in its left column."""
    anchors = [(e.x1, i) for i, e in enumerate(owners)]
    abut = _DOT_COLUMN_ABUT_TOL * spacing
    heads = [i for i, e in enumerate(owners) if e.category in NOTEHEAD_CATS]
    for lower, upper in pairs:
        col_edge = owners[upper].x1
        far_x1 = owners[lower].x1
        for i in heads:
            if owners[i].x1 < col_edge and abs(owners[i].x1 - far_x1) <= abut:
                anchors.append((col_edge, i))
    anchors.sort()
    return anchors


def _pushed_down_pairs(owners, pairs, runs, tol):
    """(contested_run, upper_i, chain) per seconds pair whose pushed-down dots
    resolve jointly; chain is (dot_run, owner_i), top first."""
    sp = tol.spacing
    slack = _DOT_Y_SLACK * sp
    step = _DOT_PUSHED_STEP * sp
    col_reach = (1.0 + _DOT_COLUMN_ABUT_TOL) * sp
    abut = _DOT_COLUMN_ABUT_TOL * sp
    out = []
    taken = set()
    for lower, upper in pairs:
        lo_e, up_e = owners[lower], owners[upper]
        col = up_e.x1
        # Chord members stand on two notehead columns, the right one near `col`
        # and the left one at the lower member's edge (far_x1).
        far_x1 = lo_e.x1
        in_col = [j for j, r in enumerate(runs)
                  if -tol.dot_x_back <= r[1] - col <= tol.dot_x_tol]
        contested = [j for j in in_col
                     if j not in taken and abs(runs[j][2] - lo_e.yc) <= slack]
        if not contested:
            continue
        c0 = contested[0]
        # Rung k puts a dot at lower.yc + k*step, owned by the member at
        # lower.yc + (k-1)*step.
        chain = []
        chain_owners = {upper}
        owner_i = lower
        j = 1
        while True:
            target = lo_e.yc + j * step
            dj = next((k for k in in_col
                       if k not in taken and k != c0
                       and all(k != d for d, _o in chain)
                       and abs(runs[k][2] - target) <= slack), None)
            if dj is None:
                break
            chain.append((dj, owner_i))
            chain_owners.add(owner_i)
            nxt = next((i for i, e in enumerate(owners)
                        if i not in chain_owners and e.category in NOTEHEAD_CATS
                        and (abs(e.x1 - col) <= col_reach or abs(e.x1 - far_x1) <= abut)
                        and abs(e.yc - target) <= slack), None)
            if nxt is None:
                break
            owner_i = nxt
            j += 1
        if not chain:
            continue
        # A push is proven only if the chain's bottom dot fits no other head here;
        # a head with its own dot in the column is no rival.
        b0 = chain[-1][0]
        b_yc = runs[b0][2]
        rival = False
        for i, e in enumerate(owners):
            if i in chain_owners or e.category not in NOTEHEAD_CATS:
                continue
            if abs(e.x1 - col) > col_reach and abs(e.x1 - far_x1) > abut:
                continue
            if _dot_fit(b_yc - e.yc, sp) is None:
                continue
            if any(k != b0 and _dot_fit(runs[k][2] - e.yc, sp) is not None
                   for k in in_col):
                continue                      # already has its own dot here
            rival = True
            break
        if rival:
            continue
        if c0 in taken or any(d in taken for d, _o in chain):
            continue
        taken.add(c0)
        for d, _o in chain:
            taken.add(d)
        out.append((c0, upper, chain))
    return out


def _dot_fit(offset, spacing):
    """(tier, deviation) for a dot's y offset from a note, or None if no tier."""
    for tier, expected in enumerate(_DOT_TIERS):
        deviation = abs(offset - expected * spacing)
        if deviation <= _DOT_Y_SLACK * spacing:
            return tier, deviation
    return None


def _assign_dots(owners, dot_events, tol, stems=(), unassigned_at=None):
    """Assign each dot run to one owner, at one tier per owner. Returns ({id(owner):
    dots}, no_candidate, eliminated) in glyphs; `unassigned_at` gets the misses."""
    counts = collections.Counter()
    if not owners or not dot_events:
        return counts, 0, 0
    # Metrics-box x1, not the stem ink edge; the ink edge changes no assignment.
    owners = sorted(owners, key=lambda e: e.x1)
    pairs = _displaced_pairs(owners, stems, tol.spacing)
    anchors = _reach_anchors(owners, pairs, tol.spacing)
    anchor_xs = [a for a, _i in anchors]
    runs = _dot_runs(dot_events, tol.spacing)
    joint = _pushed_down_pairs(owners, pairs, runs, tol)

    # live[i]: (owner_index, tier, deviation, xdist) candidates for runs[i]. Page
    # y grows down. An owner reached from two anchors counts once, on the nearer.
    live = []
    for _members, run_x, run_yc in runs:
        lo, hi = _bounds(anchor_xs, run_x - tol.dot_x_tol, run_x + tol.dot_x_back)
        best = {}
        for k in range(lo, hi):
            i = anchors[k][1]
            fit = _dot_fit(run_yc - owners[i].yc, tol.spacing)
            if fit is None:
                continue
            xdist = round(abs(run_x - anchors[k][0]), 3)
            cand = (i, fit[0], round(fit[1], 3), xdist)
            if i not in best or cand[1:] < best[i][1:]:
                best[i] = cand
        live.append(sorted(best.values()))

    n = len(runs)
    # Pushed-down dots fit no tier, so set their candidate before had_candidate.
    for _c_run, _upper, chain in joint:
        for b_run, owner in chain:
            live[b_run] = [(owner, _TIER_PUSHED_DOWN, 0.0, 0.0)]
    # Fixed before elimination: tells no_candidate from eliminated.
    had_candidate = [bool(cands) for cands in live]
    resolved = [False] * n
    owner_tier = {}  # owner index -> the one tier it has been given a dot at
    # owner index -> x of its dots, to refuse a duplicate (_DOT_X_DUP_TOL).
    owner_dot_xs = collections.defaultdict(list)
    unassigned_no_candidate = 0
    unassigned_eliminated = 0

    def _drop_conflicting():
        """Drop candidates at another tier or a held dot's x; True if any."""
        changed = False
        for i in range(n):
            if resolved[i]:
                continue
            dot_x = runs[i][1]
            kept = [
                c for c in live[i]
                if owner_tier.get(c[0], c[1]) == c[1]
                and not any(abs(dot_x - bx) <= _DOT_X_DUP_TOL * tol.spacing
                            for bx in owner_dot_xs.get(c[0], ()))
            ]
            if len(kept) != len(live[i]):
                live[i] = kept
                changed = True
        return changed

    def _commit(dot_idx, owner_i, tier):
        counts[id(owners[owner_i])] += len(runs[dot_idx][0])
        owner_tier.setdefault(owner_i, tier)
        owner_dot_xs[owner_i].append(runs[dot_idx][1])
        resolved[dot_idx] = True

    # Joint cascades go first: ranking would hand a member a neighbour's dot.
    for c_run, upper, chain in joint:
        _commit(c_run, upper, len(_DOT_TIERS) - 1)   # the space below it
        for b_run, owner in chain:
            _commit(b_run, owner, _TIER_PUSHED_DOWN)  # a full space below it

    # Commit one forced dot at a time, refiltering between: two dots can each be
    # one owner's sole candidate at different tiers.
    while True:
        _drop_conflicting()
        forced = next((i for i in range(n) if not resolved[i] and len(live[i]) == 1), None)
        if forced is not None:
            owner_i, tier, _dev, _x = live[forced][0]
            _commit(forced, owner_i, tier)
            continue
        empty = next((i for i in range(n) if not resolved[i] and not live[i]), None)
        if empty is not None:
            resolved[empty] = True
            # Counted in glyphs, not runs: callers read it as ink.
            if had_candidate[empty]:
                unassigned_eliminated += len(runs[empty][0])
            else:
                unassigned_no_candidate += len(runs[empty][0])
            if unassigned_at is not None:
                unassigned_at.append(
                    (runs[empty][1], len(runs[empty][0]),
                     "eliminated" if had_candidate[empty] else "no_candidate"))
            continue
        remaining = [i for i in range(n) if not resolved[i]]
        if not remaining:
            break
        # A genuine tie: settle the best-ranked (dot, owner) pair and let that
        # force the rest.
        i = min(remaining, key=lambda i: min(c[1:] for c in live[i]))
        owner_i, tier, _dev, _x = min(live[i], key=lambda c: c[1:])
        _commit(i, owner_i, tier)
    return counts, unassigned_no_candidate, unassigned_eliminated
