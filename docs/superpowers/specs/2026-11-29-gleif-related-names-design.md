# GLEIF: label pairs whose names show they are related

GLEIF follow-up 1. Short design. Revised the same day after a measurement
showed that hiding these pairs would also hide registered successions; see
"Why a label, not a tag".

## Terms

- **Pair.** Two GLEIF records the sweep scored as a possible succession: a
  closed company (the predecessor) and a company that may have taken over its
  business (the candidate).
- **Tag.** A label the sweep writes on each pair, stored in the pair's
  `declared` field. `truth` means GLEIF itself records the candidate as the
  predecessor's successor. `explains` means GLEIF records some other
  relationship between the two (parent, subsidiary, fund manager, head
  office), so the resemblance has an innocent reason. `none` means GLEIF
  records nothing linking them; only these pairs go on the list read by hand.
- **Tagging rule.** One configured test that decides a tag, such as "the
  candidate's LEI is the predecessor's parent". The config calls these
  `declared_links` rules, because until now each one tested a link GLEIF
  declares in its own records. The pair stores the name of the rule that
  tagged it in `declared_by`.
- **Label.** A note on a pair that does not change its tag. A rule with role
  `label` writes its own name into the pair's `labels` list when it fires, on
  any pair, whatever the pair is tagged. The tag, and so the reading list,
  stays as the other rules decide it.
- **Related by name.** Two companies at one headquarters address whose names
  differ only by a fund number or a word such as `Holding`. This design adds
  the first rules that test the two names rather than a link GLEIF records.

## Why

GLEIF absorption pairs tagged `none` form the list a person reads by hand. At
0.90 and above, 127 of the 166 sampled rows in that list are related companies
rather than successions: one sponsor's numbered vehicles (`<FUND-A> II` beside
`<FUND-A> III`), or a company beside its own holding or management company
(`<NAME-A> GmbH` beside `<NAME-A> Holding GmbH`). GLEIF records no
relationship between them, so no tagging rule can catch them. Every rule today
needs one record to name the other's LEI in a field: its successor, parent,
fund manager, umbrella fund or head office.

Labelling these pairs lets the reader leave them out of a reading, or read
only them. The labelled pairs are also a result of their own: companies that
are plainly connected but that GLEIF's relationship records leave unlinked.

## Why a label, not a tag

The first version of this design tagged the pairs `explains`, which removes
them from the reading list. Before re-sweeping, the rules were run over the
tune half of the current pair indexes, asking which registered successions
(`truth` pairs) at 0.90 and above they would have fired on had `truth` not
outranked them:

| Sweep                      | `truth` pairs the rules would have fired on |
| -------------------------- | ------------------------------------------- |
| US absorption              | 1 of 6                                      |
| German absorption          | 21 of 67 (10 series, 11 role word)          |
| Italian absorption         | 7 of 41 (all role word)                     |
| Reappearance, three sweeps | 1 of 6                                      |

The plan's limit was 2%. Registered successions include mergers inside one
group, such as a fund folded into its sibling fund or a company into its own
holding company, and those have exactly the name shape the rules look for. So
the name shape cannot tell "related" from "succession". The registered ones
are safe, because `truth` outranks every other tag, but they stand for the
unregistered ones the reading list exists to find: an `explains` rule would
hide those, and every phase would still log success.

None of the 39 hand-read rows judged real was caught by the rules. But the
hand-read sample is small next to the 21 of 67 above, so it can't show the
rules are safe to hide with.

A label keeps every pair on the list and lets the reader choose.

## What the samples show

Name shapes in the 166 hand-read rows at 0.90 and above, across the US,
Germany and Italy:

- Two names that differ only by a series token (a number, a Roman numeral, a
  single letter, a number word): 44 rows, all related, none real.
- Two names that differ only by a role word (`Holding`, `Verwaltungs`,
  `Management`, and so on): 42 rows, all related, none real.
- Identical names: where the real undeclared successions are (37 of the 39
  real rows, counting a legal-form change as identical).

So the rule fires on the first two shapes and **never on two names that are the
same apart from their legal form**. A label on a real succession costs less
than a tag would, since the pair stays on the list, but a reader who skips
labelled pairs would still miss it.

## Goals, non-goals, anti-goals

- **Goal:** label the series and role-word pairs, one label per shape, so each
  can be counted, listed, read, or left out of a reading.
- **Non-goal:** finding new pairs, or changing any tag. A label changes no
  score, no retrieval and no `declared` value.
- **Anti-goal:** hiding a real succession. No rule that tests names may change
  a pair's tag. That is refused at load, not left to config.

## Approaches considered

- **A. A new rule kind in `matching/declared.py`. Chosen.** It compares the two
  records' names at the moment the sweep tags the pair. It is the only option
  that can say "these names differ, but only by a series or role word", which
  is a test on the pair, not on either record. The word lists live in the
  sweep config beside the other rules, and changing them costs a re-sweep.
- **B. A derived "name stem + town" column built by `prepare_gleif.py`,
  matched by the existing `shared` kind. Rejected.** A per-record value cannot
  tell identical names from names that differ by a role word: identical names
  produce identical stems, so B would tag the real successions. Patching that
  needs the pair test from A anyway, plus an entities reload and six re-sweeps.
- **B and A together (columns for inspection). Rejected.** The columns would be
  a second copy of the stemming logic, free to drift from the rule's.
- **C. Re-tag the existing pair indexes in place. Rejected.** The indexes would
  no longer match what their config produces, and the next re-sweep would undo
  the tags without warning.
