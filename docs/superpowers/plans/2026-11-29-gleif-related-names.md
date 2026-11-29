# GLEIF related-by-name tagging rules: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tag GLEIF pairs whose names differ only by a series token or a role
word, in one headquarters location, as `explains`, so they leave the list read
by hand and can still be listed by rule name.

**Architecture:** A new tagging-rule kind, `name-variant`, in
`matching/declared.py`, backed by a small name-folding module. Two GLEIF rules
use it. A read-only script runs the rules over an existing pair index so their
effect can be checked before and after a re-sweep. The six GLEIF sweeps are
re-run so their pair indexes match their config.

**Tech Stack:** Python 3.15 from `.venv`, pytest, ruff, Elasticsearch 9.4.1
at `http://localhost:9200`.

**Spec:** `docs/superpowers/specs/2026-11-29-gleif-related-names-design.md`

## Global Constraints

- Run everything with `.venv/bin/python`. `ruff check .` must print `All checks passed!`.
- Full `.venv/bin/python -m pytest` before every commit.
- Comments and docstrings say why, never what (CLAUDE.md).
- No real entity names in code, tests, docs or commit text. Fixtures use invented names such as `ZORVEK`; README examples use placeholders such as `<FUND-A>`.
- No `body=` in Elasticsearch calls.
- Config is `SimpleNamespace`; read optional keys with `getattr(obj, "key", default)`.
- `name-variant` rules are `explains` only and never `reverse`.
- The rule must never fire on two names that are the same apart from legal form.
- Review files under `GLEIF-Entities/data/review/` are read locally and never committed.
- Ask the user before any push or PR.

## Review Focus

1. **Two names that differ only by legal form** (`ZORVEK GmbH`, `ZORVEK AG`; `ZORVEK S.r.l.`, `ZORVEK S.r.l. in liquidazione`), including a dotted form the list does not name (`ZORVEK e.K.`): must stay untagged. Task 1 and Task 3 test it.
2. **A blank or missing location on either side:** must not fire, because two blanks are not a shared place. Task 1 tests it.
3. **A name made only of variant words** (`Holding GmbH` beside `Holding II GmbH`): the stem is empty, so it must not fire. Task 1 tests it.
4. **A list-valued `LEGAL_NAME`** (hazard 19 shows name fields can arrive as lists): must be read, not crash or compare a list's repr. Task 1 tests it.
5. **Punctuation and accents** (`S.p.A.` against `SpA`, `Società` against `Societa`, `ß`): must fold the same on both sides. Task 1 tests it.

---

### Task 1: The `name-variant` rule kind

**Files:**

- Create: `matching/name_variants.py`
- Modify: `matching/declared.py` (`KINDS`, `DeclaredRule`, `_fires`, `DeclaredLinks.from_config`)
- Modify: `utils/config_liveness.py` (`_declared_paths`)
- Test: `tests/test_name_variant_rule.py` (new)

**Interfaces:**

- Produces, in `matching/name_variants.py`:
  - `fold_words(text: str) -> list[str]`: casefold, strip accents (NFKD, drop combining marks), turn every non-word character into a space, split, then join every run of two or more one-character words into one word (`S.r.l.` becomes `srl`, `e.K.` becomes `ek`). The join is load-bearing: without it, a dotted legal form missing from `legal_forms` splits into single letters that the series pattern strips as fund letters, and a legal-form change is tagged related. Only a lone letter (`Fund B`) survives as a one-letter word.
  - `remove_phrases(words: list[str], phrases: tuple[tuple[str, ...], ...]) -> list[str]`: drop every contiguous run equal to a phrase, longest phrase first.
  - `differ_only_by_variants(a: str, b: str, legal_forms, variant_words: frozenset[str], variant_regex: re.Pattern | None) -> bool`: True when, after folding and removing legal forms, the two word lists differ, and after also dropping every word in `variant_words` or fully matching `variant_regex` they are equal and not empty.
- Produces, in `matching/declared.py`: `KINDS = ("key", "shared", "name-variant")`. `DeclaredRule` gains `same_field: str | None = None`, `legal_forms: tuple[tuple[str, ...], ...] = ()`, `variant_words: frozenset[str] = frozenset()` and `variant_regex: re.Pattern | None = None`, all defaulted and placed after `reverse`, so existing positional constructions still work.
- Config shape, consumed by `from_config`: block-level `legal_forms: list[str]` (each entry folded with `fold_words` into a phrase), and per rule `same_field`, `variant_words: list[str]` and optional `variant_regex: str`.

