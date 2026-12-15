"""A name-variant rule labels two differently named records as related.

Failure prevented: a related-by-name rule that fires on a legal-form change or
on an identical name labels an undeclared real succession as related, and a
reader who skips labelled pairs never sees it, while every phase still logs
success. These tests pin what must not fire (a legal-form change, identical
names, another town, no town, a name made only of variant words) as firmly as
what must.

A second failure: the rule was first written with role `explains`, which takes
the pair off the reading list. A name shape cannot tell a related company from
a merger inside one group, so that version would have hidden successions. The
tests pin that a name-variant rule may only label, and that a label never
changes the pair's tag.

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
    "role": "label",
    "kind": "name-variant",
    "field": "LEGAL_NAME",
    "same_field": "HQ_CITY",
    "variant_regex": r"\d+[a-z]?|[ivx]+|[a-z]",
}
ROLE = {
    "name": "role",
    "role": "label",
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


def labels(a, b, *rules, **kw):
    pred, cand = pair(a, b, **kw)
    return links(*(rules or (SERIES, ROLE))).labels(pred, cand, CTX)


def test_series_names_in_one_town_are_labelled():
    assert labels("ZORVEK Fund II GmbH", "ZORVEK Fund III GmbH") == ["series"]


def test_role_word_names_in_one_town_are_labelled():
    assert labels("ZORVEK GmbH", "ZORVEK Holding GmbH") == ["role"]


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
    assert labels(a, b) == []


@pytest.mark.parametrize(
    "a,b",
    [
        ("ZORVEK Fund I, L.P.", "ZORVEK Fund II, L.P."),
        ("ZORVEK V S.p.A.", "ZORVEK VI S.p.A."),
        ("ZORVEK Fund A L.P.", "ZORVEK Fund B L.P."),
    ],
    ids=["roman-before-lp", "roman-before-spa", "letter-before-lp"],
)
def test_series_token_beside_a_dotted_legal_form_is_labelled(a, b):
    """A one-character series token must not fuse into the dotted form after it.

    Joining single letters once the dots were gone turned `Fund I, L.P.` into
    `fund ilp` beside `fund ii lp`, so the commonest US fund-series shape went
    unlabelled and a reader skipping labels was handed it as a possible
    succession. The dotted form must fold to one word on its own first.
    """
    assert labels(a, b) == ["series"]


def test_other_town_is_not_labelled():
    assert labels("ZORVEK GmbH", "ZORVEK Holding GmbH", city_b="Hamburg") == []


def test_blank_or_missing_town_never_fires():
    assert labels("ZORVEK GmbH", "ZORVEK Holding GmbH", city_a="", city_b="") == []
    left = EntityDoc("L1", {"LEGAL_NAME": "ZORVEK GmbH"})
    right = EntityDoc("L2", {"LEGAL_NAME": "ZORVEK Holding GmbH"})
    assert links(SERIES, ROLE).labels(left, right, CTX) == []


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
    assert labels(a, b, rule) == []


def test_accents_and_case_fold_together():
    pred, cand = pair("Società ZORVEK Holding", "SOCIETA ZORVEK")
    got = links(ROLE, legal_forms=[*LEGAL_FORMS, "societa"]).labels(pred, cand, CTX)
    assert got == ["role"]


def test_list_valued_name_is_read():
    pred = EntityDoc("L1", {"LEGAL_NAME": ["ZORVEK Holding GmbH"], "HQ_CITY": "Berlin"})
    cand = EntityDoc("L2", {"LEGAL_NAME": "ZORVEK GmbH", "HQ_CITY": "Berlin"})
    assert links(ROLE).labels(pred, cand, CTX) == ["role"]


def test_a_label_never_changes_the_tag():
    """A label is written beside the tag, never instead of it.

    If a firing label rule changed `declared`, the pair would leave the reading
    list exactly as the rejected `explains` version did. A registered
    succession must keep its label too, since counting labelled truth pairs is
    how the measurement shows what a reader skipping labels would miss.
    """
    pred, cand = pair("ZORVEK GmbH", "ZORVEK Holding GmbH")
    only_label = links(ROLE)
    assert only_label.classify(pred, cand, CTX) == ("none", None)
    assert only_label.labels(pred, cand, CTX) == ["role"]

    pred = EntityDoc(
        "L1",
        {"LEGAL_NAME": "ZORVEK GmbH", "HQ_CITY": "Berlin", "SUCCESSOR_LEI": "L2"},
    )
    with_truth = links(ROLE, SUCCESSOR)
    assert with_truth.classify(pred, cand, CTX) == ("truth", "successor")
    assert with_truth.labels(pred, cand, CTX) == ["role"]


def test_labels_come_in_rule_order():
    # Config order, so a pair's labels are the same on every run and a reader
    # filtering on one label sees a stable list.
    both = {**ROLE, "name": "role-2"}
    pred, cand = pair("ZORVEK GmbH", "ZORVEK Holding GmbH")
    assert links(both, ROLE).labels(pred, cand, CTX) == ["role-2", "role"]


def test_a_name_variant_rule_cannot_explain():
    with pytest.raises(ValueError, match=r"'role'.*may only label"):
        links({**ROLE, "role": "explains"})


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
    got = labels("ZORVEK GmbH", "ZORVEK Holding GmbH", city_a="München", city_b="MUNCHEN")
    assert got == ["role"]


@pytest.mark.parametrize("entry", ["holding company", "...", ""], ids=["two", "none", "blank"])
def test_variant_word_that_cannot_match_a_single_word_is_refused(entry):
    with pytest.raises(ValueError, match="exactly one word"):
        links({**ROLE, "variant_words": ["holding", entry]})
