"""Guards the GLEIF sweeps' population and declared rules against silent drift.

A duplicate registration read as a succession inflates recall with pairs that
are one entity: GLEIF marks the second registration of one legal entity
`DUPLICATE` and has it name the surviving LEI as its successor, so the two
share a name and score as the easiest recall there is. A fund or a branch read
as a predecessor floods the sweep with entities that have no successor in the
corporate sense. A registered agent's address on a legal-address signal links
every client of that agent, because tens of thousands of US entities carry one
filing service's street as their legal address. None of these shows in a run's
log: the sweep completes and its counts look plausible.

A third guard covers retrieval. The reappearance sweep's recall gain at R3
rests on `hq-street-seed`, an `address` signal at weight 0 that exists only to
seed candidates on street words. It seeds because `CandidateFinder` selects
seed signals by signal type, not by name. Seeding by name, or deleting the
apparently unused zero-weight signal, would leave the sweep running and
logging success with its tuned recall quietly gone.

The country sweeps (`-de` for Germany, `-it` for Italy) measure how the
US-tuned configuration carries to another country, so each must stay the US
configuration with only the country changed. A country config tuned or edited
on its own would make the README's comparison between countries measure two
configurations instead, and nothing in a run would show it. That one test is
also what guards the country configs' population, declared rules and address
limits: the per-rule tests below run on the US sweeps only, because a country
config that equals its US one cannot fail them differently.

The expected exclusions are written here from the decision the README records
("Decisions from the profile"), never read from the config under test, so a
config edited to drop one fails rather than redefining what is expected.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from matching.candidates import CandidateFinder
from matching.declared import DeclaredLinks
from matching.documents import EntityDoc, ScoringContext
from matching.name_variants import fold_words
from matching.population import PopulationSelector
from matching.signals import build_signal
from utils import file_utils

SWEEPS = ("lei-reappearance", "lei-absorption")

# From GLEIF-Entities/README.md, "Decisions from the profile": FUND and BRANCH
# are 25.5% of US inactive records, and 6,527 records are DUPLICATE
# registrations naming the LEI they duplicate as their successor.
EXPECTED_EXCLUSIONS = {
    ("CATEGORY", "FUND"),
    ("CATEGORY", "BRANCH"),
    ("REGISTRATION_STATUS", "DUPLICATE"),
}


# Fields carrying the legal (registered) address. A registered agent's street
# sits on tens of thousands of US legal addresses ("Shared legal addresses" in
# the README); the headquarters fields are what the address signal reads.
LEGAL_ADDRESS_FIELDS = {"LEGAL_STREET", "LEGAL_LOCAL", "LEGAL_CITY", "LEGAL_POSTAL"}


def _load(step):
    path = Path("GLEIF-Entities") / "configuration" / step / "entity-match.json"
    return file_utils.load_from_file(str(path))


def _terms(query, negated=False):
    """(field, value, negated) for every term clause, however deeply nested.

    Walked rather than compared to a literal so the test pins what the
    population means (which values are required and which excluded), leaving
    the exact nesting to test_population's shipped-query pins.
    """
    if isinstance(query, dict):
        for key, value in query.items():
            if key == "term":
                (field, term_value), = value.items()
                yield field, term_value, negated
            elif key == "must_not":
                for clause in value:
                    yield from _terms(clause, not negated)
            else:
                yield from _terms(value, negated)
    elif isinstance(query, list):
        for item in query:
            yield from _terms(item, negated)


@pytest.mark.parametrize("step", SWEEPS)
def test_population_excludes_what_profiling_found(step):
    config = _load(step)
    query = PopulationSelector(None, "entities-000001", config.population).build_query()
    terms = list(_terms(query))
    required = {(f, v) for f, v, negated in terms if not negated}
    excluded = {(f, v) for f, v, negated in terms if negated}
    assert required == {("ENTITY_STATUS", "INACTIVE"), ("LEGAL_COUNTRY", "US")}
    assert excluded == EXPECTED_EXCLUSIONS


@pytest.mark.parametrize("step", SWEEPS)
def test_only_truth_rule_is_the_successor(step):
    block = _load(step).declared_links
    truth = [r for r in block.rules if r.role == "truth"]
    assert len(truth) == 1
    (rule,) = truth
    assert rule.kind == "key"
    assert rule.field == "SUCCESSOR_LEI"
    assert not getattr(rule, "reverse", False)
    # GLEIF records a successor only when the filer reports one; an unlinked
    # pair may still be a real succession, so precision must not count it as
    # a false match.
    assert block.complete_truth is False


# Location key the name-variant rules read as "same place": street line and
# town, which keeps most of the related rows the town alone catches while
# labelling fewer unrelated pairs. Only this constant changes if that moves.
NAME_VARIANT_LOCATION = "HQ_LOCAL"


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("ZORVEK Fund II", "ZORVEK Fund III", ["gleif-name-series"]),
        # The US limited-partnership series: a lone `I` beside a dotted form.
        ("ZORVEK Fund I, L.P.", "ZORVEK Fund II, L.P.", ["gleif-name-series"]),
        ("ZORVEK GmbH", "ZORVEK Holding GmbH", ["gleif-name-role-word"]),
        ("ZORVEK GmbH", "ZORVEK AG", []),
        ("ZORVEK S.r.l. in liquidazione", "ZORVEK S.r.l.", []),
        # Stiftung and Trust are legal forms, not role words: a swap between
        # them and a company form is a re-registration and must stay unlabelled.
        ("ZORVEK Stiftung", "ZORVEK GmbH", []),
        ("ZORVEK Trust", "ZORVEK LLC", []),
        # A spelled-out Italian form keeps its preposition `a` when only the
        # words around it are listed, and the series rule then reads that `a`
        # as a fund letter. Two registered-looking re-registrations in the
        # 0.95 re-read were labelled this way before the whole phrases were
        # listed.
        (
            "ZORVEK Societa Consortile a Responsabilita Limitata",
            "ZORVEK S.r.l.",
            [],
        ),
        ("ZORVEK Società consortile per azioni", "ZORVEK S.p.A.", []),
        ("ZORVEK Società cooperativa a r.l.", "ZORVEK S.r.l.", []),
        # Accepted deliberately: the names differ by a role word, whatever the
        # legal forms do.
        ("ZORVEK GmbH", "ZORVEK Holding AG", ["gleif-name-role-word"]),
    ],
)
@pytest.mark.parametrize("step", SWEEPS)
def test_name_variant_rules_label_related_names_and_spare_legal_form_changes(
    step, left, right, expected
):
    """Guards the shipped name-variant word lists and their role.

    The two rules label same-place pairs whose names differ only by a series
    number or a role word, so a reader can choose to skip them. A legal-form
    change (GmbH to AG, or dropping "in liquidazione") is how a company
    re-registers after a restructuring, so it must stay unlabelled. A list
    edit that put a legal form into a variant list, or that let an identical
    name fire, would quietly label real successions as related. The rules
    must also leave the tag alone: `explains` would take every such pair off
    the reading list, group-internal mergers included, while every phase
    logged success. Names are invented.
    """
    links = DeclaredLinks.from_config(_load(step))

    def doc(key, name):
        return EntityDoc(
            key, {"LEGAL_NAME": name, NAME_VARIANT_LOCATION: "1 ZORVEKWEG ZORVEKSTADT"}
        )

    pred, cand = doc("K1", left), doc("K2", right)
    assert links.labels(pred, cand, ScoringContext()) == expected
    assert links.classify(pred, cand, ScoringContext()) == ("none", None)


_ALL_STEPS = sorted(
    path.parent.name
    for path in (Path("GLEIF-Entities") / "configuration").glob("*/entity-match.json")
)


def _has_name_variant_rule(config):
    block = getattr(config, "declared_links", None)
    return block is not None and any(r.kind == "name-variant" for r in block.rules)


def _folded(entries):
    return {" ".join(fold_words(entry)) for entry in entries or []}


@pytest.mark.parametrize("step", _ALL_STEPS)
def test_label_legal_forms_cover_every_scorer_legal_form(step):
    """Every legal form a name-token signal ignores, the label rules ignore too.

    The scorer drops its `legal_forms` before comparing names, so `X Stiftung`
    and `X GmbH` score as one name. If the label rules kept `stiftung` as a
    word, the same two names would read to them as different names that
    differ by a word, and a pure legal-form change, how a company
    re-registers, could be labelled related and skipped by a reader. The two
    lists are maintained in different places (each signal, and
    `declared_links`), so one gaining an entry the other lacks is exactly
    the drift this catches. Compared after the label rules' own folding, so
    `S.r.l.` and `s r l` count as one form.
    """
    config = _load(step)
    if not _has_name_variant_rule(config):
        pytest.skip("{} has no name-variant rule".format(step))
    labelled = _folded(getattr(config.declared_links, "legal_forms", None))
    missing = set()
    for signal_config in config.signals:
        if signal_config.type == "name-token":
            missing |= _folded(getattr(signal_config, "legal_forms", None)) - labelled
    assert not missing, (
        "legal forms the scorer ignores but declared_links.legal_forms does "
        "not: {}".format(sorted(missing))
    )


@pytest.mark.parametrize("step", SWEEPS)
def test_legal_address_is_rarity_limited(step):
    """A legal-address signal must carry a shared-value limit that is enforced.

    The limit is only enforced for fields a signal reports through
    exact_evidence_fields, which the corpus frequency scan reads. The address
    signal reports none today, so a `max_shared_records` entry beside it would
    be accepted by the schema and do nothing. Both conditions are checked so
    a no-op entry cannot satisfy this guard.
    """
    config = _load(step)
    declared = getattr(config, "max_shared_records", None)
    limits = vars(declared) if declared is not None else {}
    unguarded = []
    for signal_config in config.signals:
        legal = LEGAL_ADDRESS_FIELDS & set(getattr(signal_config, "fields", []))
        if not legal:
            continue
        enforced = {path for path, _ in build_signal(signal_config).exact_evidence_fields()}
        for field in sorted(legal):
            if field not in limits or field not in enforced:
                unguarded.append((signal_config.type, field))
    assert not unguarded, (
        "signals reading a legal address without an enforced max_shared_records "
        "limit: {}. Today no signal reads a LEGAL_* address field, so this test "
        "passes vacuously until one is added".format(unguarded)
    )


def test_hq_street_seed_retrieves_on_street_tokens_by_signal_type():
    """The zero-weight `hq-street-seed` must still seed, and on HQ street tokens.

    Built through the real finder rather than by calling the signal, so the
    test fails if seeding stops selecting by signal type (a name-based
    selection would not see a signal the config lists only by type) as well as
    if the signal is deleted. The `address` signal seeds on its exact subfield,
    here `clean`; only the seed signal seeds on `tokens`, so a clause on
    `HQ_LOCAL.tokens` proves it, not the scored `address` signal, did the work.
    """
    config = _load("lei-reappearance")
    seeds = [s for s in config.signals if getattr(s, "name", None) == "hq-street-seed"]
    assert len(seeds) == 1, "hq-street-seed signal is missing from the config"
    assert seeds[0].weight == 0.0, "the seed must not change any score"

    finder = CandidateFinder(
        es=SimpleNamespace(),
        source_index=config.source_index,
        candidates_config=config.candidates,
        signal_configs=config.signals,
        entity_config=config.entity,
        lifecycle=config.lifecycle,
    )
    clauses = finder._seed_clauses({"HQ_LOCAL": "100 MAIN ST"})
    assert {"match": {"HQ_LOCAL.tokens": {"query": "100 MAIN ST"}}} in clauses


@pytest.mark.parametrize("country", ["DE", "IT"])
@pytest.mark.parametrize("us_step", ["lei-reappearance", "lei-absorption"])
def test_country_sweep_is_the_us_sweep_with_another_country(us_step, country):
    """Everything but the population must equal the US sweep's, and the population
    must build the US query with only the country swapped.

    Compared on the raw JSON rather than on chosen keys, so a signal, weight,
    window, cap or declared rule added to one side alone fails here.
    """
    base = Path("GLEIF-Entities") / "configuration"
    us = json.loads((base / us_step / "entity-match.json").read_text())
    step = f"{us_step}-{country.lower()}"
    other = json.loads((base / step / "entity-match.json").read_text())
    us.pop("population")
    other.pop("population")
    assert other == us

    def built(step):
        return PopulationSelector(None, "entities-000001", _load(step).population).build_query()

    us_query = json.dumps(built(us_step)).replace(
        '"LEGAL_COUNTRY": "US"', f'"LEGAL_COUNTRY": "{country}"'
    )
    assert json.loads(us_query) == built(step)