- **Tag the pairs `explains` (the first version of A). Rejected after
  measuring.** Mergers inside one group have the same name shape,
  so it would hide the unregistered ones; see "Why a label, not a tag".

## Design

**A new rule kind, `name-variant`, allowed only with the new role `label`.** A
rule of this kind fires on a pair when all of these hold:

1. **Same place.** The two `HQ_LOCAL` values (street line and town) are equal
   after case and accent folding. Neither may be blank. `HQ_LOCAL` was chosen
   over the town (`HQ_CITY`) because it keeps 69 of the 76 hand-read related
   rows the town catches (91%, above the 80% the plan required) while labelling
   fewer unrelated pairs.
2. **Not the same name.** The two `LEGAL_NAME` values differ after case,
   accent and punctuation folding and after removing legal forms. Two names
   that differ only by legal form (`<NAME-A> GmbH` and `<NAME-A> AG`) count as
   the same, so a legal-form change never fires the rule. Folding joins a run
   of single letters into one word (`S.r.l.` becomes `srl`). Otherwise a
   dotted legal form missing from the list would split into letters that the
   series rule strips as fund letters, and the change would be labelled.
3. **The same name once variant words are removed.** After also removing the
   rule's own variant words, the two names are equal and not empty.

Config, per rule:

| Key             | Meaning                                                                                 |
| --------------- | --------------------------------------------------------------------------------------- |
| `field`         | The name field compared (`LEGAL_NAME`).                                                 |
| `same_field`    | The location field that must match (`HQ_LOCAL`).                                        |
| `variant_words` | Whole words whose presence or absence the rule ignores.                                 |
| `variant_regex` | Optional. A pattern for whole words to ignore, for numbers, Roman numerals and letters. |

The legal-form list is shared by every rule of this kind, so it sits once on
the `declared_links` block as `legal_forms`. It is a separate list from the
index's stop list on purpose: the stop list also removes role words and series
tokens (`holding`, `group`, `ii`, `1`), so using it would make every
role-word pair look identical, and the rule would never fire.

Two GLEIF rules, appended after the existing ones:

- `gleif-name-series`: the series pattern (digits with an optional letter,
  Roman numerals, single letters) plus number and compass words in English,
  German and Italian.
- `gleif-name-role-word`: the role words drawn from the samples.

**The `label` role.**

- `classify` still decides the tag from `truth` and `explains` rules only, so
  adding a label rule never changes a tag.
- A separate call returns the names of every `label` rule that fires, in rule
  order. The pair writer stores them in `labels`, and writes the field only
  when at least one fired, as it does for `declared_by`.
- Labels are computed on every pair, `truth` and `explains` included. That is
  what lets the measurement count registered successions that carry a label.
- `label` is open to `key` and `shared` rules too, since it can never change a
  tag. A `name-variant` rule must be `label`: `truth` and `explains` are
  refused at load, with the measured reason in the message.
- Each GLEIF pair mapping gains `labels` as a `keyword`.

**Load-time checks** (`from_config`), in line with the rules already there:
refuse a `name-variant` rule that is not `label`, has `reverse`, lacks
`same_field`, or has neither `variant_words` nor `variant_regex`. Also refuse
an invalid regex, or a variant word that does not fold to exactly one word.
`utils/config_liveness.py` checks `same_field` against the index mapping as it
already checks `field`.

**The config schema** (`schema/entity-match.schema.json`) gains the `label`
role, the `name-variant` kind, its three keys and the block's `legal_forms`.
The first version did not update it, and no test noticed, because no test
validates the shipped GLEIF configs. The sweep's `validate` step would have
refused all six. The gap was found by hand while revising this design. A test that every shipped
`entity-match.json` validates is added as a guard.

**Reading with labels.** `scripts/sample_declared_bands.py` gains
`--skip-labeled` (draw only pairs that carry no label) and `--label NAME`
(draw only pairs that carry that label). Without either it draws as before, so
existing samples stay reproducible. Each drawn row carries the pair's
`labels`, so a reviewer sees them.

**Country sweeps get the rules unchanged.** The drift test requires each
German and Italian config to equal its US config with only the country
swapped, so adding the rules to the US absorption and reappearance configs and
copying them to the country configs keeps that test green.

## Verification

1. **Done before this revision:** the rules tag none of the 39 hand-read rows
   judged real, and catch 69 of the 76 related rows under `HQ_LOCAL`.
2. **Unit tests** pin each condition, including the anti-goal cases: an
   identical name, a legal-form change, another address and a blank address
   each leave the pair unlabelled. They also pin that a label never changes
   `declared` and that a `name-variant` rule with role `explains` is refused.
3. **Re-sweep** absorption in the US, Germany and Italy, and reappearance too,
   so every pair index matches its config.
4. **On each new pair index, tune half:**
   - recall at every threshold equals the previous generation's, and the
     counts of `truth`, `explains` and `none` pairs per band are unchanged
     (labels change no tag);
   - labelled pairs per label, by tag and score band.
5. **Record in the GLEIF README:** the results, how to read with and without
   labels, the rejected `explains` version and its numbers, and a plain-words
   rewrite of follow-up 1 and the "related rows" bullet.

## Left to the builder

- Where the helper that folds and splits names lives, as long as conditions 2
  and 3 use the same one.
- If `LEGAL_NAME` or `HQ_LOCAL` holds a list, the pair fires when some value
  of each meets the conditions and no pair of legal names is the same name
  (condition 2).
