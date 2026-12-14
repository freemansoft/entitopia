"""Guards the hand-review sample behind GLEIF's per-band findings.

Two failures read as success here. A sample drawn from the pool as a whole
lands almost entirely in the largest band, the low-score noise, so the bands
that decide where a reviewer's threshold sits get two or three rows each and
their "how many look real" figure is a guess. And a sample written outside a
`data/` directory is a file git will offer to commit, holding the real names
and addresses of entities the matcher paired, which the repo must never carry.
These tests pin a per-interval cap, a separate undated stratum, a seed-stable
draw, and the refusal of any other output path.

Labels add two more. A reader who asks to skip labelled pairs must not get a
sample that still holds one, because the labels mark related companies (a fund
series, a holding company) that would be judged as if they were successions.
And a draw with no label filter must stay exactly what it was, or a sample
drawn before labels existed cannot be reproduced from its seed.
"""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from matching.declared import split_half
from utils.declared_measure import DEFAULT_BANDS, sample_bands

_SCRIPT = Path(__file__).parent.parent / "scripts" / "sample_declared_bands.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("sample_declared_bands", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _pair(pair_id, score, declared="none", undated=False):
    return {
        "_id": pair_id,
        "total_score": score,
        "declared": declared,
        "gap_days": None if undated else 3,
        "candidate_undated": undated,
        "predecessor": {"entity_key": "P-" + pair_id, "NAME": "INVENTED PRED"},
        "successor": {"entity_key": "S-" + pair_id, "NAME": "INVENTED SUCC"},
    }


def _pool():
    pairs = [_pair("low-{}".format(i), 0.4) for i in range(200)]
    pairs += [_pair("mid-{}".format(i), 0.75) for i in range(5)]
    pairs += [_pair("top-{}".format(i), 0.95) for i in range(20)]
    return pairs


def _bands(rows):
    counts = {}
    for row in rows:
        counts[row["band"]] = counts.get(row["band"], 0) + 1
    return counts


def test_per_band_cap_and_seed_stable():
    pool = _pool()
    rows = sample_bands(pool, DEFAULT_BANDS, per_band=15, seed=42)
    assert _bands(rows) == {"0.35-0.5": 15, "0.7-0.8": 5, "0.9+": 15}
    # Scan order is not stable across runs, so a reversed pool must give the
    # same rows, or a second reviewer cannot be handed the same sample.
    again = sample_bands(list(reversed(pool)), DEFAULT_BANDS, per_band=15, seed=42)
    assert again == rows
    other = sample_bands(pool, DEFAULT_BANDS, per_band=15, seed=7)
    assert {r["_id"] for r in other} != {r["_id"] for r in rows}
    row = rows[0]
    assert row["verdict"] is None
    assert set(row) == {
        "_id",
        "band",
        "declared",
        "total_score",
        "gap_days",
        "labels",
        "predecessor",
        "successor",
        "verdict",
    }


def test_undated_stratum_separate():
    """An undated pair is drawn into "undated" only, never into its score interval.

    Kept apart because the findings table reports the undated band as its own
    row: drawn into an interval as well, the same pair would be reviewed
    twice and an interval's verdicts would mix in pairs with no timing.
    """
    pool = _pool() + [_pair("u-{}".format(i), 0.95, undated=True) for i in range(30)]
    rows = sample_bands(pool, DEFAULT_BANDS, per_band=15, seed=42)
    assert _bands(rows)["undated"] == 15
    top = [r for r in rows if r["band"] == "0.9+"]
    assert all(r["_id"].startswith("top-") for r in top)
    undated = [r for r in rows if r["band"] == "undated"]
    assert all(r["_id"].startswith("u-") for r in undated)
    below_floor = [_pair("u-low", 0.2, undated=True)]
    assert sample_bands(below_floor, DEFAULT_BANDS, 15, 42) == []


def test_only_requested_declared_tag():
    pool = [_pair("t", 0.95, "truth"), _pair("e", 0.95, "explains"), _pair("n", 0.95)]
    assert [r["_id"] for r in sample_bands(pool, DEFAULT_BANDS, 15, 42)] == ["n"]
    truth = sample_bands(pool, DEFAULT_BANDS, 15, 42, declared="truth")
    assert [(r["_id"], r["declared"]) for r in truth] == [("t", "truth")]


def test_out_outside_data_refused(tmp_path):
    with pytest.raises(SystemExit, match="data/"):
        script.check_out_path(tmp_path / "review" / "sample.jsonl")
    with pytest.raises(SystemExit, match="data/"):
        script.check_out_path(Path("GLEIF-Entities") / "sample.jsonl")
    script.check_out_path(tmp_path / "data" / "review" / "sample.jsonl")


def test_count_verdicts_by_band(tmp_path):
    rows = [
        {"band": "0.9+", "verdict": "real"},
        {"band": "0.9+", "verdict": "real"},
        {"band": "0.9+", "verdict": "look-alike"},
        {"band": "undated", "verdict": "explained-missed"},
        {"band": "undated", "verdict": None},
    ]
    path = tmp_path / "data" / "sample.jsonl"
    path.parent.mkdir()
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert script.count_verdicts(path) == {
        "0.9+": {"real": 2, "explained-missed": 0, "look-alike": 1, "unreviewed": 0},
        "undated": {"real": 0, "explained-missed": 1, "look-alike": 0, "unreviewed": 1},
    }


