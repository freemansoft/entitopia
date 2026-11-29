# GLEIF: tag pairs whose names show they are related

GLEIF follow-up 1. Short design.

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
- **Related by name.** This design adds the first tagging rules that test
  the two names rather than a link GLEIF records: two companies in one town
  whose names differ only by a fund number or a word such as `Holding`.

## Why

GLEIF absorption pairs that are not already tagged form the list a person
reads by hand. At 0.90 and above, 127 of the 166 sampled rows in that list are
related companies rather than successions: one sponsor's numbered vehicles
(`<FUND-A> II` beside `<FUND-A> III`), or a company beside its own holding or
management company (`<NAME-A> GmbH` beside `<NAME-A> Holding GmbH`). GLEIF
records no relationship between them, so none of today's tagging rules can
catch them. Every rule today needs one record to name the other's LEI in a
field: its successor, parent, fund manager, umbrella fund or head office.

Tagging these pairs as related (`explains`) shortens the reading list. Each
tagged pair still stores the name of the rule that tagged it (`declared_by`), so
the same pairs can be listed on their own. That list is a second result: pairs
that are plainly connected but that GLEIF's relationship records leave
unlinked.

## What the samples show

Name shapes in the 166 hand-read rows at 0.90 and above, across the US,
Germany and Italy:

- Two names that differ only by a series token (a number, a Roman numeral, a
  single letter, a number word): 44 rows, all related, none real.
- Two names that differ only by a role word (`Holding`, `Verwaltungs`,
  `Management`, and so on): 42 rows, all related, none real.
- Identical names: where the real undeclared successions are (37 of the 39
  real rows, counting a legal-form change as identical).

So the rule must fire on the first two shapes and **never on two names that are
the same apart from their legal form**.

## Goals, non-goals, anti-goals

- **Goal:** tag the series and role-word pairs `explains`, with one rule name
  per shape, so each can be counted and listed separately.
- **Non-goal:** finding new pairs. The rule only tags pairs the sweep already
  retrieved; it changes no score and no retrieval.
- **Anti-goal:** hiding a real succession. A rule that tags an undeclared real
  succession `explains` removes it from the only list where it would be found,
  and every phase would still log success.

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

## Design

**A new rule kind, `name-variant`, allowed only as `explains`.** A rule of this
kind fires on a pair when all of these hold:

1. **Same place.** The two headquarters values in the rule's location field
   are equal after case and accent folding. Neither may be blank. The field
   is either the town (`HQ_CITY`) or the street line (`HQ_LOCAL`). The street
   line is stricter, so it hides fewer pairs; it is used if it keeps at least
   80% of the hand-read related rows the town catches, otherwise the town.
2. **Not the same name.** The two `LEGAL_NAME` values differ after case,
   accent and punctuation folding and after removing legal forms. Two names
   that differ only by legal form (`<NAME-A> GmbH` and `<NAME-A> AG`) count as
   the same, so a legal-form change never fires the rule. Folding joins a run
   of single letters into one word (`S.r.l.` becomes `srl`). Otherwise a
   dotted legal form missing from the list would split into letters that the
   series rule strips as fund letters, and the change would be tagged related.
3. **The same name once variant words are removed.** After also removing the
   rule's own variant words, the two names are equal and not empty.

Config, per rule:

| Key             | Meaning                                                                                 |
| --------------- | --------------------------------------------------------------------------------------- |
| `field`         | The name field compared (`LEGAL_NAME`).                                                 |
| `same_field`    | The location field that must match (`HQ_CITY` or `HQ_LOCAL`).                           |
| `variant_words` | Whole words whose presence or absence the rule ignores.                                 |
| `variant_regex` | Optional. A pattern for whole words to ignore, for numbers, Roman numerals and letters. |

The legal-form list is shared by every rule of this kind, so it sits once on
the `declared_links` block as `legal_forms`. It is a separate list from the
index's stop list on purpose: the stop list also removes role words and series
tokens (`holding`, `group`, `ii`, `1`), so using it would make every
role-word pair look identical, and the rule would never fire.

Two GLEIF rules, appended after the existing ones:

- `gleif-name-series`: the series pattern (digits with an optional letter,
  Roman numerals, single letters) plus number words in English, German and
  Italian.
- `gleif-name-role-word`: the role words drawn from the samples.

Each rule's starting lists come from the shape classifier used on the samples.
They are a judgement call, kept in config so they can be read and edited.

**Load-time checks** (`from_config`), in line with the rules already there:
refuse a `name-variant` rule that is `truth`, has `reverse`, lacks
`same_field`, or has neither `variant_words` nor `variant_regex`, and refuse
an invalid regex. `utils/config_liveness.py` checks `same_field` against the
index mapping as it already checks `field`.

**Country sweeps get the rules unchanged.** The drift test requires each
German and Italian config to equal its US config with only the country
swapped, so adding the rules to the US absorption and reappearance configs and
copying them to the country configs keeps that test green.

## Verification

1. **Before re-sweeping:** run the new rule over the 166 hand-read rows. It
   should tag no row read as `real`, and about the 86 series and role-word
   rows.
2. **Unit tests** pin each condition, including the anti-goal cases: an
   identical name, a legal-form change, a different town and a blank town each
   leave the pair untagged.
3. **Re-sweep** absorption in the US, Germany and Italy (reappearance too, so
   its pair indexes match their config).
4. **On the tune half, per country:**
   - pairs each new rule tags, by score band;
   - registered successions the rule _would_ have fired on if `truth` did not
     outrank it. These are the best available stand-in for undeclared real
     successions the rule would hide, so a non-trivial count means stop and
     revisit;
   - recall against registered successions, unchanged (the tripwire). The
     rules cannot change it, since `truth` outranks `explains`.
5. Record the results in the GLEIF README, and rewrite follow-up 1 and the
   "related rows" bullet in plain words.

## Left to the builder

- Where the helper that folds and splits names lives, as long as both
  conditions 2 and 3 use the same one.
- If `LEGAL_NAME` or `HQ_CITY` holds a list, the pair fires when some value
  of each meets the conditions and no pair of legal names is the same name
  (condition 2).