- [ ] **Step 1: Write the failing tests** in `tests/test_name_variant_rule.py`. The module docstring states the failure it prevents: a related-by-name rule that fires on a legal-form change or an identical name tags an undeclared real succession `explains`, removing it from the only list where it would be found, while every phase logs success. Build rules through `DeclaredLinks.from_config` with invented names only (`ZORVEK`, `TALMIRA`). Use one fixture rule set: `legal_forms = ["gmbh", "ag", "s.r.l.", "spa", "s.p.a.", "in liquidazione", "co", "kg"]`, a series rule with `variant_regex = r"\d+[a-z]?|[ivx]+|[a-z]"`, and a role rule with `variant_words = ["holding", "verwaltungs"]`, both with `same_field = "HQ_CITY"`. Tests:

  - `test_series_names_in_one_town_are_explained`: `ZORVEK Fund II GmbH` / `ZORVEK Fund III GmbH`, both `HQ_CITY: "Berlin"`, gives `("explains", "series")`.
  - `test_role_word_names_in_one_town_are_explained`: `ZORVEK GmbH` / `ZORVEK Holding GmbH` gives `("explains", "role")`.
  - `test_legal_form_change_is_not_a_variant`, parametrized over `("ZORVEK GmbH", "ZORVEK AG")`, `("ZORVEK S.r.l. in liquidazione", "ZORVEK S.r.l.")`, `("ZORVEK SpA", "ZORVEK S.p.A.")`, `("ZORVEK e.K.", "ZORVEK GmbH")` (a dotted legal form not in the list) and the identical pair `("ZORVEK GmbH", "ZORVEK GmbH")`: each gives `("none", None)`.
  - `test_other_town_is_not_explained`: Berlin against Hamburg gives `none`.
  - `test_blank_or_missing_town_never_fires`: `""` on both sides, and the key absent on both sides, give `none`.
  - `test_name_of_only_variant_words_never_fires`: `Holding GmbH` / `Holding II GmbH` gives `none` under both rules.
  - `test_accents_and_case_fold_together`: `Società ZORVEK Holding` / `SOCIETA ZORVEK`, with `"societa"` added to `legal_forms`, gives `explains`.
  - `test_list_valued_name_is_read`: `LEGAL_NAME: ["ZORVEK Holding GmbH"]` against `"ZORVEK GmbH"` gives `explains`.
  - `test_truth_still_outranks_a_name_variant`: a pair that is also a forward `SUCCESSOR_LEI` key match gives `("truth", ...)`.
  - `test_name_variant_load_refusals`, parametrized: `role: truth`; `reverse: true`; no `same_field`; neither `variant_words` nor `variant_regex`; `variant_regex: "("`. Each raises `ValueError`.
  - `test_liveness_reports_missing_same_field`: like `test_liveness_reports_missing_rule_field` in `tests/test_declared_links.py`, with `same_field: "HQ_GONE"`. `config_liveness.check` reports `HQ_GONE`.

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `.venv/bin/python -m pytest tests/test_name_variant_rule.py -q`
Expected: failures on the unknown kind `name-variant` (`ValueError: ... kind one of ('key', 'shared')`) and on the import of `matching.name_variants`.

- [ ] **Step 3: Implement `matching/name_variants.py`**, with the three functions above. `variant_regex` is applied with `fullmatch` to each word. A multi-valued name or location is handled by the caller.

- [ ] **Step 4: Extend `matching/declared.py`**

  - `_fires`, for a `name-variant` rule: read the folded location values of `same_field` on both sides with `_values`, folded with `" ".join(fold_words(v))`, dropping empties. No shared value means no fire. Then read every `field` value on both sides. Return False if any value pair has the same words after legal-form removal. Otherwise return True if any value pair passes `differ_only_by_variants`.
  - `from_config` refuses a `name-variant` rule that is `truth`, has `reverse`, lacks `same_field`, has neither variant list, or has a `variant_regex` that fails to compile. The message names the rule, as the existing refusals do. It copies the block's folded `legal_forms` onto each `name-variant` rule.
  - Update the module docstring: until now every rule tested a link GLEIF records. A `name-variant` rule tests the two names, and it may only explain, never declare truth.

- [ ] **Step 5: Extend `utils/config_liveness.py`.** `_declared_paths` also yields each rule's `same_field`.

- [ ] **Step 6: Run the tests and confirm they pass**

Run: `.venv/bin/python -m pytest tests/test_name_variant_rule.py tests/test_declared_links.py tests/test_config_liveness.py -q`
Expected: all pass.

- [ ] **Step 7: Run the full suite and ruff, then commit**

