"""entity-match phase: sweep shut-down carriers for likely successors.

The theme of the error handling here is converting silent wrong output into
loud failure. Every bug documented in this repo's README is of that shape: a
phase logs acknowledged/True, nothing errors, and the output is quietly wrong.
"""

import dataclasses
import datetime
import json
import logging
import uuid
from types import SimpleNamespace

from elasticsearch.helpers import parallel_bulk

from matching.candidates import CandidateFinder
from matching.declared import DeclaredLinks
from matching.documents import FieldRarityTable, ScoringContext
from matching.population import PopulationSelector
from matching.scorer import PairScorer
from matching.signals import build_signal, parse_flexible_date
from matching.window import LifecycleWindow
from utils import analysis_fingerprint, elasticsearch_utils, file_utils, id_utils

# Distinct values to pull when measuring how common a field's values are.
# Sized for a field whose whole premise is a small value space -- the
# measured case had 89 distinct values across 1.43M rows -- so this is
# generous rather than tight.
RARITY_TERMS_SIZE = 500
# Fallback for how many records may share a value before it stops identifying
# anything, when neither config nor the signal says. Deliberately small: this
# only applies to fields a signal scores as exact identity, where sharing is
# the exception.
DEFAULT_SHARED_LIMIT = 5
# Buckets to pull per field when scanning for non-identifying values. Sized
# against the measurement rather than guessed: on the July 2026 extract exactly
# 200 email addresses sit on more than 20 carriers, so the previous value of 200
# was precisely at its own ceiling and one more shared address would have been
# missed silently. Contact fields have a much longer tail than VIN placeholders
# because every filing service and corporate parent contributes one.
SUPPRESSION_TERMS_SIZE = 2000
BULK_THREAD_COUNT = 2
# Share of comparisons that may fail before the run is treated as broken rather
# than merely degraded. Deliberately high: a handful of failures across hundreds
# of thousands of comparisons is a data problem the sweep is designed to survive,
# and discarding the whole run over one malformed record would be worse. At a
# tenth of every comparison the cause has stopped being individual records.
MAX_SCORING_ERROR_SHARE = 0.10
# Field types Elasticsearch sorts from doc values. text is absent because it
# needs fielddata, which is off by default, so a text entity key fails every
# candidate search.
_SORTABLE_TYPES = frozenset({
    "keyword", "constant_keyword", "long", "integer", "short", "byte",
    "unsigned_long", "double", "float", "half_float", "scaled_float",
    "date", "date_nanos", "boolean", "ip", "version",
})


@dataclasses.dataclass(frozen=True)
class RunProvenance:
    """Where a stored pair came from: which sweep, when, and over which tokens.

    Provenance in the archival sense — the record of origin. A pair carries it
    so that a reader months later can still say what its score means without
    the run that produced it being reconstructable. On its own a total_score of
    0.83 is unfalsifiable: nothing on the document says which sweep emitted it,
    whether the index behind it still exists, or whether today's analyzers
    would even produce those tokens. Each field answers one of the questions a
    stored pair actually gets asked:

    - run_id — which sweep emitted it, so its siblings can be found and two
      runs compared. One value per sweep, not per pair.
    - generated_at — when that sweep ran, since the corpus moves underneath.
    - source_index — which index it was swept from, resolved to the concrete
      name. See for_sweep below: the configured name is usually an alias, and
      an alias does not pin anything.
    - source_alias — the name configuration asked for, when that differs.
    - analysis_fingerprint — which analyzers tokenized that index, since a name
      or address score means nothing apart from the tokens behind it.

    Grouped into one object because these values are decided once per run and
    travel together onto every document; passing them individually pushed
    _generate_actions past the argument limit and, more to the point, invited a
    future field to be added to the document but not to the generator that
    fills it.

    analysis_fingerprint is the stamp read off the *source* index, not one
    computed from config, because the question a stored pair has to answer is
    which analyzers actually produced its tokens. None means the source index
    predates the stamp — unknown, and left off the document rather than
    guessed.
    """

    run_id: str
    generated_at: str
    source_index: str
    source_alias: str | None = None
    analysis_fingerprint: str | None = None

    @classmethod
    def for_sweep(cls, configured_index, resolved_index, analysis_fingerprint):
        """Identity for one sweep, keyed to the index actually read.

        entity-match.json names `carriers-000001`, which is an **alias**, and
        every rebuild repoints it at a new dated index. Stamping that name
        would answer "which index produced this pair?" with something that
        means a different index next month — the exact ambiguity the stamp
        exists to remove. The concrete name comes free from the mapping read in
        _preflight, so it is what lands on the document, with the configured
        name kept alongside as source_alias.

        source_alias is omitted when the two agree, rather than duplicated: a
        project may legitimately configure a concrete index, and a field that
        merely repeats its neighbour trains readers to skip both.

        Falls back to the configured name when resolution produced nothing —
        an unresolvable source index is a wrong answer, but a blank one is
        worse, since it leaves a pair unable to say even which name was asked
        for.
        """
        resolved = resolved_index or configured_index
        return cls(
            run_id=uuid.uuid4().hex,
            generated_at=datetime.datetime.now(datetime.UTC).isoformat(),
            source_index=resolved,
            source_alias=configured_index if resolved != configured_index else None,
            analysis_fingerprint=analysis_fingerprint,
        )


