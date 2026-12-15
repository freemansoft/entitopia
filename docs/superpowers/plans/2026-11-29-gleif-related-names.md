# GLEIF related-by-name tagging rules: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Label GLEIF pairs whose names differ only by a series token or a
role word, at one headquarters address, so a reader can leave them out of the
hand-read list or read only them. A label never changes a pair's tag.
(Revised after Task 4: the first version tagged them `explains`, which would
have hidden group-internal successions.)

**Architecture:** A new tagging-rule kind, `name-variant`, in
`matching/declared.py`, backed by a small name-folding module. Two GLEIF rules
use it, with the new role `label`, which writes the pair's `labels` field and
leaves `declared` alone. A read-only script runs the rules over an existing pair index so their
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
- `name-variant` rules are `label` only and never `reverse`. A label never changes `declared`.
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

Done. Results are in the ledger and in the spec's "Why a label, not a tag".

- No hand-read `real` row is tagged under either location field.
- `HQ_LOCAL` keeps 69 of the 76 related rows `HQ_CITY` catches (91%), so `HQ_LOCAL` is the location field.
- The stop condition tripped. On the tune half at 0.90 and above, the rules would have fired on 21 of 67 German absorption `truth` pairs and 7 of 41 Italian ones. The user chose to label the pairs rather than hide them.

### Task 5: The `label` role, its pair field and the schema

**Files:**

- Modify: `matching/declared.py`, `phase_providers/phase_entity_match.py`, `schema/entity-match.schema.json`
- Modify: the six GLEIF `entity-match.json` and `index-mappings.json` files
- Modify: `scripts/check_name_variant_rules.py` (docstring only, where it says the rules tag `explains`)
- Test: `tests/test_name_variant_rule.py`, `tests/test_declared_links.py`, `tests/test_entity_match_schema.py`, `tests/test_gleif_configs.py`

**Interfaces:**

- Consumes: `rule_fires(rule, pred, cand, ctx)` and `DeclaredRule` from Task 1.
- Produces: role `label`; `DeclaredLinks.labels(pred: EntityDoc, cand: EntityDoc, ctx) -> list[str]`, the names of every `label` rule that fires, in rule order. Pairs carry `labels: [<rule name>, ...]` only when at least one fired. `classify` is unchanged and never returns `label`.

Decisions:

