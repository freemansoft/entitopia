"""A name-variant rule tags two differently named records as related.

Failure prevented: a related-by-name rule that fires on a legal-form change or
on an identical name tags an undeclared real succession `explains`. That
removes it from the only list where a person would find it, while every phase
still logs success. These tests pin what must not fire (a legal-form change,
identical names, another town, no town, a name made only of variant words) as
firmly as what must.

Names are invented (ZORVEK); no fixture may name a real company.
"""

import pytest

from matching.declared import DeclaredLinks
from matching.documents import EntityDoc, ScoringContext
from tests.test_declared_links import _Es, ns
from utils import config_liveness

CTX = ScoringContext()
LEGAL_FORMS = ["gmbh", "ag", "s.r.l.", "spa", "s.p.a.", "in liquidazione", "co", "kg"]
SERIES = {
    "name": "series",
    "role": "explains",
    "kind": "name-variant",
    "field": "LEGAL_NAME",
    "same_field": "HQ_CITY",
    "variant_regex": r"\d+[a-z]?|[ivx]+|[a-z]",
}
ROLE = {
    "name": "role",
    "role": "explains",
    "kind": "name-variant",
    "field": "LEGAL_NAME",
    "same_field": "HQ_CITY",
    "variant_words": ["holding", "verwaltungs"],
}
SUCCESSOR = {
    "name": "successor",
    "role": "truth",
    "kind": "key",
    "field": "SUCCESSOR_LEI",
}


def links(*rules, legal_forms=LEGAL_FORMS):
    block = ns(legal_forms=legal_forms, rules=[ns(**r) for r in rules])
    return DeclaredLinks.from_config(ns(declared_links=block))


def pair(a, b, city_a="Berlin", city_b="Berlin"):
    left = {"LEGAL_NAME": a, "HQ_CITY": city_a}
    right = {"LEGAL_NAME": b, "HQ_CITY": city_b}
    return EntityDoc("L1", left), EntityDoc("L2", right)


def classify(a, b, *rules, **kw):
    pred, cand = pair(a, b, **kw)
    return links(*(rules or (SERIES, ROLE))).classify(pred, cand, CTX)


def test_series_names_in_one_town_are_explained():
    assert classify("ZORVEK Fund II GmbH", "ZORVEK Fund III GmbH") == (
        "explains",
        "series",
    )


def test_role_word_names_in_one_town_are_explained():
    assert classify("ZORVEK GmbH", "ZORVEK Holding GmbH") == ("explains", "role")


@pytest.mark.parametrize(
    "a,b",
    [
        ("ZORVEK GmbH", "ZORVEK AG"),
        ("ZORVEK S.r.l. in liquidazione", "ZORVEK S.r.l."),
        ("ZORVEK SpA", "ZORVEK S.p.A."),
        ("ZORVEK e.K.", "ZORVEK GmbH"),
        ("ZORVEK GmbH", "ZORVEK GmbH"),
    ],
)
def test_legal_form_change_is_not_a_variant(a, b):
    assert classify(a, b) == ("none", None)


def test_other_town_is_not_explained():
    got = classify("ZORVEK GmbH", "ZORVEK Holding GmbH", city_b="Hamburg")
    assert got == ("none", None)


def test_blank_or_missing_town_never_fires():
    assert classify("ZORVEK GmbH", "ZORVEK Holding GmbH", city_a="", city_b="") == (
        "none",
        None,
    )
    left = EntityDoc("L1", {"LEGAL_NAME": "ZORVEK GmbH"})
    right = EntityDoc("L2", {"LEGAL_NAME": "ZORVEK Holding GmbH"})
    assert links(SERIES, ROLE).classify(left, right, CTX) == ("none", None)


@pytest.mark.parametrize(
    "rule,a,b",
    [
        (ROLE, "Holding GmbH", "Holding II GmbH"),
        (ROLE, "Holding GmbH", "Verwaltungs GmbH"),
        (SERIES, "II GmbH", "III GmbH"),
        (ROLE, "II GmbH", "III GmbH"),
        (SERIES, "II GmbH", "IV GmbH"),
    ],
    ids=["role-holding", "role-only-role-words", "series-numerals", "role-numerals", "series-numerals-2"],
)
def test_name_of_only_variant_words_never_fires(rule, a, b):
    # The pair under the series rule is `II` against `III`, not the brief's
    # `Holding` pair: `holding` is a role word, so the series rule rightly keeps
    # it as a base word and `Holding GmbH`/`Holding II GmbH` is a series pair.
    assert classify(a, b, rule) == ("none", None)


def test_accents_and_case_fold_together():
    pred, cand = pair("Società ZORVEK Holding", "SOCIETA ZORVEK")
    got = links(ROLE, legal_forms=[*LEGAL_FORMS, "societa"]).classify(pred, cand, CTX)
    assert got[0] == "explains"


def test_list_valued_name_is_read():
    pred = EntityDoc("L1", {"LEGAL_NAME": ["ZORVEK Holding GmbH"], "HQ_CITY": "Berlin"})
    cand = EntityDoc("L2", {"LEGAL_NAME": "ZORVEK GmbH", "HQ_CITY": "Berlin"})
    assert links(ROLE).classify(pred, cand, CTX)[0] == "explains"


def test_truth_still_outranks_a_name_variant():
    pred = EntityDoc(
        "L1",
        {"LEGAL_NAME": "ZORVEK GmbH", "HQ_CITY": "Berlin", "SUCCESSOR_LEI": "L2"},
    )
    cand = EntityDoc(
        "L2", {"LEGAL_NAME": "ZORVEK Holding GmbH", "HQ_CITY": "Berlin"}
    )
    got = links(ROLE, SUCCESSOR).classify(pred, cand, CTX)
    assert got == ("truth", "successor")


@pytest.mark.parametrize(
    "override,message",
    [
        ({"role": "truth"}, "cannot be truth"),
        ({"reverse": True}, "no direction"),
        ({"same_field": None}, "needs same_field"),
        ({"variant_words": None}, "variant_words or variant_regex"),
        ({"variant_regex": "("}, "variant_regex does not compile"),
    ],
    ids=["truth", "reverse", "no-same-field", "no-variants", "bad-regex"],
)
def test_name_variant_load_refusals(override, message):
    rule = {k: v for k, v in {**ROLE, **override}.items() if v is not None}
    with pytest.raises(ValueError, match=message):
        links(rule)


def test_liveness_reports_missing_same_field():
    raw = {
        "source_index": "i",
        "entity": {"key": "LEI"},
        "declared_links": {"rules": [{**ROLE, "same_field": "HQ_GONE"}]},
    }
    assert any("HQ_GONE" in e for e in config_liveness.check(_Es(), raw, "t"))


def test_town_folds_case_and_accents():
    got = classify("ZORVEK GmbH", "ZORVEK Holding GmbH", city_a="München", city_b="MUNCHEN")
    assert got == ("explains", "role")


@pytest.mark.parametrize("entry", ["holding company", "...", ""], ids=["two", "none", "blank"])
def test_variant_word_that_cannot_match_a_single_word_is_refused(entry):
    with pytest.raises(ValueError, match="exactly one word"):
        links({**ROLE, "variant_words": ["holding", entry]})
