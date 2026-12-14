"""Registered successions, so a sweep can be measured against what is known.

A sweep scores resemblance; it cannot say whether a pair is a real succession.
Some datasets record the answer themselves (a closed bank's named successor, a
legal entity's parent). Tagging each pair `truth`, `explains` or `none` lets a
measurement script count recall against the first and keep the second out of
the findings, without the matcher ever seeing the answer while it scores.

A declared path that never fires makes every pair read as undeclared and recall
read as zero, which looks like a bad matcher rather than bad configuration.
That is why the rules are validated at load and their fields are checked
against the index mapping by utils/config_liveness.py.

Every other rule tests a link the registrar records. A `name-variant` rule
tests the two names instead, so it is only a guess that the resemblance has an
innocent reason (a fund series, a holding vehicle). It may therefore only
label: write its name into the pair's `labels`, which a reader can filter on,
and leave the tag alone. An `explains` version was measured and rejected,
because the same name shapes mark mergers inside one group, and hiding those
would hide the unregistered successions they stand for.
"""

import hashlib
import re
from dataclasses import dataclass

from matching.documents import EntityDoc, ScoringContext
from matching.name_variants import differ_only_by_variants, fold_words, remove_phrases

# The tag order `classify` walks; truth first so it outranks explains.
ROLES = ("truth", "explains")
# Outside ROLES because a label is never a tag: `classify` must not see it.
LABEL_ROLE = "label"
LOADABLE_ROLES = (*ROLES, LABEL_ROLE)
KINDS = ("key", "shared", "name-variant")


@dataclass(frozen=True)
class DeclaredRule:
    """One way the data itself says two records are linked."""

    name: str
    role: str
    kind: str
    field: str
    # Only a key rule has a direction (GLEIF records name their parent, so the
    # reference sits on the candidate rather than the predecessor).
    reverse: bool = False
    # Only a name-variant rule uses these. The location must match so two
    # unrelated companies that share a common name word are not labelled related.
    same_field: str | None = None
    legal_forms: tuple[tuple[str, ...], ...] = ()
    variant_words: frozenset[str] = frozenset()
    variant_regex: re.Pattern | None = None


def _values(doc: EntityDoc, field: str, ctx: ScoringContext) -> set[str]:
    """Usable values at a path as strings, with blanks and ignored values dropped.

    Ignored values are dropped here, once, so a placeholder such as a "0"
    successor id cannot link every closed record to whatever is keyed "0".
    """
    raw = doc.value(field)
    if raw is None:
        return set()
    items = raw if isinstance(raw, list) else [raw]
    found = set()
    for item in items:
        text = str(item).strip()
        if not text or ctx.is_ignored(field, text):
            continue
        found.add(text)
    return found


def _fold_joined(text: str) -> str:
    """One comparable string per value, so towns match across case and accents."""
    return " ".join(fold_words(text))


def rule_fires(rule: DeclaredRule, pred: EntityDoc, cand: EntityDoc, ctx) -> bool:
    """Whether one rule links this predecessor to this candidate.

    Public because a measurement script must count each rule on its own, which
    `classify` cannot show: it stops at the first rule of the winning role.
    """
    if rule.kind == "name-variant":
        return _name_variant_fires(rule, pred, cand, ctx)
    if rule.kind == "shared":
        return bool(_values(pred, rule.field, ctx) & _values(cand, rule.field, ctx))
    if rule.reverse:
        return str(pred.entity_key) in _values(cand, rule.field, ctx)
    return str(cand.entity_key) in _values(pred, rule.field, ctx)


def _name_variant_fires(rule, pred, cand, ctx) -> bool:
    """Same town, different name, equal once the rule's variant words go.

    An identical name (after legal-form removal) returns False for the whole
    rule even if another value pair would match: a record that also carries the
    unchanged name is a re-registration, which must stay on the list read.
    """
    towns_p = {_fold_joined(v) for v in _values(pred, rule.same_field, ctx)} - {""}
    towns_c = {_fold_joined(v) for v in _values(cand, rule.same_field, ctx)} - {""}
    if not towns_p & towns_c:
        return False
    names_p = _values(pred, rule.field, ctx)
    names_c = _values(cand, rule.field, ctx)
    for a in names_p:
        for b in names_c:
            if remove_phrases(fold_words(a), rule.legal_forms) == remove_phrases(
                fold_words(b), rule.legal_forms
            ):
                return False
    return any(
        differ_only_by_variants(
            a, b, rule.legal_forms, rule.variant_words, rule.variant_regex
        )
        for a in names_p
        for b in names_c
    )


