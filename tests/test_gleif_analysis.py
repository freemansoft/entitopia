"""Analyzer-level guards for the German and Italian additions to GLEIF-Entities' index settings.

The GLEIF index serves every country from one set of analyzers, which were
first measured on US names and addresses. Two German gaps were measured on
2026-11-27 (GLEIF-Entities README, "German sweeps"), and the Italian legal
forms and `in liquidazione` on 2026-11-28 ("Italian sweeps"):

- German legal forms and filler words (`mbH`, `UG (haftungsbeschränkt)`,
  `e.V.`, `und`) were not stopped. Every German name carried them into its
  phonetic codes, so unrelated German entities scored as alike.
- A German street name carries its suffix inside one word, spelled
  `Straße`, `Strasse` or `Str.`. The US suffix rules never fold those, so one
  headquarters written two ways compared as two streets. 190 German
  registered successions match exactly only once the spellings are folded.

Both live in Elasticsearch configuration, so a Python-level test cannot see
them break: the address and name signals compare whatever tokens they are
handed, and a sweep run on a broken analyzer logs success. The US cases pin
that the folding leaves US streets as they were.

Skipped rather than failed when Elasticsearch is unreachable, like
tests/test_street_analysis.py.
"""

import json

import pytest
from elasticsearch import Elasticsearch

SETTINGS_PATH = "GLEIF-Entities/configuration/entities/index-settings.json"
TEST_INDEX = "test-gleif-analysis"


@pytest.fixture(scope="module")
def es_index():
    with open(SETTINGS_PATH) as handle:
        settings = json.load(handle)["settings"]
    client = Elasticsearch(
        hosts=[{"host": "localhost", "port": 9200, "scheme": "http"}],
        request_timeout=30,
    )
    try:
        reachable = client.ping()
    except Exception:
        reachable = False
    if not reachable:
        pytest.skip("Elasticsearch is not reachable on localhost:9200")
    client.options(ignore_status=404).indices.delete(index=TEST_INDEX)
    client.indices.create(index=TEST_INDEX, settings=settings)
    yield client
    client.options(ignore_status=404).indices.delete(index=TEST_INDEX)


def tokens(client, analyzer, text):
    response = client.indices.analyze(index=TEST_INDEX, analyzer=analyzer, text=text)
    return [token["token"] for token in response["tokens"]]


@pytest.mark.parametrize("analyzer", ["street_clean", "street_tokens", "street_local_tokens"])
@pytest.mark.parametrize(
    "spellings",
    [
        ("Hauptstraße 5", "Hauptstrasse 5", "Hauptstr. 5", "HAUPTSTR 5"),
        ("Berliner Straße 12", "Berliner Strasse 12", "Berliner Str. 12"),
    ],
)
def test_german_street_suffix_spellings_fold_together(es_index, analyzer, spellings):
    produced = {tuple(tokens(es_index, analyzer, text)) for text in spellings}
    assert len(produced) == 1, produced


# The US rows pin that the German fold left US streets alone. The German row
# pins where the fold lands: a standalone `Straße` becomes `str`, which the US
# suffix rules already map to `street`, so both countries share one word.
@pytest.mark.parametrize(
    "text, expected",
    [
        ("100 Main St", ["100", "main", "street"]),
        ("100 Main Street", ["100", "main", "street"]),
        ("1 Astor Place", ["1", "astor", "place"]),
        ("Berliner Straße 12", ["berliner", "street", "12"]),
    ],
)
def test_street_tokens_are_canonical(es_index, text, expected):
    assert tokens(es_index, "street_tokens", text) == expected


@pytest.mark.parametrize(
    "name",
    [
        "mbH",
        "UG (haftungsbeschränkt)",
        "e.V.",
        "GbR",
        "eG",
        "AG",
        "Gesellschaft mit beschränkter Haftung",
        "und für der",
        "in liquidazione",
        "S.p.A.",
        "SpA",
        "S.a.s.",
        "S.n.c.",
        "società a responsabilità limitata semplificata",
        "Società Cooperativa Agricola",
        "Immobiliare Costruzioni Italia",
        "e C. per la del",
        "Banca",
        "Fondazione",
    ],
)
@pytest.mark.parametrize("analyzer", ["name_phonetic", "name_phonetic_bm"])
def test_legal_forms_and_fillers_are_stopped(es_index, analyzer, name):
    assert tokens(es_index, analyzer, name) == []


# The distinctive word must be all that is left, so one company written under
# several legal forms keeps identical codes. The Italian row carries
# `in liquidazione`: 21% of the Italian population's names end in it while the
# company is wound up, and its successor is registered without it. Compared as
# sets because the partnership form repeats the partner's name.
@pytest.mark.parametrize(
    "variants",
    [
        ("Quuxwerk GmbH", "Quuxwerk UG (haftungsbeschränkt)", "Quuxwerk mbH", "Quuxwerk AG"),
        (
            "Quuxwerk S.r.l.",
            "Quuxwerk S.r.l. in liquidazione",
            "Quuxwerk S.p.A.",
            "Quuxwerk S.n.c. di Quuxwerk & C.",
        ),
    ],
    ids=["german", "italian"],
)
def test_legal_form_variants_share_phonetic_codes(es_index, variants):
    codes = {frozenset(tokens(es_index, "name_phonetic", name)) for name in variants}
    assert len(codes) == 1, codes