class ScoringContextBuilder:
    """Gathers the corpus statistics a sweep scores against.

    Lives apart from PhaseEntityMatch so scripts/measure_declared_links.py can
    build the identical context without constructing a half-initialised phase.
    A context built differently suppresses different values, so a re-run of
    finder.find would return different candidates than the sweep did and a
    measured miss would describe a sweep that never ran. Needs only a client, the
    lifecycle block and a logger, which is why it is a class of its own.
    """

    def __init__(self, es, lifecycle, logger):
        self.es = es
        self.lifecycle = lifecycle
        self.logger = logger

    def _declared_ignored_values(self, config):
        """Read entity-match.json's ignore_values into a field -> values map.

        Exists so an operator can name a placeholder outright instead of
        relying on it being common enough for the frequency scan to catch.
        The two mechanisms cover different failures: frequency catches junk
        nobody knew about, while a declaration catches a value that is
        obviously meaningless but rare enough to slip under the threshold, and
        documents the intent for the next reader.

        Keyed by field path, with "*" applying to every field, because a value
        that is junk in one attribute can be legitimate in another — "0" is
        not a VIN but is a fine street number.
        """
        declared = getattr(config, "ignore_values", None)
        if declared is None:
            return {}
        # Config loads through SimpleNamespace, so the field paths are
        # attribute names on that namespace rather than dict keys.
        as_dict = declared if isinstance(declared, dict) else vars(declared)
        ignored = {}
        for field_path, values in as_dict.items():
            if not values:
                continue
            ignored[field_path] = {str(v).strip().lower() for v in values}
        if ignored:
            self.logger.info(
                "Config declares ignored values on {} field(s): {}".format(
                    len(ignored), ", ".join(sorted(ignored))
                )
            )
        return ignored

    def _shared_limits(self, config):
        """Read max_shared_records from config into a field -> limit map.

        Separate from ignore_values because the two answer different questions:
        that list names values already known to be meaningless, while this sets
        how many records may share an *unknown* value before the sweep decides
        it cannot be identifying. A dataset needs both — nobody can enumerate
        every filing service in advance.
        """
        declared = getattr(config, "max_shared_records", None)
        if declared is None:
            return {}
        as_dict = declared if isinstance(declared, dict) else vars(declared)
        limits = {k: int(v) for k, v in as_dict.items()}
        if limits:
            self.logger.info(
                "Shared-value limits from config: {}".format(
                    ", ".join("{}={}".format(k, v) for k, v in sorted(limits.items()))
                )
            )
        return limits

    def _suppressed_values(self, source_index, signals, limits):
        """Find values the corpus proves are not identifying, per field.

        Every signal that scores a shared value 1.0 is asserting that the value
        picks out one thing in the world. Real data violates that constantly,
        in two different ways that need the same treatment:

        - Outright placeholders. FMCSA crash reports carry the literal VIN
          "GGGG" on 158 carriers, "UNKNOWN" on 79, "99999999999999999" on 51,
          and the phone "(000) 000-0000" on 664.
        - Values that are entirely correct but shared. A permit-filing service,
          an insurance agency or a corporate parent puts its own phone or email
          on every carrier it files for, so one address can legitimately cover
          hundreds of unrelated carriers. These cannot be "cleaned" — the data
          is right; it just is not identity evidence.

        Both are found the same way and neither can be enumerated in advance,
        which is why this is derived from the corpus rather than hard-coded.
        The declared ignore_values list in config covers the remainder: values
        an operator knows are meaningless but which are too rare to trip the
        threshold.
        """
        suppressed = {}
        for signal in signals:
            for source_path, agg_field in signal.exact_evidence_fields():
                limit = self._shared_limit(source_path, limits, signal)
                try:
                    response = self.es.search(
                        index=source_index,
                        size=0,
                        aggs={
                            "vals": {
                                "terms": {
                                    "field": agg_field,
                                    "size": SUPPRESSION_TERMS_SIZE,
                                    "min_doc_count": limit + 1,
                                }
                            }
                        },
                    )
                except Exception as e:
                    self.logger.warning(
                        "Could not gather value frequencies for {} ({}); values shared by "
                        "unrelated records - placeholders, filing services, corporate "
                        "parents - will score as identity matches".format(agg_field, e)
                    )
                    continue
                found = {
                    str(b["key"]).strip().lower()
                    for b in response["aggregations"]["vals"]["buckets"]
                }
                if found:
                    suppressed.setdefault(source_path, set()).update(found)
                    self.logger.info(
                        "{}: {} value(s) on more than {} records are not identifying "
                        "(e.g. {})".format(
                            source_path, len(found), limit, sorted(found)[:3]
                        )
                    )
        return suppressed

    def _shared_limit(self, source_path, limits, signal):
        """How many records may share a value before it stops being identifying.

        Resolved most specific first - per-field, then the "*" default, then the
        signal's own setting - because the right number is a property of the
        attribute, not of the sweep. Two sibling carriers legitimately share a
        phone, so a phone tolerates a handful; a VIN identifies one vehicle, so
        even a few is already suspicious.
        """
        if source_path in limits:
            return int(limits[source_path])
        if "*" in limits:
            return int(limits["*"])
        return int(getattr(signal.config, "max_shared_entities", DEFAULT_SHARED_LIMIT))


    def build_context(self, source_index, signal_configs, config=None):
        """Gather corpus statistics once per sweep: value rarity and ignored values."""
        window = LifecycleWindow.from_config(
            self.lifecycle, getattr(config, "scoring", None)
        )
        signals = [build_signal(c, self.lifecycle, window) for c in signal_configs]
        declared_ignored = self._declared_ignored_values(config) if config else {}
        limits = self._shared_limits(config) if config else {}
        suppressed = self._suppressed_values(source_index, signals, limits)
        for field_path, values in declared_ignored.items():
            suppressed.setdefault(field_path, set()).update(values)
        return ScoringContext(
            rarity_tables=self._rarity_tables(source_index, signal_configs),
            ignored_values=suppressed,
        )

    def _rarity_tables(self, source_index, signal_configs):
        """One value-frequency table per field a rarity-weighted signal reads.

        A loop over the configured signals rather than one hardcoded lookup:
        the mechanism is "count how common this field's values are", and which
        fields need it is a project's decision. Previously this fetched exactly
        one field, named by the signal type "agent".

        A field that cannot be aggregated is skipped with a warning rather than
        aborting the sweep, because the signal degrades honestly without it —
        FieldRarityTable floors an empty corpus to 0.0, so the signal
        contributes nothing instead of inventing a rarity.
        """
        tables = {}
        for signal_config in signal_configs:
            if getattr(signal_config, "type", None) != "rarity-weighted-value":
                continue
            field_path = signal_config.name_field
            # .keyword because the source field is analyzed text; aggregating
            # the analyzed form would count tokens rather than whole values.
            keyword_field = "{}.keyword".format(field_path)
            try:
                response = self.es.search(
                    index=source_index,
                    size=0,
                    aggs={
                        "values": {
                            "terms": {"field": keyword_field, "size": RARITY_TERMS_SIZE}
                        }
                    },
                )
            except Exception as e:
                self.logger.warning(
                    "Could not gather value frequencies for {} ({}); its signal has "
                    "no corpus to weight against and will score every shared value "
                    "at 0.0 (no discriminating power) rather than fabricate a "
                    "rarity value".format(field_path, e)
                )
                continue

            buckets = response["aggregations"]["values"]["buckets"]
            counts = {b["key"].strip().lower(): b["doc_count"] for b in buckets}
            total = sum(counts.values())
            if total == 0:
                # A zero-value corpus is the signature of enrichment having
                # silently produced nothing (see the README's documented enrich
                # bugs) rather than a population that genuinely has no values.
                self.logger.warning(
                    "Loaded 0 distinct values for {}; the enrichment feeding it may "
                    "not have run. Its signal will score every shared value at "
                    "0.0.".format(field_path)
                )
            else:
                self.logger.info(
                    "Loaded {} distinct values for {} covering {} records".format(
                        len(counts), field_path, total
                    )
                )
            tables[field_path] = FieldRarityTable(counts=counts, total=total)
        return tables


