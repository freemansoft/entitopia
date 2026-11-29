"""The check script shows what name-variant rules would tag, before a re-sweep.

Failure prevented: a related-by-name rule shipped without knowing how many
registered successions it fires on. `classify` lets truth outrank explains, so
those hits are invisible in a sweep's tags; they are the only stand-in for the
undeclared real successions the rule would bury. The script counts each rule on
its own, by current declared tag and score band, so the operator can see them
and so a rule that fires on nothing is told apart from a missing rule.

Names are invented (ZORVEK, TALMIRA); no fixture may name a real company.
"""

import dataclasses

from matching.declared import DeclaredLinks, split_half
from matching.documents import ScoringContext
from scripts.check_name_variant_rules import BANDS, count_hits
from tests.test_declared_links import ns
from tests.test_name_variant_rule import LEGAL_FORMS, SERIES

CTX = ScoringContext()


def rules(*raw):
    block = ns(legal_forms=LEGAL_FORMS, rules=[ns(**r) for r in raw])
    return DeclaredLinks.from_config(ns(declared_links=block)).rules


def key_in(half, prefix):
    """An invented key whose predecessor half is known, so a test can pick it."""
    for i in range(1000):
        key = "{}{:03d}".format(prefix, i)
        if split_half(key) == half:
            return key
    raise AssertionError("no key found")


def make_pair(key, a, b, score, declared, city="Berlin", local=("x", "x")):
    return {
        "predecessor": {
            "entity_key": key,
            "LEGAL_NAME": a,
            "HQ_CITY": city,
            "HQ_LOCAL": local[0],
        },
        "successor": {
            "entity_key": "ZZZZ-S-" + key,
            "LEGAL_NAME": b,
            "HQ_CITY": city,
            "HQ_LOCAL": local[1],
        },
        "declared": declared,
        "total_score": score,
    }


def test_counts_by_rule_tag_and_band():
    tune_a = key_in("tune", "ZZZZA")
    tune_b = key_in("tune", "ZZZZB")
    tune_c = key_in("tune", "ZZZZC")
    report = key_in("report", "ZZZZR")
    pairs = [
        make_pair(tune_a, "ZORVEK 1", "ZORVEK 2", 0.96, "truth"),
        make_pair(tune_b, "ZORVEK 3", "ZORVEK 4", 0.91, "none"),
        make_pair(tune_c, "ZORVEK", "TALMIRA", 0.99, "none"),
        # Fires the series rule but sits in the other half.
        make_pair(report, "ZORVEK 5", "ZORVEK 6", 0.96, "none"),
    ]
    counts = count_hits(pairs, rules(SERIES), CTX, "tune")
    assert counts == {
        "series": {"truth": {"0.95+": 1}, "none": {"0.90-0.95": 1}},
    }
    both = count_hits(pairs, rules(SERIES), CTX, None)
    assert both["series"]["none"] == {"0.90-0.95": 1, "0.95+": 1}


def test_band_edges():
    assert BANDS == ("<0.70", "0.70-0.80", "0.80-0.90", "0.90-0.95", "0.95+")
    key = key_in("tune", "ZZZZE")
    for score, band in ((0.6999, "<0.70"), (0.70, "0.70-0.80"), (0.95, "0.95+")):
        pair = make_pair(key, "ZORVEK 1", "ZORVEK 2", score, "none")
        got = count_hits([pair], rules(SERIES), CTX, "tune")
        assert got == {"series": {"none": {band: 1}}}


def test_rule_with_no_hits_is_listed():
    """Zero is reported, not omitted: absence reads as a rule never run."""
    key = key_in("tune", "ZZZZF")
    pair = make_pair(key, "ZORVEK", "TALMIRA", 0.9, "none")
    assert count_hits([pair], rules(SERIES), CTX, "tune") == {"series": {}}


def test_same_field_override():
    key = key_in("tune", "ZZZZG")
    pair = make_pair(
        key, "ZORVEK 1", "ZORVEK 2", 0.8, "none", local=("ZORVEK-STRASSE 1", "TALMIRA-WEG 9")
    )
    town = rules(SERIES)
    street = [dataclasses.replace(r, same_field="HQ_LOCAL") for r in town]
    assert count_hits([pair], town, CTX, "tune")["series"]["none"] == {"0.80-0.90": 1}
    assert count_hits([pair], street, CTX, "tune") == {"series": {}}
    overridden = count_hits([pair], town, CTX, "tune", same_field="HQ_LOCAL")
    assert overridden == {"series": {}}


def test_review_rows_count_by_verdict():
    key = key_in("tune", "ZZZZH")
    row = make_pair(key, "ZORVEK 1", "ZORVEK 2", 0.85, "none")
    row["verdict"] = "real"
    got = count_hits([row], rules(SERIES), CTX, "tune", tag_field="verdict")
    assert got == {"series": {"real": {"0.80-0.90": 1}}}