def test_unknown_verdict_refused(tmp_path):
    """A misspelt verdict dropped from every column would shrink the sample silently."""
    path = tmp_path / "sample.jsonl"
    path.write_text(json.dumps({"band": "0.9+", "verdict": "Real"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Real"):
        script.count_verdicts(path)


def test_redraw_over_reviewed_file_refused(tmp_path):
    """Redrawing over a reviewed file would replace hand verdicts with nulls."""
    path = tmp_path / "data" / "sample.jsonl"
    path.parent.mkdir()
    path.write_text(json.dumps({"band": "0.9+", "verdict": "real"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="1 verdict"):
        script.refuse_overwriting_verdicts(path)
    script.refuse_overwriting_verdicts(tmp_path / "data" / "absent.jsonl")


def _git_repo(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("*/data/\n", encoding="utf-8")
    return root


def test_out_must_be_ignored_by_git(tmp_path):
    """A data/ directory git does not ignore is refused; the repo's own rule decides.

    Run against a real temporary repository carrying the repo's `*/data/`
    rule, not a fake of the ignore check. The hole this closes is a nested
    data/ directory that pattern does not match, and only git's own matcher
    can say which paths it misses; a fake would merely restate this test's
    belief about gitignore semantics, and pass even if that belief were wrong.
    """
    repo = _git_repo(tmp_path / "repo")
    script.check_out_path(repo / "PROJ" / "data" / "review" / "s.jsonl", repo)
    with pytest.raises(SystemExit, match="does not ignore"):
        script.check_out_path(repo / "PROJ" / "sub" / "data" / "s.jsonl", repo)
    with pytest.raises(SystemExit, match="data/"):
        script.check_out_path(repo / "PROJ" / "s.jsonl", repo)
    # Outside the repository git can never offer the file for a commit.
    script.check_out_path(tmp_path / "elsewhere" / "data" / "s.jsonl", repo)


def test_half_selects_only_that_half():
    """--half keeps only pairs whose predecessor key split_half files there.

    Task 9 sets the verdicts against the report half's pairs_in_band, which
    the measurement counts by split_half of the predecessor key. A sample
    drawn from both halves would judge pairs those counts never include.
    """
    pairs = [_pair("k-{}".format(i), 0.95) for i in range(40)]
    for half in ("tune", "report"):
        kept = script.select_half(pairs, "predecessor", half)
        assert kept
        assert all(split_half(p["predecessor"]["entity_key"]) == half for p in kept)
    tune = script.select_half(pairs, "predecessor", "tune")
    report = script.select_half(pairs, "predecessor", "report")
    assert len(tune) + len(report) == len(pairs)
    assert script.select_half(pairs, "predecessor", None) == pairs
    keyless = [{**_pair("x", 0.95), "predecessor": {}}]
    with pytest.raises(ValueError):
        script.select_half(keyless, "predecessor", "report")


def _labelled(pair_id, labels, score=0.95):
    pair = _pair(pair_id, score)
    if labels is not None:
        pair["labels"] = labels
    return pair


def _label_pool():
    return [
        _labelled("plain-1", None),
        _labelled("plain-2", []),
        _labelled("series-1", ["gleif-name-series"]),
        _labelled("series-2", ["gleif-name-series", "other"]),
        _labelled("other-1", ["other"]),
        _labelled("bare-string", "gleif-name-series"),
    ]


def _ids(pairs):
    return {pair["_id"] for pair in pairs}


def test_skip_labeled_keeps_no_labelled_pair():
    kept = script.filter_by_label(_label_pool(), skip_labeled=True, label=None)
    assert _ids(kept) == {"plain-1", "plain-2"}


def test_label_keeps_only_pairs_carrying_it():
    kept = script.filter_by_label(_label_pool(), skip_labeled=False, label="gleif-name-series")
    assert _ids(kept) == {"series-1", "series-2", "bare-string"}


def test_a_string_labels_value_is_one_label_not_characters():
    pool = [_labelled("bare-string", "gleif-name-series")]
    assert script.filter_by_label(pool, False, "g") == []
    assert _ids(script.filter_by_label(pool, False, "gleif-name-series")) == {"bare-string"}
    assert script.filter_by_label(pool, True, None) == []


# What sample_bands(_pool(), DEFAULT_BANDS, 5, 42) drew at 3f6c445, before
# labels existed. Literal rather than recomputed, so a change to the draw
# itself fails here instead of moving both sides of the comparison at once.
_DRAW_BEFORE_LABELS = [
    "low-66", "low-123", "low-103", "low-9", "low-161",
    "mid-1", "mid-4", "mid-0", "mid-2", "mid-3",
    "top-8", "top-3", "top-1", "top-0", "top-10",
]


def test_no_filter_draws_exactly_what_it_did_before_labels():
    pool = _pool()
    assert script.filter_by_label(pool, skip_labeled=False, label=None) is pool
    through_filter = sample_bands(
        script.filter_by_label(pool, skip_labeled=False, label=None), DEFAULT_BANDS, 5, 42
    )
    assert [r["_id"] for r in through_filter] == _DRAW_BEFORE_LABELS


def test_rows_carry_labels_empty_when_the_pair_has_none():
    rows = sample_bands(_label_pool(), DEFAULT_BANDS, 10, 1)
    by_id = {row["_id"]: row["labels"] for row in rows}
    assert by_id["plain-1"] == []
    assert by_id["series-2"] == ["gleif-name-series", "other"]
    assert by_id["bare-string"] == ["gleif-name-series"]


def test_the_two_label_flags_are_mutually_exclusive(monkeypatch):
    monkeypatch.setattr(
        "sys.argv", ["x", "--skip-labeled", "--label", "gleif-name-series"]
    )
    with pytest.raises(SystemExit) as stop:
        script.main()
    assert stop.value.code == 2
