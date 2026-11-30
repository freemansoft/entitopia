"""Set-overlap math and identifier normalization for entity matching.

Every function here is pure. Signals build on these so that scoring can be
tested without an Elasticsearch cluster.
"""

import re
import unicodedata

# A phone that is one digit repeated (0000000000, 1111111111) is a placeholder,
# not a phone number. Left alone these cluster thousands of unrelated carriers.
_REPEATED_DIGIT = re.compile(r"^(\d)\1*$")
_NON_DIGIT = re.compile(r"\D")

MIN_PHONE_DIGITS = 7


def jaccard(a: set[str], b: set[str]) -> float:
    """Intersection over union. 0.0 when either set is empty.

    Used when full, symmetric overlap is the evidence wanted: unlike
    containment, it punishes a subset match, so an abbreviated name scores
    lower here even though abbreviation is a deliberate evasion tactic.
    """
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def containment(a: set[str], b: set[str]) -> float:
    """Intersection over the smaller set. 0.0 when either set is empty.

    This is what catches abbreviation: "SMITH LLC" is fully contained in
    "SMITH TRUCKING LLC" and scores 1.0, where jaccard scores 0.67.
    """
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


_NOT_WORD = re.compile(r"[\W_]+")


class LegalForms:
    """The legal forms one `name-token` signal drops from names before comparing them.

    A shared "GmbH" or "LLC" says both parties are companies of one kind, not
    that they are one company, so it must never count as name evidence.
    `name_clean` keeps legal forms as ordinary words, so the signal drops them
    itself; changing the analyzer instead would mean reindexing every source.

    A form reaches the scorer in one of two shapes. Written with dots
    ("S.r.l.", "e.V.", "L.L.C.") it is one token with spaces in it, "s r l",
    because the standard tokenizer keeps the dotted run whole and `punct_white`
    turns the dots into spaces afterwards. Written with spaces ("S R L",
    "e. V.") it is separate words. So every form is dropped as a whole token,
    and a multi-word form is also dropped as words when every one of them is
    present; dropping each letter on its own would delete initials that are
    part of a name. Token sets carry no order, so "all present" is the closest
    available test.

    A form that repeats a word ("s a s", "l l c") is matched as a whole token
    only. Its words as a set are fewer than the form ("s a s" is {s, a}), so
    the word test would strip a lone "s" and "a" from any name holding both.
    """

    def __init__(self, single: frozenset[str], multi: dict[str, list[frozenset[str]]]):
        self.single = single
        # Keyed by one of each form's words, so a name containing none of the
        # keys skips every multi-word check. Scoring calls this for every pair.
        self.multi = multi

    def __bool__(self):
        return bool(self.single or self.multi)


def _fold(text: str) -> list[str]:
    """Words as `name_clean` would index them: accents folded, case folded, punctuation split."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _NOT_WORD.sub(" ", stripped.casefold()).split()


def parse_legal_forms(entries) -> LegalForms:
    """Fold a config's `legal_forms` list into the shape `strip_legal_forms` reads.

    Entries are folded like `name_clean`, so a config may write "S.r.l." or
    "Società" as the form appears in the data. Called when the signal is built,
    so an entry that folds to nothing stops the run before any pair is scored,
    rather than silently matching nothing.
    """
    single: set[str] = set()
    multi: dict[str, list[frozenset[str]]] = {}
    for entry in entries or []:
        folded = _fold(str(entry))
        if not folded:
            raise ValueError(f"legal_forms entry {entry!r} folds to no word")
        single.add(" ".join(folded))
        form = frozenset(folded)
        if len(folded) > 1 and len(form) == len(folded):
            multi.setdefault(min(form), []).append(form)
    return LegalForms(frozenset(single), multi)


def strip_legal_forms(tokens: set[str], forms: LegalForms) -> set[str]:
    """The name's tokens with every listed legal form removed.

    Each multi-word form is tested against the original name rather than
    against what an earlier form left, so overlapping forms ("s a s", "s p a")
    give the same result in any list order.
    """
    if not forms or not tokens:
        return tokens
    drop = tokens & forms.single
    for key in tokens.intersection(forms.multi):
        for form in forms.multi[key]:
            if form <= tokens:
                drop |= form
    return tokens - drop if drop else tokens


def blended_overlap(a: set[str], b: set[str]) -> float | None:
    """Half jaccard, half containment. None when either set is empty.

    Pure jaccard would punish name abbreviation, which is one of the evasion
    tactics being hunted. Pure containment would treat any subset as a perfect
    match. Blending keeps full overlap ranked above a subset match while still
    scoring abbreviation highly.
    """
    if not a or not b:
        return None
    return 0.5 * jaccard(a, b) + 0.5 * containment(a, b)


# Elasticsearch's fuzziness: AUTO thresholds, the defaults of AUTO:low,high:
# no edits below 3 letters, one below 6, two from 6 on. Copied so the scorer
# credits exactly what a fuzzy match query would; a looser budget on short
# words makes every two- and three-letter word collide with dozens of others.
AUTO_LOW = 3
AUTO_HIGH = 6
_FUZZY_EDITS = re.compile(r"AUTO(?::(\d+),(\d+))?")


def parse_fuzzy_edits(spec: str) -> tuple[int, int]:
    """The (low, high) word lengths a fuzzy_edits value means, in Elasticsearch's terms.

    Accepts "AUTO" and "AUTO:low,high" because that is the syntax a reader
    already knows from fuzzy queries. Called when a signal is built, so a
    malformed value stops the run before any pair is scored; raising per pair
    instead would surface as thousands of scoring errors.
    """
    match = _FUZZY_EDITS.fullmatch(spec) if isinstance(spec, str) else None
    if match is None:
        raise ValueError(f'fuzzy_edits must be "AUTO" or "AUTO:low,high", not {spec!r}')
    if match.group(1) is None:
        return AUTO_LOW, AUTO_HIGH
    low, high = int(match.group(1)), int(match.group(2))
    if not 1 <= low < high:
        raise ValueError(f"fuzzy_edits {spec!r} needs 1 <= low < high")
    return low, high


def levenshtein(a: str, b: str) -> int:
    """Single-letter insertions, deletions and substitutions turning a into b."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def auto_edit_budget(word: str, low: int = AUTO_LOW, high: int = AUTO_HIGH) -> int:
    """The edits Elasticsearch's fuzziness: AUTO:low,high allows for a word this long."""
    if len(word) < low:
        return 0
    return 1 if len(word) < high else 2


