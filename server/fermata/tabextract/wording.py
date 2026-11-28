"""How bar lists and confidence labels are worded, shared by every warning
and label the extractor writes."""

from __future__ import annotations


# "mixed" (rhythm partly from note spacing) and "medium" (a staff not fully
# read) are the same rung; a tie keeps the word already there.
_CONFIDENCE_RANK = {"low overall": 0, "low": 1, "mixed": 2, "medium": 2, "high": 3}


def _relabel(confidence, word, reason=None):
    """Re-head a confidence string with `word` if weaker, and append `reason`.
    An unranked head ("n/a") is kept."""
    head, _sep, rest = confidence.partition(" - ")
    head_rank = _CONFIDENCE_RANK.get(head)
    if head_rank is not None and _CONFIDENCE_RANK[word] < head_rank:
        head = word
    out = f"{head} - {rest}" if rest else head
    return f"{out}; {reason}" if reason else out

# How many bar numbers a warning names before summarising the rest. The full
# list is in ExtractionResult.padded_bars / unread_bars.
_BARS_LISTED = 60


def _bar_list(numbers) -> str:
    """Bar numbers for a warning: the first _BARS_LISTED of them, then how many
    were left out - never a silently truncated list."""
    listed = ", ".join(str(n) for n in numbers[:_BARS_LISTED])
    left = len(numbers) - _BARS_LISTED
    return f"{listed} and {left} more" if left > 0 else listed