- `ROLES` stays `("truth", "explains")`: it is the tag order `classify` walks. Add `LABEL_ROLE = "label"` and accept `ROLES + (LABEL_ROLE,)` at load.
- A `name-variant` rule must have role `label`. Refuse `truth` (existing message) and `explains` with a message that says a name shape cannot tell a related company from a group-internal merger, so a name rule may only label.
- `label` is accepted on `key` and `shared` rules too, with no other change to their checks.
- The pair writer calls `labels` beside `classify`, inside the same `declared_links is not None` branch.
- Mapping: `"labels": {"type": "keyword"}` after `declared_by` in each of the six GLEIF `index-mappings.json`. FDIC mappings are not touched: no FDIC rule labels.
- Configs: in all six GLEIF configs, both name rules get `"role": "label"` and `"same_field": "HQ_LOCAL"`. Copy the US `declared_links` block verbatim to the country configs, as Task 3 did.
- Schema: the rule `role` enum gains `label`, `kind` gains `name-variant`, the rule item gains `same_field` (string), `variant_words` (array of strings, `minItems` 1) and `variant_regex` (string), and the block gains `legal_forms` (array of strings). The descriptions say what each is for in plain words, as the existing ones do.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_entity_match_schema.py::test_every_shipped_entity_match_config_validates`, parametrized over `sorted(Path(REPO).glob("*/configuration/*/entity-match.json"))`, asserting `config_schema.validate_mapping("entity-match", raw, str(path)) == []`. Its docstring says why: the first name-variant configs failed the schema and no test noticed, and the sweep's `validate` step would have refused all six GLEIF steps.
  - `tests/test_name_variant_rule.py`: change the fixtures' role to `label` and move each "fires" assertion from `classify` to `labels`. Add `test_a_label_never_changes_the_tag` (a pair that fires a label rule and no other rule classifies as `("none", None)` and labels as `["<rule name>"]`; one that also fires a truth key rule classifies as truth and still carries the label). Add `test_a_name_variant_rule_cannot_explain` (role `explains` raises `ValueError` naming the rule).
  - `tests/test_declared_links.py`: the pair writer writes `labels` when a label rule fires and omits the key when none does, beside the existing `declared_by` tests.
  - `tests/test_gleif_configs.py`: set `NAME_VARIANT_LOCATION = "HQ_LOCAL"`. Each case asserts `links.labels(...)` (`["gleif-name-series"]`, `["gleif-name-role-word"]` or `[]`), and that `classify` gives `("none", None)` on every case.
- [ ] **Step 2: Run them and confirm they fail** for the expected reasons: the schema test fails on the six GLEIF configs, and the others fail on `label` or `labels`.
- [ ] **Step 3: Implement** the decisions above.
- [ ] **Step 4: Run** the changed test files, `tests/test_config_liveness.py`, the full suite and ruff. Run prettier on the changed JSON files. Commit.

### Task 6: Read with or without labels

**Files:**

- Modify: `scripts/sample_declared_bands.py`, `utils/declared_measure.py`
- Test: the existing tests of those two modules (find them with `grep -l sample_bands tests/`)

**Interfaces:**

- Consumes: the `labels` pair field from Task 5.
- Produces: `sample_declared_bands.py --skip-labeled` and `--label NAME`, mutually exclusive. `sample_bands` rows gain `"labels": pair.get("labels", [])`.

- [ ] **Step 1: Write the failing tests.** These are the cases:

  - `--skip-labeled` draws no pair that has a non-empty `labels`.
  - `--label gleif-name-series` draws only pairs whose `labels` contain it.
  - With neither, the draw is the same as before for the same seed. This guards reproducibility of existing samples.
  - Each row carries `labels`, `[]` when the pair has none.

  Do the filtering in a pure function `filter_by_label(pairs, skip_labeled: bool, label: str | None) -> list[dict]` in `scripts/sample_declared_bands.py`, applied after `select_half` and before `sample_bands`, so it can be tested without a cluster.

- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** The printed summary line names the label filter used, so an output file can be traced to how it was drawn.
- [ ] **Step 4: Run** the full suite and ruff. Commit.

### Task 7: Re-sweep

- [ ] **Step 1:** Read the `run-entitopia` skill's "Re-running on a loaded cluster" GLEIF row. Each re-run takes the next same-day generation and moves the alias, and the earlier generations stay.
- [ ] **Step 2:** Run the six steps one at a time, in the background: `.venv/bin/python execute_project.py --project=GLEIF-Entities --step=<step>` for `lei-absorption`, `lei-absorption-de`, `lei-absorption-it`, `lei-reappearance`, `lei-reappearance-de` and `lei-reappearance-it`. That's about 6 hours in all. Confirm each finished with no error, its `validate` phase passed, and its alias moved. Check the new index maps `labels` as `keyword`.

### Task 8: Measure and record

**Files:**

- Modify: `GLEIF-Entities/README.md`, and the root `README.md` or `run-entitopia` skill table where the new schema guard belongs

- [ ] **Step 1:** For each of the six new pair indexes, run `scripts/measure_declared_links.py --half tune` with `--index <concrete index>`. Confirm recall and the per-band `truth`, `explains` and `none` counts equal the previous generation's. Labels change no tag, so any difference is a defect: stop and investigate.
- [ ] **Step 2:** Count the labelled pairs per label, by tag and score band, on the tune half. Use an aggregation on `labels`, `declared` and a `total_score` range. Also count the absorption `none` pairs at 0.95 and above per country, with and without labelled pairs (`report` half). That's how much shorter the reading list gets for a reader who skips labels.
- [ ] **Step 3: Update the README:**
  - **A new results section** after "Three-country evaluation": what the labels are and how they're used, the Task 4 and Step 2 counts, the `HQ_LOCAL` ruling, and how to read with and without them (`--skip-labeled`, `--label`, or a `labels` term query). Say plainly that a reader who skips labelled pairs skips the group-internal mergers too.
  - **Hazard 23:** a related-by-name rule that hides pairs would hide group-internal successions. Guarded by the load-time refusal in `matching/declared.py`, `tests/test_name_variant_rule.py` and the Task 3 and Task 5 config tests.
  - **The schema guard:** name `test_every_shipped_entity_match_config_validates` where the README lists guards. It's a new guard, so it needs an entry.
  - **Rewrite follow-up 1 as done, and rewrite the "related rows are the larger product" bullet** in plain words: pairs that are plainly connected but that GLEIF's relationship records leave unlinked. Avoid "Level 2 gap finding" and "declared link" without a definition.
  - **Rejected alternatives**, kept with their reasons: tagging `explains` (with the Task 4 numbers), a derived stem column, and re-tagging in place.
- [ ] **Step 4:** Run prettier, the anonymization check (`--range origin/main...HEAD`) and the full suite; commit. Then ask the user before pushing or opening a PR.