```bash
.venv/bin/python -m pytest -q && .venv/bin/python -m ruff check .
git add matching/name_variants.py matching/declared.py utils/config_liveness.py tests/test_name_variant_rule.py
git commit   # "feat(declared): a name-variant rule kind for related names"
```

Run the anonymization check (`--staged --text <msg>`) before committing.

### Task 2: A read-only check of the rules against an existing pair index

**Files:**

- Create: `scripts/check_name_variant_rules.py`
- Test: `tests/test_check_name_variant_rules.py`

**Interfaces:**

- Consumes: `DeclaredLinks.from_config`, `_fires` (or a public `fires(rule, pred, cand, ctx)` wrapper, if one is added in Task 1), `split_half`, `EntityDoc`, `ScoringContext`.
- Produces: `count_hits(pairs, rules, ctx, half, same_field=None) -> dict`. `pairs` is an iterable of pair `_source` dicts. The result maps `rule name -> current declared tag -> score band -> count`. Bands are `<0.70`, `0.70-0.80`, `0.80-0.90`, `0.90-0.95` and `0.95+`. `same_field`, when given, overrides every rule's `same_field` (for comparing town against street).
- CLI: `--project --step --index --half {tune,report} [--same-field FIELD] [--review FILE]`. With `--review`, it reads a local review `.jsonl` instead of the index and counts by `verdict` in place of the declared tag. Output is JSON counts only, with no entity key or name.

- [ ] **Step 1: Write the failing test.** The module docstring says why the script exists: it shows what the rules would tag before a multi-hour re-sweep, and how many registered successions they would have fired on (which `truth` precedence otherwise hides). That count is the stand-in for undeclared real successions the rules would bury. `test_counts_by_rule_tag_and_band` feeds three invented pair dicts: one `truth` series pair at 0.96, one `none` role pair at 0.91 and one `none` unrelated pair. It asserts the nested counts, and that the `tune` half filter keeps only pairs whose `split_half(predecessor.entity_key)` is `tune` (choose keys so both halves occur). `test_same_field_override` asserts that a pair sharing a town but not a street counts under `HQ_CITY` and not under `HQ_LOCAL`.
- [ ] **Step 2: Run it and confirm it fails** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement.** Scan the index with `elasticsearch.helpers.scan` over `query={"match_all": {}}`, reading `_source` fields `predecessor`, `successor`, `declared` and `total_score`. Build `EntityDoc(side["entity_key"], side)` for each side. Pair documents carry `LEGAL_NAME` and `HQ_CITY` as summary fields. `HQ_LOCAL` is not a summary field on pairs or review rows, so for `--same-field HQ_LOCAL` the script fetches both entities' `HQ_LOCAL` with batched `mget`: from the pair's `source_index`, or for a review row (which has none) from the index the step config's `source_index` names.
- [ ] **Step 4: Run the tests, the full suite and ruff; commit.**

### Task 3: The two GLEIF rules in all six sweep configs

**Files:**

- Modify: `GLEIF-Entities/configuration/{lei-absorption,lei-reappearance,lei-absorption-de,lei-reappearance-de,lei-absorption-it,lei-reappearance-it}/entity-match.json`
- Test: `tests/test_gleif_configs.py`

The starting values are the shape classifier's lists, which produced the measured counts (44 series and 42 role-word rows, none real). Legal forms are written as they read; `fold_words` joins single letters, so `s r l`, `s.r.l.` and `srl` are one entry. Task 4 re-measures with the joined folding.

- Block-level `legal_forms`: `gmbh mbh ag kg co ug haftungsbeschrankt se ev "e v" eg gbr llc "l l c" inc lp "l p" ltd limited corp corporation company srl "s r l" spa "s p a" sas "s a s" snc "s n c" "in liquidazione" societa responsabilita limitata cooperativa agricola "e c" the und di scsp`.
- `gleif-name-series`: `variant_regex` `\d+[a-z]?|[ivx]+|[a-z]`, and `variant_words` `one two three four five eins zwei drei vier uno due tre nord sud ost west`.
- `gleif-name-role-word`: `variant_words` `holding holdings verwaltungs verwaltung beteiligungs beteiligung group service services dienstleistungs management stiftung mezz consulting immobiliare real estate invest international capital bank deutschland italia italy feeder offshore besitz vermogensverwaltung trust fund funding bonds residential energy`.
- Both rules: `role: explains`, `kind: name-variant`, `field: LEGAL_NAME`, `same_field: HQ_CITY` (Task 4 may change it), appended after `gleif-feeder-fund`.