def _refuse_bad_name_variant(raw, reverse: bool) -> None:
    """Fail at load on a name-variant rule that could not behave as written.

    Each refusal names a rule that would otherwise run quietly wrong: truth
    from a name guess, a tag that hides group-internal mergers, an undirected
    flag, no town gate (every shared name word fires), no variants (fires on
    nothing), or a pattern that never compiles.
    """
    if raw.role == "truth":
        raise ValueError(
            "declared_links rule {!r}: a name-variant rule cannot be truth; "
            "a name resemblance is not a registered succession".format(raw.name)
        )
    if raw.role != LABEL_ROLE:
        raise ValueError(
            "declared_links rule {!r}: a name-variant rule may only label; a "
            "name shape cannot tell a related company from a merger inside one "
            "group, so a tag would hide successions".format(raw.name)
        )
    if reverse:
        raise ValueError(
            "declared_links rule {!r}: a name-variant rule has no direction, "
            "so reverse has no effect".format(raw.name)
        )
    if not getattr(raw, "same_field", None):
        raise ValueError(
            "declared_links rule {!r}: a name-variant rule needs same_field, "
            "or any two companies sharing a name word would be labelled".format(
                raw.name
            )
        )
    if not getattr(raw, "variant_words", None) and not getattr(
        raw, "variant_regex", None
    ):
        raise ValueError(
            "declared_links rule {!r}: a name-variant rule needs variant_words "
            "or variant_regex, or it can never fire".format(raw.name)
        )


def _name_variant_rule(raw, reverse: bool, legal_forms) -> DeclaredRule:
    """Build a name-variant rule with its pattern compiled once, at load."""
    pattern = getattr(raw, "variant_regex", None)
    try:
        compiled = re.compile(pattern) if pattern else None
    except re.error as exc:
        raise ValueError(
            "declared_links rule {!r}: variant_regex does not compile: {}".format(
                raw.name, exc
            )
        ) from exc
    for entry in getattr(raw, "variant_words", None) or []:
        # Variants are matched against single folded words, so an entry that
        # folds to two words or none would silently never match anything.
        if len(fold_words(entry)) != 1:
            raise ValueError(
                "declared_links rule {!r}: variant_words entry {!r} must fold "
                "to exactly one word, or it can never match".format(raw.name, entry)
            )
    words = frozenset(
        _fold_joined(w) for w in getattr(raw, "variant_words", None) or []
    )
    return DeclaredRule(
        raw.name,
        raw.role,
        raw.kind,
        raw.field,
        reverse,
        raw.same_field,
        legal_forms,
        words,
        compiled,
    )