def pair_side_names_for(population_mode):
    """The two side names a sweep of this population mode writes on its pairs.

    Module-level so a reader of the pair index that holds only the config, such
    as scripts/measure_declared_links.py, gets the same answer as the writer
    without building a phase. PhaseEntityMatch.pair_side_names says why the
    names differ by mode.
    """
    if population_mode == "all-entities":
        return "left", "right"
    return "predecessor", "successor"


def build_sweep_components(es, config, logger):
    """The scorer, finder, selector and context builder a sweep runs with.

    One construction for handle() and for the measurement script. Two copies
    would drift: change an argument in one and the script's candidate search
    silently stops reproducing the sweep's, so its recall describes a different
    run. The context is a builder rather than a built context because the sweep
    runs a preflight against the finder between construction and the corpus
    scans.
    """
    lifecycle = getattr(config, "lifecycle", None)
    entity_config = getattr(config, "entity", SimpleNamespace())
    finder = CandidateFinder(
        es,
        config.source_index,
        config.candidates,
        config.signals,
        entity_config=entity_config,
        lifecycle=lifecycle,
        scoring_config=config.scoring,
    )
    return SimpleNamespace(
        lifecycle=lifecycle,
        entity_config=entity_config,
        scorer=PairScorer(config.signals, config.scoring, lifecycle=lifecycle),
        finder=finder,
        selector=PopulationSelector(es, config.source_index, config.population),
        context_builder=ScoringContextBuilder(es, lifecycle, logger),
    )