- [ ] **Step 1: Write the failing test** in `tests/test_gleif_configs.py`: `test_name_variant_rules_tag_related_names_and_spare_legal_form_changes`, parametrized over `SWEEPS`. It loads the shipped config through `DeclaredLinks.from_config` and asserts, on invented one-town pairs: `ZORVEK Fund II` / `ZORVEK Fund III` is `gleif-name-series`; `ZORVEK GmbH` / `ZORVEK Holding GmbH` is `gleif-name-role-word`; and `ZORVEK GmbH` / `ZORVEK AG` and `ZORVEK S.r.l. in liquidazione` / `ZORVEK S.r.l.` are `none`. This is the guard on the shipped word lists. A list edit that adds a legal form to a variant list fails it.
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Add the block-level `legal_forms` and the two rules to the US absorption and reappearance configs, then copy the `declared_links` block verbatim to the four country configs.** `test_country_sweep_is_the_us_sweep_with_another_country` requires them to be equal.
- [ ] **Step 4: Run `tests/test_gleif_configs.py`, `tests/test_config_liveness.py`, the full suite and ruff; run prettier on the six JSON files; commit.**

### Task 4: Check the rules before re-sweeping

No code. Results go in the ledger for Task 6.

- [ ] **Step 1: The hand-read rows.** For each of `lei-absorption{,-de,-it}-report-90.jsonl` under `GLEIF-Entities/data/review/`, run `scripts/check_name_variant_rules.py --review <file>` twice, once with `--same-field HQ_CITY` and once with `--same-field HQ_LOCAL`. **Pass:** no row whose verdict is `real` is tagged by either rule.
- [ ] **Step 2: The tune half of each current pair index.** Read each concrete index off its alias (`curl -s 'localhost:9200/_cat/aliases/lei-*?h=alias,index'`). Run the script with `--half tune` against all six, under both location fields. Note per rule: the `none` pairs it would tag, by band, and the `truth` pairs it would have fired on.
- [ ] **Step 3: Rule on the location field.** Use `HQ_LOCAL` (the same street line) if it keeps at least 80% of the hand-read related rows that `HQ_CITY` tags. Otherwise keep `HQ_CITY`. Record the ruling with both counts. If `HQ_LOCAL` wins, change `same_field` in all six configs and in Task 3's test, and commit.
- [ ] **Step 4: Stop condition.** If a rule tagged any `real` hand-read row, or would have fired on more than 2% of the tune half's `truth` pairs at 0.90 and above in any sweep, stop and report to the user with the counts before re-sweeping.

### Task 5: Re-sweep

- [ ] **Step 1:** Read the `run-entitopia` skill's "Re-running on a loaded cluster" GLEIF row. Each re-run takes the next same-day generation and moves the alias, and the earlier generations stay.
- [ ] **Step 2:** Run the six steps one at a time, in the background: `.venv/bin/python execute_project.py --project=GLEIF-Entities --step=<step>` for `lei-absorption`, `lei-absorption-de`, `lei-absorption-it`, `lei-reappearance`, `lei-reappearance-de` and `lei-reappearance-it`. That's about 6 hours in all. Confirm each finished with no error and its alias moved.

### Task 6: Measure and record

**Files:**

- Modify: `GLEIF-Entities/README.md`

- [ ] **Step 1:** For each of the six new pair indexes, run `scripts/measure_declared_links.py --half tune` with `--index <concrete index>`. Confirm recall at each threshold equals the previous generation's; the rules cannot change it, because `truth` outranks `explains`. Run `scripts/check_name_variant_rules.py --half tune` for the tagged counts by band.
- [ ] **Step 2:** Count the absorption `none` pairs at 0.95 and above per country (`report` half), before and after. This is the reading list's change.
- [ ] **Step 3: Update the README:**
  - **A new results section** after "Three-country evaluation": what the rules are, the Task 4 and Task 6 counts, the location-field ruling, and how to list the tagged pairs (`declared_by: gleif-name-series` or `gleif-name-role-word`).
  - **Hazard 23:** a related-by-name rule that fires on a legal-form change hides a real succession. Guarded by `tests/test_name_variant_rule.py` and the Task 3 config test.
  - **Rewrite follow-up 1 as done, and rewrite the "related rows are the larger product" bullet** in plain words: pairs that are plainly connected but that GLEIF's relationship records leave unlinked. Avoid "Level 2 gap finding" and "declared link" without a definition.
  - **Rejected alternatives**, kept with their reasons: a derived stem column, and re-tagging in place.
- [ ] **Step 4:** Run prettier, the anonymization check (`--range origin/main...HEAD`) and the full suite; commit. Then ask the user before pushing or opening a PR.
