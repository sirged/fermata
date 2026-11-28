import logging
import threading
import time

# Bulk transcription in the background with pollable progress (#55). State is
# in memory only; each score commits on its own, so a rerun after a kill resumes.
log = logging.getLogger("fermata.transcribe_batch")

# Each score ends in one outcome; the names double as total keys in `_state`.
OUTCOMES = ("transcribed", "already_transcribed", "non_extractable", "display_only", "errored")

# The exception goes to the log; the result line gets words.
UNEXPECTED_ERROR_REASON = (
    "an unexpected error stopped this score's transcription - the server log has the details"
)

_state = {
    "running": False,
    "total": 0,
    "processed": 0,
    "transcribed": 0,
    "already_transcribed": 0,
    "non_extractable": 0,
    "display_only": 0,
    "errored": 0,
    # "transcribed" outcomes with at least one bar that doesn't add up.
    "with_defective_bars": 0,
    # Whether this pass replaces extracted transcriptions; never edited ones.
    "reconvert": False,
    # One line per score, in order (api_models.TranscribeBatchResultLineOut).
    "results": [],
    "started_at": None,
    "finished_at": None,
}
_state_lock = threading.Lock()


def batch_status() -> dict:
    """A snapshot of the current (or most recent) pass, `results` copied."""
    with _state_lock:
        return dict(_state, results=list(_state["results"]))


def _run_batch(process_one, score_ids: list, reconvert: bool) -> None:
    """One synchronous pass over `score_ids`; resets the totals but not `running`.
    A score whose `process_one` raises is recorded as `errored`."""
    with _state_lock:
        _state.update(
            total=len(score_ids),
            processed=0,
            transcribed=0,
            already_transcribed=0,
            non_extractable=0,
            display_only=0,
            errored=0,
            with_defective_bars=0,
            reconvert=reconvert,
            results=[],
        )
    for score_id in score_ids:
        try:
            outcome = process_one(score_id, reconvert)
            if outcome.get("outcome") not in OUTCOMES:
                raise ValueError(f"process_one returned an unrecognised outcome: {outcome!r}")
        except Exception:
            outcome = {
                "score_id": score_id,
                "title": None,
                "outcome": "errored",
                "reason": UNEXPECTED_ERROR_REASON,
                "bars_defective": None,
                "bars_measured": None,
            }
            log.exception("bulk transcription of score %s failed", score_id)
        with _state_lock:
            _state["results"].append(outcome)
            _state["processed"] += 1
            _state[outcome["outcome"]] += 1
            if outcome["outcome"] == "transcribed" and (outcome.get("bars_defective") or 0) > 0:
                _state["with_defective_bars"] += 1


def start_batch(process_one, score_ids: list, reconvert: bool = False) -> bool:
    """Begin a bulk transcription pass in the background; False if one is running.
    Not held against a scan: each score's current row is read at its turn."""
    with _state_lock:
        if _state["running"]:
            return False
        _state["running"] = True
        _state["started_at"] = time.time()
        _state["finished_at"] = None

    def run():
        try:
            _run_batch(process_one, score_ids, reconvert)
        except Exception as exc:  # pragma: no cover - _run_batch itself does not raise
            log.error("bulk transcription pass crashed: %s", exc)
        finally:
            with _state_lock:
                _state["running"] = False
                _state["finished_at"] = time.time()

    threading.Thread(target=run, name="fermata-transcribe-batch", daemon=True).start()
    return True