class PhaseEntityMatch:
    """Sweeps shut-down carriers for likely successors and writes ranked pairs.

    This is the phase Tasks 1-12 were built for: PopulationSelector picks the
    starting population, CandidateFinder retrieves and tokenizes candidate
    successors, PairScorer turns each pair into a scored, explainable verdict,
    and this class is the only piece that ties them to a live index and
    writes the result. Everything else in matching/ is a pure library with no
    Elasticsearch side effects of its own.
    """

    def __init__(self, es, project, one_step, project_config):
        self.es = es
        self.project = project
        self.one_step = one_step
        self.project_config = project_config
        self.logger = logging.getLogger(__name__)
        # Replaced by handle() from the loaded entity-match.json. Defaulted
        # here so _to_action stays callable on a bare instance rather than
        # raising AttributeError depending on which method ran first -- a
        # pair document built from an empty block carries only entity_key,
        # which is a degraded document rather than a crash.
        self.entity_config = SimpleNamespace()
        # Same reason as entity_config: _to_action reads it. None is the
        # honest default -- a project with no dated events emits gap_days
        # null rather than a fabricated zero.
        self.lifecycle = None
        # Same reason again: _to_action tags each pair from these. None means
        # the project declares no successions, and pairs then carry no
        # `declared` key at all rather than a misleading "none".
        self.declared_links = None
        self.scoring_context = None
        # Decides what the two sides of an emitted pair are CALLED. A
        # lifecycle sweep asserts that one record followed another, so
        # predecessor/successor is a claim it can make; an all-entities
        # sweep has no dated events and asserts only resemblance, where
        # those names would state a direction the data cannot support.
        self.population_mode = "lifecycle"

    def handle(self):
        self.logger.info(
            "Initiating step:{} Phase Handler: {}".format(
                self.one_step, self.__class__.__name__
            )
        )

        config = file_utils.load_from_project_file(
            self.project,
            self.project_config.configurationDir,
            self.one_step,
            "entity-match.json",
        )
        if not config:
            self.logger.error("No entity-match.json for step {}".format(self.one_step))
            return

        index_config = file_utils.load_from_project_file(
            self.project,
            self.project_config.configurationDir,
            self.one_step,
            "index-config.json",
        )
        if not index_config:
            self.logger.error("No index-config.json for step {}".format(self.one_step))
            return
        index_config.index = elasticsearch_utils.resolve_existing_index(
            self.es.indices, index_config.index
        )

        source_index = config.source_index
        # Overrides the __init__ default. Held on the instance because
        # _to_action needs it several call frames below, and threading it
        # through the generator would put a config object in the signature of
        # every intermediate method.
        components = build_sweep_components(self.es, config, self.logger)
        self.entity_config = components.entity_config
        self.lifecycle = components.lifecycle
        self.population_mode = getattr(config.population, "mode", "lifecycle")
        scorer = components.scorer
        finder = components.finder
        selector = components.selector

        ok, resolved_index, source_fingerprint = self._preflight(
            source_index, finder.scored_subfields(), self._expected_analysis_fingerprint(config)
        )
        if not ok or not self._check_sort_field_types(source_index, finder.sort_fields()):
            return

        ctx = components.context_builder.build_context(
            source_index, config.signals, config
        )
        self.declared_links = DeclaredLinks.from_config(config)
        self.scoring_context = ctx
        max_pairs = int(getattr(config.scoring, "max_pairs_per_predecessor", 10))
        provenance = RunProvenance.for_sweep(
            source_index, resolved_index, source_fingerprint
        )
        self._stamp_provenance(index_config.index, provenance)

        # Three failure kinds counted apart, because they answer different
        # questions and share no denominator. A lookup that raised produced no
        # candidates at all, so counting it against "candidates examined" would
        # divide by a number its own failure kept at zero.
        stats = {
            "predecessors": 0,
            "candidates": 0,
            "pairs": 0,
            "truncated": 0,
            "undated_predecessors": 0,
            "truth_links": 0,
            "truth_retrieved": 0,
            "truth_emitted": 0,
            "predecessors_searched": 0,
            "lookup_errors": 0,
            "scoring_errors": 0,
            "index_errors": 0,
        }

        actions = self._generate_actions(
            selector, finder, scorer, ctx, index_config.index, max_pairs,
            provenance, stats,
        )

        indexed = 0
        for success, response in parallel_bulk(
            client=self.es,
            thread_count=BULK_THREAD_COUNT,
            actions=actions,
            raise_on_error=False,
            raise_on_exception=False,
        ):
            if success:
                indexed += 1
            else:
                stats["index_errors"] += 1
                self.logger.error("Failed to index pair: {}".format(response))

        self.logger.info(
            "entity-match complete: {} predecessors, {} candidates examined, "
            "{} pairs emitted, {} indexed, {} truncated candidate sets, "
            "{} undated predecessors skipped, {} lookup / {} scoring / {} index errors, "
            "truth links {} / retrieved {} / emitted {}".format(
                stats["predecessors"], stats["candidates"], stats["pairs"],
                indexed, stats["truncated"], stats["undated_predecessors"],
                stats["lookup_errors"],
                stats["scoring_errors"], stats["index_errors"],
                stats["truth_links"], stats["truth_retrieved"],
                stats["truth_emitted"],
            )
        )
        if self.declared_links is not None:
            # Before the guard can raise, so the evidence of a failed run is
            # still on the index afterwards.
            self._record_declared_accounting(index_config.index, stats)
        self._raise_if_no_truth_retrieved(stats)
        self._raise_on_catastrophic_error_rate(stats)

        if indexed == 0:
            self.logger.warning(
                "entity-match produced NO pairs. Check that {} is populated and "
                "that min_total_score ({}) is not set too high.".format(
                    source_index, scorer.min_total_score
                )
            )
        if stats["truncated"]:
            self.logger.warning(
                "{} predecessors hit the max_candidates ceiling; real matches "
                "may have been cut off".format(stats["truncated"])
            )

    def pair_side_names(self):
        """What the two sides of an emitted pair are called, given the mode.

        A lifecycle sweep asserts that one record *followed* another, so
        `predecessor` / `successor` is a claim it is entitled to make and the
        direction is the point of the pair.

        An all-entities sweep has no dated events at all — that absence is how
        a duplicate-detection project is expressed — so those names would state
        a succession the data cannot support. A reader pulling one pair out of
        the index sees only the document, not the config that produced it, and
        `predecessor` reads as an assertion rather than as a slot name. `left`
        and `right` say what is true: two records that resemble each other,
        with no claim about which came first.

        Public because anything reading a pair document needs the same answer,
        and a second implementation of this choice would be a second place for
        it to drift.
        """
        return pair_side_names_for(self.population_mode)

    def _raise_on_catastrophic_error_rate(self, stats):
        """Fail the run when most comparisons failed, rather than reporting success.

        A per-pair error was previously logged and counted and nothing more, so
        a sweep in which EVERY comparison raised still logged "entity-match
        complete" and exited cleanly. Measured 2026-08-19 on a second project's
        first sweep: 532,529 candidates examined, 532,529 errors, 0 pairs — a
        config key the schema called optional that the signal read with no
        default. The only thing that drew attention to it was the separate
        zero-pairs warning; had one pair scored, that run would have read as a
        small success.

        That is this repository's signature failure — a phase logging success
        while producing quietly wrong output — so it raises.

        A threshold rather than any-error-at-all, because a handful of failures
        across hundreds of thousands of comparisons is a data problem the sweep
        is designed to survive: one malformed record should not discard the
        work done on every other. The line is drawn where the failures stop
        being individual records and start being the configuration.

        **Each failure kind is judged against its own denominator**, and the
        first version of this guard was wrong for want of that. It divided a
        single combined error count by `candidates`, which counts only the
        lookups that SUCCEEDED — so a systemic failure in candidate retrieval
        left `candidates` at zero, the zero-check returned early, and the guard
        stayed silent on the most severe form of exactly the failure it exists
        to catch. That path is the one the token-fetch fix touches, which is
        the last place a blind spot belongs.

        Index-write failures are deliberately excluded from both shares. They
        say a cluster refused a document, not that a comparison was wrong, and
        folding them in would let a transient write problem be reported as a
        configuration fault.
        """
        self._check_share(
            stats["lookup_errors"],
            stats["predecessors"],
            "candidate lookups",
            "no candidates could be retrieved, so nothing was compared at all",
        )
        self._check_share(
            stats["scoring_errors"],
            stats["candidates"],
            "comparisons",
            "the pairs that did survive cannot be trusted to mean what they claim",
        )
        if stats["index_errors"]:
            self.logger.warning(
                "{} pair(s) failed to index. These are write failures, not "
                "comparison failures, so they are not counted against the error "
                "ceiling -- but the pairs are missing from the output.".format(
                    stats["index_errors"]
                )
            )

    def _check_share(self, errors, attempted, what, consequence):
        """Warn or raise on one failure kind's share of its own attempts.

        `attempted` counts what was tried, not what succeeded. Errors with
        nothing attempted is not "no problem": it is the total-failure case,
        and it raises rather than dividing by zero or returning early.
        """
        if not errors:
            return
        if not attempted:
            raise RuntimeError(
                "entity-match failed all {} {} it attempted: {}. The errors "
                "above name the cause.".format(errors, what, consequence)
            )
        share = errors / attempted
        if share < MAX_SCORING_ERROR_SHARE:
            self.logger.warning(
                "{} of {} {} failed ({:.2%}); those were skipped and the rest "
                "of the sweep is unaffected".format(errors, attempted, what, share)
            )
            return
        raise RuntimeError(
            "entity-match failed {} of {} {} ({:.2%}), at or above the {:.0%} "
            "ceiling: this is a configuration fault rather than bad records, "
            "and {}. The errors above name the cause.".format(
                errors, attempted, what, share, MAX_SCORING_ERROR_SHARE, consequence
            )
        )

    def _preflight(self, source_index, required_subfields, expected_fingerprint):
        """Fail loudly before sweeping rather than emitting a silently empty result.

        Running against an older carriers index that lacks .phonetic_bm would
        make _mtermvectors return nothing for that field, turn every phonetic
        score into None, and produce an empty result set with no error anywhere.

        Returns (ok, resolved_index, source_fingerprint). Both are returned
        rather than only logged because they are what the emitted pairs are
        stamped with, and this is the only place the source index's mapping is
        read — reading it twice would let the values checked and the values
        recorded drift apart on a long sweep.
        """
        try:
            self.es.indices.refresh(index=source_index)
        except Exception as e:
            self.logger.error("Cannot refresh source index {}: {}".format(source_index, e))
            return False, None, None

        count = self.es.count(index=source_index)["count"]
        if count == 0:
            self.logger.error("Source index {} is empty; nothing to sweep".format(source_index))
            return False, None, None
        self.logger.info("Sweeping against {} ({} documents)".format(source_index, count))

        mapping = self.es.indices.get_mapping(index=source_index)
        properties = {}
        stored_fingerprint = None
        resolved_index = None
        # The response is keyed by *concrete* index name even when queried
        # through an alias, which is the only place that name is available
        # without a second round trip — and the configured name is normally an
        # alias, so it is the concrete one the pairs need.
        if len(mapping.body) > 1:
            # A source alias fanning out over several indexes is the accumulated
            # -alias bug the creation phase's retain_aliases flag exists to
            # avoid, not a supported configuration: the sweep reads all of them
            # but can only attribute its pairs to one.
            self.logger.warning(
                "Source {} resolves to {} indexes ({}); pairs will be attributed to "
                "the first alone. An alias spanning several indexes is normally "
                "left over from a previous load.".format(
                    source_index, len(mapping.body), ", ".join(sorted(mapping.body))
                )
            )
        for concrete_index, index_mapping in mapping.body.items():
            resolved_index = concrete_index
            properties = index_mapping.get("mappings", {}).get("properties", {})
            stored_fingerprint = (
                index_mapping.get("mappings", {}).get("_meta", {}).get("analysis_fingerprint")
            )
            break

        self._check_analysis_fingerprint(source_index, stored_fingerprint, expected_fingerprint)

        missing = []
        for subfield_path in sorted(required_subfields):
            field_name, _, subfield = subfield_path.partition(".")
            field_def = properties.get(field_name, {})
            if subfield not in (field_def.get("fields") or {}):
                missing.append(subfield_path)

        if missing:
            self.logger.error(
                "Source index {} is missing scored subfields: {}. Recreate and "
                "reload it with the step's current index-settings.json and "
                "index-mappings.json.".format(source_index, ", ".join(missing))
            )
            return False, resolved_index, stored_fingerprint
        return True, resolved_index, stored_fingerprint

    def _check_sort_field_types(self, source_index, wanted):
        """Refuse to sweep when a field the candidate search sorts or filters on has the wrong type.

        The candidate search orders by the entity key and, for a lifecycle
        project, filters and orders by the registration date. A key mapped as
        text fails every search, which the sweep would count as thousands of
        lookup errors instead of one clear message. A registration date mapped
        as keyword fails the same way, because the proximity sort reads it as
        a date. Were that sort ever skipped, the range filter alone would be
        quieter and worse: it compares strings, so ISO dates happen to pass
        but any other form drops out. Measured 2026-11-07 on a keyword field:
        "12-SEP-25", FMCSA's legacy form and inside the window, was excluded,
        as was a date exactly on the lower bound.

        A registration date inside a nested object passes the type check but
        is only warned about, not refused. The top-level candidate query and
        its sort script cannot see a nested field, so every candidate reads as
        undated: the window keeps them all and the proximity sort ties them
        all, and ordering falls to the key. Verified 2026-11-07 on a scratch
        nested index, where a candidate registered six years outside the
        window was still returned. Nothing is lost, which is why it does not
        stop the sweep, but the dataset silently gets neither improvement.

        `wanted` maps field to "date" or "sortable" (see
        CandidateFinder.sort_fields). Returns True when every field passes.
        """
        # Parent paths ride along in the same call: field_caps reports an
        # object's own type, so a nested ancestor shows up as "nested".
        parents = {
            ".".join(field.split(".")[:depth])
            for field, need in wanted.items()
            if need == "date"
            for depth in range(1, field.count(".") + 1)
        }
        caps = self.es.field_caps(index=source_index, fields=sorted(set(wanted) | parents)).get("fields", {})
        nested = sorted(p for p in parents if "nested" in caps.get(p, {}))
        if nested:
            self.logger.warning(
                "Source index {}: the registration date sits inside nested {}, which "
                "the candidate search cannot read. The gap-window filter and "
                "nearest-registration ordering are off for this sweep; ties fall to "
                "the entity key. Map the date at the top level to enable them "
                "(docs/adding-a-dataset.md, section 2b).".format(source_index, ", ".join(nested))
            )
        problems = []
        for field, need in sorted(wanted.items()):
            types = set(caps.get(field, {}))
            allowed = {"date", "date_nanos"} if need == "date" else _SORTABLE_TYPES
            if not types:
                problems.append("{} is not mapped".format(field))
            elif not types <= allowed:
                problems.append("{} is mapped as {}, needs {}".format(field, "/".join(sorted(types)), need))
        if problems:
            self.logger.error(
                "Source index {} cannot order or bound the candidate search: {}. "
                "Fix the field mapping in index-mappings.json and reload, or "
                "correct entity.key / lifecycle.registration_date in "
                "entity-match.json.".format(source_index, "; ".join(problems))
            )
            return False
        return True

    def _stamp_provenance(self, target_index, provenance):
        """Record on the candidates index which index's tokens its pairs were scored from.

        The pairs are the durable artifact and the fingerprint check above is
        only a log line, so without this a pair on disk cannot answer "which
        analyzers produced these scores?" once the run's log is gone — and the
        published figures that cite a fingerprint stop being verifiable the
        moment the source index is pruned, silently, because the scores still
        look fine.

        Stamped here rather than by phase_index_creation because the candidates
        index has no analyzers of its own to hash; the value is borrowed from
        the source index, which is why it is stored under source_* keys. A
        reader that took it for this index's own analysis fingerprint would
        compare it against the wrong config and report a mismatch on every run.

        Deliberately not fatal: an unstamped index is worse than a stamped one
        but far better than discarding a sweep that takes hours, and every pair
        carries the same values in its own document anyway.
        """
        meta = {"source_index": provenance.source_index}
        if provenance.source_alias:
            meta["source_alias"] = provenance.source_alias
        if provenance.analysis_fingerprint:
            meta["source_analysis_fingerprint"] = provenance.analysis_fingerprint
        try:
            self.es.indices.put_mapping(index=target_index, meta=meta)
            self.logger.info(
                "Stamped {} with source index {} (analysis fingerprint {})".format(
                    target_index,
                    provenance.source_index,
                    provenance.analysis_fingerprint or "unknown",
                )
            )
        except Exception as e:
            self.logger.error(
                "Could not stamp source provenance onto {} ({}); the index will not "
                "record which analyzers scored its pairs, though the pair "
                "documents still will".format(target_index, e)
            )

    def _record_declared_accounting(self, target_index, stats):
        """Persist the truth-link counts so a recall figure can be audited later.

        put_mapping replaces the whole _meta, and _stamp_provenance keeps the
        source index and analysis fingerprint there, so this reads the current
        _meta and writes the union. Overwriting would silently erase the
        provenance of every pair in the index. Not fatal, for the same reason
        stamping is not: the counts are also in the log line.
        """
        try:
            current = self.es.indices.get_mapping(index=target_index)
            entries = list(dict(current).values())
            if not entries or not isinstance(
                getattr(entries[0], "get", lambda _k: None)("mappings"), dict
            ):
                # Writing from an empty fallback would erase the provenance
                # stamp, which cannot be rebuilt; the counts can, from the
                # completion log line. So skip rather than guess.
                self.logger.error(
                    "Could not read the existing _meta of {} (unexpected "
                    "get_mapping response shape); skipping the declared-link "
                    "accounting write so provenance is not erased".format(
                        target_index
                    )
                )
                return
            meta = dict(entries[0]["mappings"].get("_meta", {}))
            meta["declared_accounting"] = {
                "truth_links": stats["truth_links"],
                "truth_retrieved": stats["truth_retrieved"],
                "truth_emitted": stats["truth_emitted"],
            }
            self.es.indices.put_mapping(index=target_index, meta=meta)
        except Exception as e:
            self.logger.error(
                "Could not record declared-link accounting on {} ({})".format(
                    target_index, e
                )
            )

    def _raise_if_no_truth_retrieved(self, stats):
        """Fail a sweep whose recall would be zero by construction.

        When truth links exist but none reached the candidate set, every pair
        reads as undeclared and recall reads as zero, which looks like a bad
        matcher rather than a tag or search that cannot reach the targets.
        This used to log success.

        The second check covers a truth field that exists but holds nothing
        usable: dropped on reload, or emptied by an ignore_values entry that
        is too broad. truth_links is then 0, so the first check cannot fire,
        and every pair is tagged none. It needs a searched predecessor, since
        an empty or wholly skipped population carries no evidence either way.
        A trial whose few predecessors all lack a successor (failed banks with
        no acquirer, say) trips it too; widen the trial rather than the guard.

        The first check is not exact either. truth_links counts every target a
        searched predecessor names, including targets outside this sweep's
        window or missing from the index, while truth_retrieved can only count
        targets inside the window. A narrow window or a small max_records trial
        can therefore retrieve none on a correct configuration and fail here;
        read the measurement script's exclusions before changing the config.
        """
        has_truth = (
            self.declared_links is not None and self.declared_links.has_truth_rules()
        )
        if (
            has_truth
            and stats.get("predecessors_searched", 0) > 0
            and stats["truth_links"] == 0
        ):
            raise RuntimeError(
                "{} predecessors were searched but their declared_links truth "
                "rules named no successor at all. The truth field is missing, "
                "empty, or every value it holds is in ignore_values, so every "
                "pair would be tagged none and recall would be "
                "meaningless.".format(stats["predecessors_searched"])
            )
        if stats["truth_links"] > 0 and stats["truth_retrieved"] == 0:
            raise RuntimeError(
                "{} truth links were declared but none of their targets was "
                "retrieved as a candidate. Check the declared_links fields "
                "(the rule's field must hold the successor's entity key, in "
                "the same form): either the tag or the search cannot reach "
                "the targets, so recall would be meaningless.".format(
                    stats["truth_links"]
                )
            )

    def _check_analysis_fingerprint(self, source_index, stored, expected):
        """Report, without blocking, that the index's tokens predate the analyzers.

        Deliberately advisory and always returns True. Sweeping an older index on
        purpose is legitimate — comparing two runs, reproducing a past result —
        so refusing would block real work. What is unacceptable is doing it
        unknowingly: every name and address score would be derived from tokens
        the current configuration would no longer produce, and no other check in
        _preflight can see that, because the subfields still exist and still
        hold data.

        A missing stored value means the index predates the stamp, which is
        unknown rather than wrong. Reporting that as a mismatch would train the
        operator to ignore the message that matters.
        """
        if expected is None:
            return True
        if stored is None:
            self.logger.warning(
                "Source index {} carries no analysis fingerprint, so it cannot be "
                "checked against the analyzers on disk (expected {}). It predates "
                "this check; recreate and reload it to enable the "
                "comparison.".format(source_index, expected)
            )
            return True
        if stored != expected:
            self.logger.error(
                "Source index {} was built with analysis fingerprint {} but the "
                "configuration on disk is {}. Every token-based score in this "
                "sweep comes from the OLDER analyzers. Recreate and reload the "
                "index to score against current config; continuing "
                "anyway.".format(source_index, stored, expected)
            )
        return True

    def _expected_analysis_fingerprint(self, config):
        """Fingerprint of the index-settings.json + index-mappings.json that should
        have built the source index.

        entity-match.json runs in its own step, so it cannot find the source
        index's settings without being told which step owns them — hence the
        optional source_settings_step key. Absent, the check is skipped rather
        than guessed at, so projects that never adopt the key are unaffected.

        Must load index-mappings.json from that same step and pass its
        properties through, mirroring exactly what phase_index_creation hashed
        when it stamped the index — the two sides comparing different inputs
        would report a mismatch on every run regardless of whether the
        analyzers actually changed, which is worse than not checking at all.
        """
        step = getattr(config, "source_settings_step", None)
        if not step:
            self.logger.debug("No source_settings_step configured; skipping fingerprint check")
            return None
        settings_config = file_utils.load_from_project_file(
            self.project, self.project_config.configurationDir, step, "index-settings.json"
        )
        if not settings_config or not getattr(settings_config, "settings", None):
            return None
        settings = json.loads(json.dumps(settings_config.settings, default=vars))

        mapping_config = file_utils.load_from_project_file(
            self.project, self.project_config.configurationDir, step, "index-mappings.json"
        )
        mapping_properties = None
        if mapping_config and getattr(mapping_config, "mappings", None):
            properties = getattr(mapping_config.mappings, "properties", None)
            if properties is not None:
                mapping_properties = json.loads(json.dumps(properties, default=vars))

        return analysis_fingerprint.fingerprint_analysis(settings, mapping_properties)

    def _generate_actions(
        self, selector, finder, scorer, ctx, target_index, max_pairs,
        provenance, stats,
    ):
        """Yield bulk-index actions for every kept pair, one predecessor at a time.

        A generator (rather than building a list) keeps this streaming into
        parallel_bulk so a sweep of hundreds of thousands of predecessors
        never holds every scored pair in memory at once.
        """
        seen_pairs = set()

        for pred_hit in selector.iterate():
            stats["predecessors"] += 1
            window = finder.window
            if window is not None and window.skips_predecessor(
                window.shutdown(pred_hit["_source"])
            ):
                # Counted, not silently dropped: a skipped predecessor is a
                # real omission from the sweep and must show in its totals.
                stats["undated_predecessors"] += 1
                continue
            try:
                pred_doc, cand_docs, truncated = finder.find(pred_hit, ctx)
            except Exception as e:
                stats["lookup_errors"] += 1
                self.logger.error(
                    "Candidate lookup failed for {}: {}".format(pred_hit["_id"], e)
                )
                continue

            if pred_doc is None:
                continue
            # The denominator of the no-truth guard: a predecessor that was
            # searched had its truth targets counted, whether or not it had any.
            stats["predecessors_searched"] += 1
            stats["candidates"] += len(cand_docs)
            targets = (
                self.declared_links.truth_targets(pred_doc, ctx)
                if self.declared_links is not None
                else set()
            )
            stats["truth_links"] += len(targets)
            stats["truth_retrieved"] += len(
                targets & {c.entity_key for c in cand_docs}
            )
            if truncated:
                stats["truncated"] += 1

            scored = []
            for cand_doc in cand_docs:
                try:
                    pair = scorer.score_pair(pred_doc, cand_doc, ctx)
                except Exception as e:
                    stats["scoring_errors"] += 1
                    self.logger.error(
                        "Scoring failed for {} -> {}: {}".format(
                            pred_doc.entity_key, cand_doc.entity_key, e
                        )
                    )
                    continue
                if pair is not None:
                    scored.append(pair)

            scored.sort(key=lambda p: p.total_score, reverse=True)
            for pair in scored[:max_pairs]:
                key = (pair.predecessor.entity_key, pair.successor.entity_key)
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                stats["pairs"] += 1
                if pair.successor.entity_key in targets:
                    stats["truth_emitted"] += 1
                yield self._to_action(pair, target_index, provenance)

    def _to_action(self, pair, target_index, provenance):
        """Build one bulk-index action for a scored pair.

        _id is deterministic (predecessor+successor DOT numbers) so re-running
        a sweep overwrites the same pair's document instead of accumulating
        duplicates across runs, matching how index-populate keys carrier
        documents.

        The provenance fields travel on the document, not only on the index,
        because a pair is routinely read on its own — pulled by _id, exported
        into a review sample, quoted in a README — and at that point the index's
        _meta is not in the reader's hands. A pair with no fingerprint is a pair
        whose source index predates the stamp, which is unknown rather than
        wrong, so the field is omitted rather than filled with a placeholder
        that would later read as a real value.
        """
        pred = pair.predecessor
        succ = pair.successor

        # Read from the same lifecycle block TemporalSignal scores from. These
        # were literals here, duplicating the signal's own config with nothing
        # comparing the two, so a pair could be scored on one pair of dates and
        # reported with a gap measured between another.
        shutdown = None
        registered = None
        if self.lifecycle is not None:
            shutdown = _latest_iso(pred.value(self.lifecycle.shutdown_date))
            registered = _latest_iso(succ.value(self.lifecycle.registration_date))
        gap_days = None
        if shutdown and registered:
            gap_days = (
                parse_flexible_date(registered) - parse_flexible_date(shutdown)
            ).days

        pred_extra = {}
        succ_extra = {}
        if shutdown is not None:
            pred_extra["shutdown_date"] = shutdown
            # Optional: a project may date its shutdowns without recording a
            # reason for them, and an absent path must not invent a null key.
            reason_path = getattr(self.lifecycle, "shutdown_reason", None)
            if reason_path:
                reason = pred.value(reason_path)
                pred_extra["shutdown_reason"] = (
                    reason[0] if isinstance(reason, list) else reason
                )
        if registered is not None:
            succ_extra["add_date"] = registered

        left_key, right_key = self.pair_side_names()
        document = {
            left_key: _entity_summary(pred, self.entity_config, pred_extra),
            right_key: _entity_summary(succ, self.entity_config, succ_extra),
            "total_score": round(pair.total_score, 6),
            "gap_days": gap_days,
            "signals_present": pair.signals_present,
            "matched_on": pair.matched_on,
            # signal_name is omitted rather than written as null when a project
            # sets no label, matching how the provenance fields treat "unknown"
            # -- an absent key cannot later be quoted as a value the pair had.
            # `fields` carries paths only; see SignalContribution on why never
            # values.
            "signals": [
                {
                    key: value
                    for key, value in {
                        "signal_type": c.signal_type,
                        "signal_name": c.signal_name,
                        "fields": c.fields,
                        "subfield": c.subfield,
                        "weight": c.weight,
                        "score": round(c.score, 6),
                        "contribution": round(c.contribution, 6),
                    }.items()
                    if value is not None
                }
                for c in pair.signals
            ],
            "run_id": provenance.run_id,
            "generated_at": provenance.generated_at,
            "source_index": provenance.source_index,
        }
        if self.declared_links is not None:
            if self.scoring_context is None:
                # An empty fallback context carries no ignore_values, so a
                # placeholder such as a "0" successor id would fire and the
                # pair would be written as truth. Only a change in call order
                # reaches this, and it must fail rather than tag quietly wrong.
                raise RuntimeError(
                    "Cannot tag pair {} -> {}: declared_links is set but no "
                    "scoring context was built, so ignore_values would not "
                    "apply. handle() must build the context before writing "
                    "pairs.".format(pred.entity_key, succ.entity_key)
                )
            declared, declared_by = self.declared_links.classify(
                pred, succ, self.scoring_context
            )
            document["declared"] = declared
            if declared_by:
                document["declared_by"] = declared_by
            labels = self.declared_links.labels(pred, succ, self.scoring_context)
            if labels:
                document["labels"] = labels
        if provenance.source_alias:
            document["source_alias"] = provenance.source_alias
        if provenance.analysis_fingerprint:
            document["analysis_fingerprint"] = provenance.analysis_fingerprint
        return {
            "_index": target_index,
            "_id": id_utils.compute_id(
                {"p": pred.entity_key, "s": succ.entity_key}, ["p", "s"]
            ),
            "_source": document,
        }