class DeclaredLinks:
    """The configured rules, classifying pairs and naming known-correct targets.

    Built once per sweep and held on the phase, because the pair writer sits
    several frames below the config.
    """

    def __init__(self, rules, complete_truth=False):
        self.rules = list(rules)
        # Whether the truth rules cover every real succession. Precision needs
        # this, because it counts an undeclared pair as a false match, and an
        # unlinked pair may be a real succession the data does not record.
        # Recall needs only the truth rules themselves.
        self.complete_truth = complete_truth

    @classmethod
    def from_config(cls, config):
        """Build from the entity-match config, or None when none is declared."""
        block = getattr(config, "declared_links", None)
        if block is None:
            return None
        legal_forms = tuple(
            tuple(fold_words(form)) for form in (getattr(block, "legal_forms", None) or [])
        )
        rules = []
        for raw in block.rules:
            reverse = bool(getattr(raw, "reverse", False))
            if raw.role not in LOADABLE_ROLES or raw.kind not in KINDS:
                raise ValueError(
                    "declared_links rule {!r}: role must be one of {} and kind "
                    "one of {}".format(raw.name, LOADABLE_ROLES, KINDS)
                )
            if raw.kind == "name-variant":
                _refuse_bad_name_variant(raw, reverse)
            if reverse and raw.kind != "key":
                # A flag with no effect is the failure this repo keeps shipping:
                # the rule would silently run undirected.
                raise ValueError(
                    "declared_links rule {!r}: reverse only applies to a key "
                    "rule, not a {} rule".format(raw.name, raw.kind)
                )
            if raw.role == "truth" and (raw.kind != "key" or reverse):
                # classify would tag such pairs truth, but truth_targets cannot
                # name them from the predecessor, so the accounting, the recall
                # denominator and the no-truth guards would never see them:
                # recall would be counted over other links than those tagged.
                raise ValueError(
                    "declared_links rule {!r}: a truth rule must be a forward "
                    "key rule (kind key, no reverse), because recall counts only "
                    "the targets a predecessor names itself; use role explains "
                    "for a {} rule".format(
                        raw.name, "reverse" if reverse else raw.kind
                    )
                )
            if raw.kind == "name-variant":
                rules.append(_name_variant_rule(raw, reverse, legal_forms))
                continue
            rules.append(DeclaredRule(raw.name, raw.role, raw.kind, raw.field, reverse))
        return cls(rules, bool(getattr(block, "complete_truth", False)))

    def classify(self, pred: EntityDoc, cand: EntityDoc, ctx):
        """(declared, rule name) for a pair; truth outranks explains.

        Truth wins so a pair that is both a recorded successor and the end of a
        chain counts toward recall instead of being filtered out as explained.
        Rule order breaks ties within a role so the tag is reproducible.
        """
        for role in ROLES:
            for rule in self.rules:
                if rule.role == role and rule_fires(rule, pred, cand, ctx):
                    return role, rule.name
        return "none", None

    def labels(self, pred: EntityDoc, cand: EntityDoc, ctx) -> list[str]:
        """Every label rule that fires on a pair, in rule order.

        Separate from `classify` so a label can never change a tag, and
        computed on every pair, truth included: the measurement counts the
        registered successions that carry a label, which is what a reader who
        skips labelled pairs would miss.
        """
        return [
            rule.name
            for rule in self.rules
            if rule.role == LABEL_ROLE and rule_fires(rule, pred, cand, ctx)
        ]

    def has_truth_rules(self) -> bool:
        """Whether recall can be counted at all, for the sweep's no-truth guard.

        from_config admits only forward key truth rules, so any truth rule is
        one whose targets the predecessor names.
        """
        return any(rule.role == "truth" for rule in self.rules)

    def truth_targets(self, pred: EntityDoc, ctx) -> set[str]:
        """Keys the predecessor itself names as its successor.

        Forward key rules only: a reverse or shared rule cannot name a target
        from the predecessor alone, so it cannot say what recall missed.
        from_config refuses such a rule as truth for that reason; the filter
        stays so a rule built directly cannot leak in.
        """
        targets = set()
        for rule in self.rules:
            if rule.role == "truth" and rule.kind == "key" and not rule.reverse:
                targets |= _values(pred, rule.field, ctx)
        return targets


def split_half(entity_key: str) -> str:
    """Assign a truth link to the tuning half or the reporting half.

    Hash-based so the assignment is the same on every run and every machine,
    and independent of load order. Thresholds tuned on the "tune" half and
    reported on the "report" half keep the quoted recall from being fitted to
    the pairs it is quoted on.

    A missing key is refused rather than hashed: str(None) is "None", one fixed
    half, so every pair that lost its key would be filed there as if it were a
    single predecessor.
    """
    if entity_key is None or not str(entity_key).strip():
        raise ValueError(
            "split_half needs an entity key, got {!r}: a pair or predecessor "
            "with no key cannot be assigned to a half".format(entity_key)
        )
    parity = hashlib.sha256(str(entity_key).encode()).digest()[0] % 2
    return "tune" if parity == 0 else "report"
