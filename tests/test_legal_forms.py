"""A shared legal form must never count as name evidence.

`name-token` compares the `clean` subfield, and `name_clean` has no stop
filter, so "GmbH", "LLC" or the letters of "S.r.l." reached the overlap as
ordinary words. Two unrelated companies whose names shared nothing but their
legal form scored name credit for it. Measured 2026-11-29 on the GLEIF
absorption sweeps' tune half: a pair matching on an exact headquarters address
alone totals 0.243, and the shared legal form lifted many such pairs to 0.28 to
0.34. Nothing in a run showed it; the pair simply carried a name contribution
that meant "both are limited companies".

The phonetic arms never had the problem, because their analyzers stop legal
forms before encoding. `name-token` now drops the forms its config lists from
both names before comparing them, so a legal form can neither create a match
nor be the only name evidence a pair has. A name that is nothing but a legal
form is not evaluable (None), the same as an absent name.

The forms each population must cover are written here, not read from the
config under test, so a config edited to drop one fails rather than redefining
what is expected.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from matching.documents import EntityDoc, ScoringContext
from matching.signals import build_signal
from matching.tokens import parse_legal_forms, strip_legal_forms
from utils import config_schema

REPO = Path(__file__).parent.parent

# The legal forms each population's names carry, as `name_clean` tokenizes them
# (folded, punctuation split, so "S.r.l." arrives as the letters s, r, l).
US_FORMS = ["llc", "l l c", "inc", "corp", "corporation", "co", "company", "ltd", "limited", "lp", "l p", "llp", "pllc", "plc"]
DE_FORMS = ["gmbh", "mbh", "g m b h", "ag", "kg", "co kg", "kgaa", "ohg", "gbr", "ug", "haftungsbeschrankt", "e v", "eg", "se"]
IT_FORMS = ["srl", "s r l", "srls", "spa", "s p a", "sas", "s a s", "snc", "s n c", "scrl", "s s"]
BANK_FORMS = ["n a", "national association", "fsb", "f s b", "ssb", "inc", "co", "company"]
HOSPITAL_FORMS = ["inc", "llc", "lp", "corp", "corporation", "co", "company", "ltd", "pc", "pllc"]

# Every shipped config holding a name-token signal, and the forms it must drop.
# The GLEIF country sweeps share one list: tests/test_gleif_configs.py requires
# each to be the US sweep with only the country changed.
GLEIF_FORMS = US_FORMS + DE_FORMS + IT_FORMS
SHIPPED = {
    "CMS-Providers/configuration/hospital-duplicates/entity-match.json": HOSPITAL_FORMS,
    "DOT-Commercial/configuration/chameleon-detection/entity-match.json": US_FORMS,
    "FDIC-Banks/configuration/bank-absorption/entity-match.json": BANK_FORMS,
    "FDIC-Banks/configuration/bank-reappearance/entity-match.json": BANK_FORMS,
    "GLEIF-Entities/configuration/lei-absorption/entity-match.json": GLEIF_FORMS,
    "GLEIF-Entities/configuration/lei-absorption-de/entity-match.json": GLEIF_FORMS,
    "GLEIF-Entities/configuration/lei-absorption-it/entity-match.json": GLEIF_FORMS,
    "GLEIF-Entities/configuration/lei-reappearance/entity-match.json": GLEIF_FORMS,
    "GLEIF-Entities/configuration/lei-reappearance-de/entity-match.json": GLEIF_FORMS,
    "GLEIF-Entities/configuration/lei-reappearance-it/entity-match.json": GLEIF_FORMS,
}


def token_signal(forms, **extra):
    return build_signal(
        SimpleNamespace(
            type="name-token",
            weight=0.24,
            fields=["legal_name"],
            subfield="clean",
            legal_forms=forms,
            **extra,
        )
    )


def doc(*tokens):
    return EntityDoc(entity_key="x", source={}, tokens={"legal_name.clean": set(tokens)})


def shapes(form):
    """The token sets a form arrives as: dotted (one token) and, when unambiguous, spaced."""
    yield {form}
    words = form.split()
    if len(words) > 1 and len(set(words)) == len(words):
        yield set(words)


def test_names_sharing_only_a_legal_form_score_zero():
    signal = token_signal(["gmbh"])
    assert signal.score(doc("alpha", "gmbh"), doc("omega", "gmbh"), ScoringContext()) == 0.0


def test_a_name_that_is_only_a_legal_form_is_not_evaluable():
    signal = token_signal(["llc"])
    assert signal.score(doc("llc"), doc("omega", "llc"), ScoringContext()) is None


def test_a_change_of_legal_form_alone_keeps_the_full_name_match():
    # A conversion (GmbH to AG) keeps the company's name; the differing forms
    # used to dilute it to 0.42.
    signal = token_signal(["gmbh", "ag"])
    assert signal.score(doc("alpha", "gmbh"), doc("alpha", "ag"), ScoringContext()) == 1.0


def test_a_dotted_form_arrives_as_one_token_and_is_dropped():
    # name_clean turns a trailing "S.r.l." into the single token "s r l".
    assert strip_legal_forms({"alpha", "s r l"}, parse_legal_forms(["S.r.l."])) == {"alpha"}


def test_a_spaced_form_is_dropped_only_when_all_its_letters_are_present():
    forms = parse_legal_forms(["S.r.l."])
    assert strip_legal_forms({"alpha", "s", "r", "l"}, forms) == {"alpha"}
    # A lone initial is a name word, not a legal form.
    assert strip_legal_forms({"alpha", "s"}, forms) == {"alpha", "s"}


def test_a_form_repeating_a_letter_never_strips_initials():
    # "s a s" as a set is {s, a}; matching it word by word would strip the
    # initials of "S. A. Alpha".
    forms = parse_legal_forms(["s a s"])
    assert strip_legal_forms({"s", "a", "alpha"}, forms) == {"s", "a", "alpha"}
    assert strip_legal_forms({"s a s", "alpha"}, forms) == {"alpha"}


def test_forms_are_folded_like_name_clean():
    forms = parse_legal_forms(["GmbH & Co. KG", "Società"])
    assert strip_legal_forms({"alpha", "gmbh", "co", "kg", "societa"}, forms) == {"alpha"}


def test_overlapping_forms_are_matched_against_the_original_name():
    # "s p a" and "s r l" share a letter. Matching each against what an earlier
    # form left would make the result depend on list order.
    name = {"alpha", "s", "p", "a", "r", "l"}
    one = strip_legal_forms(name, parse_legal_forms(["s p a", "s r l"]))
    two = strip_legal_forms(name, parse_legal_forms(["s r l", "s p a"]))
    assert one == two == {"alpha"}


def test_fuzzy_matching_cannot_pair_two_legal_forms():
    # gmbh and mbh are one edit apart, inside the AUTO budget.
    signal = token_signal(["gmbh", "mbh"], fuzzy_edits="AUTO")
    assert signal.score(doc("alpha", "gmbh"), doc("omega", "mbh"), ScoringContext()) == 0.0


def test_an_empty_form_is_refused_when_built():
    with pytest.raises(ValueError, match="legal_forms"):
        token_signal(["gmbh", " . "])


def test_a_phonetic_signal_refuses_legal_forms():
    # Phonetic tokens are sound codes, not words; the phonetic analyzers stop
    # legal forms before encoding.
    with pytest.raises(ValueError, match="legal_forms"):
        build_signal(
            SimpleNamespace(
                type="name-phonetic",
                weight=0.3,
                fields=["legal_name"],
                subfield="phonetic",
                legal_forms=["gmbh"],
            )
        )


def test_the_schema_allows_legal_forms_on_name_token_only():
    raw = json.loads((REPO / "GLEIF-Entities/configuration/lei-absorption/entity-match.json").read_text())
    phonetic = next(s for s in raw["signals"] if s["type"] == "name-phonetic")
    phonetic["legal_forms"] = ["gmbh"]
    assert config_schema.validate_mapping("entity-match", raw, "mutated")


@pytest.mark.parametrize(("path", "expected"), sorted(SHIPPED.items()))
def test_every_shipped_name_token_signal_drops_its_populations_legal_forms(path, expected):
    config = json.loads((REPO / path).read_text())
    token_signals = [s for s in config["signals"] if s["type"] == "name-token"]
    assert token_signals, f"{path} has no name-token signal; update SHIPPED"
    for raw in token_signals:
        signal = build_signal(json.loads(json.dumps(raw), object_hook=lambda d: SimpleNamespace(**d)))
        field = raw["fields"][0]
        key = f"{field}.{raw['subfield']}"
        for form in expected:
            for tokens in shapes(form):
                pred = EntityDoc("p", {}, {key: {"alpha", *tokens}})
                cand = EntityDoc("c", {}, {key: {"omega", *tokens}})
                assert signal.score(pred, cand, ScoringContext()) == 0.0, f"{path}: {tokens} still counts"


def test_every_shipped_name_token_config_is_listed():
    found = {
        str(path.relative_to(REPO))
        for path in REPO.glob("*/configuration/*/entity-match.json")
        if any(s["type"] == "name-token" for s in json.loads(path.read_text())["signals"])
    }
    assert found == set(SHIPPED)


# The phonetic arms cannot take a word list, so their analyzers' stop filters
# must drop the same forms. Without this a pair sharing only "LLP" still gets
# phonetic name credit, which is the failure this module exists to prevent.


def _phonetic_stopwords(path, config):
    """Stopwords each phonetic arm's analyzer applies, read from the shipped source settings.

    Derived from the mappings rather than named here, so a phonetic subfield
    moved to another analyzer is checked against that analyzer's filters.
    """
    step = config["source_index"].rsplit("-", 1)[0]
    base = REPO / Path(path).parts[0] / "configuration" / step
    properties = json.loads((base / "index-mappings.json").read_text())["mappings"]["properties"]
    analysis = json.loads((base / "index-settings.json").read_text())["settings"]["index"]["analysis"]
    out = {}
    for signal in config["signals"]:
        if signal["type"] != "name-phonetic":
            continue
        for field in signal["fields"]:
            analyzer = properties[field]["fields"][signal["subfield"]]["analyzer"]
            stops = set()
            for name in analysis["analyzer"][analyzer]["filter"]:
                spec = analysis.get("filter", {}).get(name, {})
                if spec.get("type") == "stop":
                    stops |= {w.lower() for w in spec["stopwords"]}
            out[f"{field}.{signal['subfield']}"] = stops
    return out


def required_stopwords(form):
    """The stop-filter entries that keep a legal form out of a phonetic token stream.

    A dotted form ("s r l", "co kg") arrives as one token, so it is stopped
    whole; stopping its letters one by one would delete initials. Any other
    form arrives as separate words, each of which would be encoded, so every
    word must be stopped.
    """
    words = form.split()
    if len(words) > 1 and all(len(w) <= 2 for w in words):
        return {form}
    return set(words)


@pytest.mark.parametrize("path", sorted(SHIPPED))
def test_phonetic_stop_filters_drop_every_listed_legal_form(path):
    config = json.loads((REPO / path).read_text())
    forms = next(s for s in config["signals"] if s["type"] == "name-token")["legal_forms"]
    for subfield, stops in _phonetic_stopwords(path, config).items():
        missing = sorted({w for form in forms for w in required_stopwords(form)} - stops)
        assert not missing, f"{path}: {subfield} still encodes {missing}"
