"""Name comparison for the `name-variant` declared-links rule.

Some undeclared pairs are not successions at all: a fund series (`<FUND-A> II`
beside `<FUND-A> III`) or a company beside its own holding vehicle. Their names
differ only by a series token or a role word, so a rule that can say so lets
the sweep label them, and a person reading the list can choose to skip them.
These helpers exist so that judgement is made on folded words, not raw
strings, and so a legal-form change can never be mistaken for a variant.
"""

import re
import unicodedata

# Single letters joined by dots (`l.p.`, `s.p.a`, `e.k.`), bounded by
# non-letters so the tail of an ordinary word is never caught.
_DOTTED_ABBREVIATION = re.compile(r"(?<![^\W\d_])[^\W\d_](?:\.[^\W\d_])+\.?(?![^\W\d_])")


def fold_words(text: str) -> list[str]:
    """Casefolded, accent-free words, with dotted forms and single-letter runs joined.

    Both joins are load-bearing. A dotted legal form missing from the
    configured list (`e.K.`) would otherwise split into single letters that a
    series pattern strips as fund letters, and a legal-form change would be
    labelled related. The dotted form is joined on its own dots first, because
    joining single letters after the dots are gone also swallows a lone series
    token beside it: `Fund I, L.P.` became `fund ilp` beside `fund ii lp`, and
    the series went unlabelled. Spaced letters (`e K`) still join as a run.
    Only a lone letter (`Fund B`) survives as a one-letter word.
    """
    decomposed = unicodedata.normalize("NFKD", str(text).casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    plain = _DOTTED_ABBREVIATION.sub(lambda m: m.group(0).replace(".", ""), plain)
    words = re.sub(r"\W+", " ", plain).split()
    joined: list[str] = []
    run: list[str] = []
    for word in [*words, ""]:
        if len(word) == 1:
            run.append(word)
            continue
        if len(run) == 1:
            joined.append(run[0])
        elif run:
            joined.append("".join(run))
        run = []
        if word:
            joined.append(word)
    return joined


def remove_phrases(
    words: list[str], phrases: tuple[tuple[str, ...], ...]
) -> list[str]:
    """Drop every contiguous run equal to a phrase, longest phrase first.

    Longest first so `in liquidazione` is removed whole rather than leaving a
    stray `in` behind when a shorter phrase would also have matched part of it.
    """
    result = list(words)
    for phrase in sorted(phrases, key=len, reverse=True):
        size = len(phrase)
        if not size:
            continue
        i = 0
        while i + size <= len(result):
            if tuple(result[i : i + size]) == phrase:
                del result[i : i + size]
            else:
                i += 1
    return result


def differ_only_by_variants(
    a: str,
    b: str,
    legal_forms: tuple[tuple[str, ...], ...],
    variant_words: frozenset[str],
    variant_regex: re.Pattern | None,
) -> bool:
    """Whether two names are different but equal once variant words are dropped.

    Requires the names to differ after legal-form removal, so a legal-form
    change or an identical name never counts, and requires a non-empty
    remainder, so two names made only of variant words never match each other.
    """
    left = remove_phrases(fold_words(a), legal_forms)
    right = remove_phrases(fold_words(b), legal_forms)
    if left == right:
        return False

    def core(words: list[str]) -> list[str]:
        return [
            w
            for w in words
            if w not in variant_words
            and not (variant_regex is not None and variant_regex.fullmatch(w))
        ]

    stripped = core(left)
    return bool(stripped) and stripped == core(right)