def _within_budget(x: str, y: str, low: int, high: int) -> bool:
    # The shorter word sets the budget. That keeps the test symmetric, and it
    # stops a long word from licensing a two-edit match to a short one.
    budget = auto_edit_budget(min(x, y, key=len), low, high)
    return abs(len(x) - len(y)) <= budget and levenshtein(x, y) <= budget


def _max_fuzzy_matching(a: set[str], b: set[str], low: int, high: int) -> int:
    """Most words of a that can each be paired with a distinct word of b.

    A maximum bipartite matching rather than a greedy pass: greedy pairing
    depends on iteration order, so the same two names could score
    differently from one run or one direction to the next.
    """
    left = sorted(a)
    right = sorted(b)
    edges = [[j for j, y in enumerate(right) if _within_budget(x, y, low, high)] for x in left]
    partner = [-1] * len(right)

    def augment(i: int, seen: list[bool]) -> bool:
        for j in edges[i]:
            if not seen[j]:
                seen[j] = True
                if partner[j] == -1 or augment(partner[j], seen):
                    partner[j] = i
                    return True
        return False

    return sum(augment(i, [False] * len(right)) for i in range(len(left)))


def fuzzy_blended_overlap(
    a: set[str], b: set[str], low: int = AUTO_LOW, high: int = AUTO_HIGH
) -> float | None:
    """blended_overlap, with two words counted equal within the AUTO edit budget.

    Exists for the typo the exact form cannot see. `blended_overlap` needs
    words to match letter for letter, so `QUILBY` against `QUILLBY` costs the
    whole distinctive word, and the phonetic encoders do worse: the typo
    changes the sound code while a look-alike with the same surname keeps it.
    scripts/compare_name_matchers.py measured both on carrier names before
    this was added.

    Each word pairs at most once, so repeating a word cannot inflate the
    score. With every word matching exactly this equals blended_overlap.
    None when either set is empty, as there.

    `low` and `high` are AUTO:low,high's thresholds. Plain AUTO (3, 6) gave
    three-letter words one edit, and on the 2026-11-08 carrier sweep that let
    initials one letter apart account for about half the pairs it added.
    """
    if not a or not b:
        return None
    matched = _max_fuzzy_matching(a, b, low, high)
    jaccard_like = matched / (len(a) + len(b) - matched)
    containment_like = matched / min(len(a), len(b))
    return 0.5 * jaccard_like + 0.5 * containment_like


def normalize_phone(value) -> str | None:
    """Digits only, or None when the value can't identify a single carrier.

    Real FMCSA data contains placeholder values like 0000000000 for carriers
    that never supplied a phone number. Left alone these would cluster
    thousands of unrelated carriers into one false match, so they're rejected
    here alongside blanks and numbers too short to be real.
    """
    if value is None:
        return None
    digits = _NON_DIGIT.sub("", str(value))
    if len(digits) < MIN_PHONE_DIGITS:
        return None
    if _REPEATED_DIGIT.match(digits):
        return None
    return digits


def normalize_text_identifier(value) -> str | None:
    """Trimmed and lowercased, or None for blanks.

    Casefolding lets values entered with inconsistent capitalization across
    records (agent names, emails, VINs) still intersect as equal.
    """
    if value is None:
        return None
    text = str(value).strip().lower()
    return text or None
