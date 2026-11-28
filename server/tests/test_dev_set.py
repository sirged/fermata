"""The owner's dev set of real scores, imported fresh and compared with its baseline.
FERMATA_DEV_SET names the folder (`library/`, `baseline.json`, `labels.tsv`); unset skips."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

SERVER_ROOT = Path(__file__).resolve().parents[1]
DEV_SET = os.environ.get("FERMATA_DEV_SET")
# The figures a change has to explain; pages and outcome follow from these.
COMPARED = ("bars", "notes", "harmonics", "questions", "error")
TIMEOUT = 900.0

pytestmark = pytest.mark.skipif(not DEV_SET, reason="FERMATA_DEV_SET not set")


def _get(base, path):
    with urllib.request.urlopen(base + path, timeout=120) as r:
        return json.load(r)


def _labels(path: Path) -> dict[str, str]:
    """Score hash (SHA-1) to label."""
    labels = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            label, sha1, _ = line.split("\t")
            labels[sha1] = label
    return labels


def _xml_counts(content: str):
    root = ET.fromstring(content)
    bars = len(root.findall(".//part/measure")) // max(1, len(root.findall(".//part")))
    notes, harmonics = 0, Counter()
    for n in root.iter("note"):
        if n.find("rest") is not None:
            continue
        h = n.find("notations/technical/harmonic")
        # An artificial's touching note belongs to its base note.
        if h is not None and n.find("chord") is not None and h.find("touching-pitch") is not None:
            continue
        notes += 1
        if h is not None:
            kind = next((k for k in ("natural", "artificial") if h.find(k) is not None), "bare")
            harmonics[kind] += 1
    return bars, notes, dict(harmonics)


def summarise(base: str, labels: dict[str, str]) -> dict[str, dict]:
    """Per-score figures from a running server, keyed by label."""
    batch = {r["score_id"]: r for r in _get(base, "/api/transcribe/batch/status")["results"]}
    rows = {}
    for s in _get(base, "/api/scores"):
        row = {"pages": s["pages"], "bars": None, "notes": None, "harmonics": {},
               "questions": {}, "bars_with_questions": None, "outcome": None, "error": None}
        if b := batch.get(s["id"]):
            row["outcome"] = b["outcome"]
            if b["outcome"] != "transcribed":
                row["error"] = b["reason"]
        try:
            t = _get(base, f"/api/scores/{s['id']}/transcription")
            row["bars"], row["notes"], row["harmonics"] = _xml_counts(t["content"])
            p = _get(base, f"/api/scores/{s['id']}/proof")
            row["questions"] = dict(Counter(i["kind"] for bar in p["bars"] for i in bar["issues"]))
            row["bars_with_questions"] = p["bars_with_issues"]
        except urllib.error.HTTPError as e:
            # A 404 is the expected answer for a score that wasn't transcribed.
            if e.code != 404 or not row["error"]:
                row["error"] = row["error"] or f"HTTP {e.code} {e.read()[:120]!r}"
        rows[labels.get(s["hash"], "?" + s["hash"][:10])] = row
    return rows


def moved(baseline: dict[str, dict], rows: dict[str, dict]) -> list[str]:
    """One line per score whose figures differ from the baseline."""
    out = []
    for label in sorted(set(baseline) | set(rows)):
        a, b = baseline.get(label), rows.get(label)
        if a is None or b is None:
            out.append(f"{label}: {'new' if a is None else 'gone'}")
            continue
        diffs = [f"{k} {a.get(k)} -> {b.get(k)}" for k in COMPARED if a.get(k) != b.get(k)]
        if diffs:
            out.append(f"{label}: " + "; ".join(diffs))
    return out


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(proc, check, what: str, deadline: float, log: Path) -> None:
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.fail(f"the server exited while waiting for {what}:\n{log.read_text()[-4000:]}")
        try:
            if check():
                return
        except OSError:
            pass
        time.sleep(0.5)
    pytest.fail(f"timed out waiting for {what}:\n{log.read_text()[-4000:]}")


def _settled(base, path, busy_key) -> bool:
    s = _get(base, path)
    return bool(s["finished_at"]) and not s[busy_key]


def test_dev_set_matches_its_baseline(tmp_path):
    root = Path(DEV_SET)
    for name in ("library", "baseline.json", "labels.tsv"):
        assert (root / name).exists(), f"FERMATA_DEV_SET={DEV_SET} has no {name}"
    labels = _labels(root / "labels.tsv")
    baseline = json.loads((root / "baseline.json").read_text())["pieces"]

    env = {k: v for k, v in os.environ.items() if not k.startswith("FERMATA_")}
    env.update(FERMATA_LIBRARY=str(root / "library"), FERMATA_CONFIG=str(tmp_path / "config"),
               PYTHONPATH=str(SERVER_ROOT))
    # The schema check is part of what the baseline was taken with.
    if xsd := os.environ.get("FERMATA_MUSICXML_XSD"):
        env["FERMATA_MUSICXML_XSD"] = xsd
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    log_path = tmp_path / "server.log"
    log = log_path.open("w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "fermata.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=SERVER_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + TIMEOUT
    try:
        _wait(proc, lambda: _get(base, "/api/health") is not None, "the server", deadline, log_path)
        # The boot scan adds every score and then starts one bulk transcription.
        _wait(proc, lambda: _settled(base, "/api/scan/status", "scanning"), "the scan", deadline, log_path)
        if not _get(base, "/api/scan/status")["transcribe_batch_started"]:
            req = urllib.request.Request(base + "/api/transcribe/batch", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).close()
        _wait(proc, lambda: _settled(base, "/api/transcribe/batch/status", "running"),
              "the transcription", deadline, log_path)
        rows = summarise(base, labels)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()

    changes = moved(baseline, rows)
    assert not changes, "changed against baseline:\n  " + "\n  ".join(changes)