def _entity_summary(doc, entity_config, extra=None):
    """Trim an EntityDoc to the human-facing fields a reviewer needs to judge a pair.

    The output document exists to be read by a person deciding whether a
    flagged pair is real, not to carry the full record already available in
    the source index; keeping this list short is what keeps a reviewed hit
    list scannable. Which fields those are is a project's own decision, so it
    comes from entity.summary_fields rather than being fixed here -- the
    previous fixed list named FMCSA columns, so any other project's pairs
    would have carried five keys holding nulls.

    Both `entity_key` and the project's own label are emitted when a label is
    configured. Both rather than either, for the reason the provenance work
    already established about source_index: a pair is routinely read on its
    own, and at that point the project config is not in the reader's hands.
    Generic tooling reads entity_key without loading config, while the
    labelled copy keeps existing project scripts, committed baselines and
    README figures working unchanged.

    A configured field that is absent is emitted as None rather than dropped,
    so a reviewer can tell "asked for and empty" from "never asked for".
    """
    summary = {"entity_key": doc.entity_key}
    label = getattr(entity_config, "key_label", None)
    if label:
        summary[label] = doc.entity_key
    for path in getattr(entity_config, "summary_fields", None) or []:
        summary[path] = doc.value(path)
    if extra:
        summary.update(extra)
    return summary


def _latest_iso(raw):
    """Most recent parseable date from a scalar-or-list _source value, as ISO text.

    Feeds the output document's shutdown_date/add_date and the gap_days
    calculation below; returning ISO text rather than a date object keeps
    this JSON-serializable without a custom encoder.
    """
    if raw is None:
        return None
    items = raw if isinstance(raw, list) else [raw]
    dates = [d for d in (parse_flexible_date(i) for i in items) if d is not None]
    return max(dates).isoformat() if dates else None
