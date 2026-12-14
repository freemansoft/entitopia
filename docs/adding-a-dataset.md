# Adding a dataset to entitopia

Guidance for onboarding or evaluating a new data source. It complements the reference material rather than repeating it: the [top-level README](../README.md) documents the hazards and the verification commands, and each project's README documents its own datasets. This covers the framing and the judgement calls that sit between them.

## What this project is for

Entitopia finds **the same real-world entity hiding behind different records**, when no field matches exactly.

The fraud pattern: an entity is shut down — licence revoked, ordered out of service, deregistered — and shortly afterward a _new_ entity appears reusing the old one's infrastructure. Same address, same phone, same equipment, a name that is a near-miss. The operator changes just enough to defeat exact-match lookups.

Detection rests on two legs, and **a dataset is only a primary source if it supports both**:

1. **Similarity** — names that sound alike or abbreviate, addresses that normalize to the same string, shared phones, emails, or physical assets.
2. **Lifecycle timing** — a termination on one record and a creation on another, close together. Without dates you can find duplicates but not _succession_, and succession is what separates fraud from a data-quality problem.

A dataset with identity fields but no dates still earns a place as a corroborating source. But if no dataset in the project carries lifecycle events, the project can only do duplicate detection — say so rather than shipping a matcher that cannot tell the difference.

## Where the details live

These documents sit next to the config they describe and get updated when it changes, so they are the source of truth:

| Document                                                                                       | Covers                                                                                                                                                                                                                                                                                                                                                                                                             |
| ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [README](../README.md) § Common data-loading hazards                                           | The ten failure modes, each with the incident behind it and the test that guards it: dynamic typing, legacy dates, inert analyzers, validation caps, missing `id_field`, stale enrichment, dropped documents under enrich back-pressure, same-day re-runs writing into the earlier run's index, a measured sweep that reads as matcher failure, and a list-valued field that fails every candidate search it is in |
| [README](../README.md) § Local Elasticsearch                                                   | The verification commands — `_analyze`, `_simulate`, `_mapping`, enrich counts                                                                                                                                                                                                                                                                                                                                     |
| [README](../README.md) § Inside `entity-match`                                                 | How retrieval and scoring divide the work, and the `seed_signals` / `conclusive` / `ignore_values` knobs                                                                                                                                                                                                                                                                                                           |
| [DOT-Commercial](../DOT-Commercial/README.md) § Enriched field mappings                        | Why every enriched field is pinned, with the measured before/after                                                                                                                                                                                                                                                                                                                                                 |
| [DOT-Commercial](../DOT-Commercial/README.md) § Name and address analyzers                     | The two-encoder decision, suffix stopping, the street subfield split — with measurements                                                                                                                                                                                                                                                                                                                           |
| [Chameleon matching design](superpowers/specs/2026-07-30-chameleon-carrier-matching-design.md) | Signal semantics, scoring, guards, and the Known Limitations that record what is still wrong                                                                                                                                                                                                                                                                                                                       |
| Open work items in each README                                                                 | What is known-broken right now. Check before assuming a behaviour is correct.                                                                                                                                                                                                                                                                                                                                      |

## Workflow

### 1. Measure before configuring

```bash
.venv/bin/python scripts/profile_dataset.py <path.csv>
.venv/bin/python scripts/profile_dataset.py <path.csv> --key col_a --key col_b
```

Act on every WARNING it prints — each corresponds to a real incident and names its consequence. Then use its cardinality split, which decides what a field can be:

- **Fingerprint** (high cardinality) — can carry a match on its own.
- **Filter** (low cardinality) — can select a population or corroborate, never establish.

**This is the judgement most often got wrong, and the profiler exists because of it.** A field can look like a strong fingerprint and be worthless. One dataset's "legal process agent" was documented as harder to fake than a business address; measurement found **89 distinct values across 1.43M rows**, so two unrelated entities share one about 6% of the time by chance. It shipped as a rarity-weighted corroborator at weight 0.04 instead of the strong signal it appeared to be.

If two random records share a value more than roughly a percent of the time, that field cannot carry a match. Weight it by rarity or use it only as a filter.

Once you have profiled, `scripts/new_project.py` writes the mechanical half for you:

```bash
.venv/bin/python scripts/new_project.py --project My-Project --csv mystep=path/to.csv
```

It emits the directory layout, per-column mappings, aliases and phase lists — and **what it generates does not run**. Every decision it refuses becomes a `__TODO_*__` key that `validate` rejects, so the marker list it prints is your work queue. It refuses the document key, the analyzers, and everything in `entity-match.json`, because those are the judgement calls the rest of this document is about.

Be clear-eyed about how much it saves. Measured against the hand-written CMS mapping for the same extract, generated and hand-written base types agreed on 3 of 10 shared columns — every disagreement being a column a human mapped `text` so it could carry analyzed subfields for matching. The generator maps those `keyword` because it will not decide whether you are matching on them. It removes the typing; the thinking is still yours.

### 2. Decide the shape

The **shape** of every config file is already documented and machine-checked — see [`schema/README.md`](../schema/README.md). Point your editor at those schemas before writing config by hand; they give completion and inline errors, and they reject an unknown key rather than ignoring it. What follows is the part they cannot decide for you.

Work through these, consulting the documents above for the specifics:

- **Field types** — pin everything you will query, join on, or score. Identifiers and codes are `keyword` even when numeric.
- **Dates** — decide per field: ISO-mapped with a conversion script, or `keyword` and parsed client-side. Legacy formats and century pivots are covered in the hazards section.
- **Document ID** — a natural key, or a composite. The profiler tests uniqueness and distinguishes real collisions (key is wrong) from byte-identical rows (composite correctly collapses them).
- **Analyzers** — only if this dataset carries identity fields to match on.
- **Enrichment** — only if it decorates another index.
- **Signals** — which fields become scored evidence, and at what weight. Name signals also need the population's legal forms kept out (2d).
- **Seeding** — which of those signals may _retrieve_ candidates (`candidates.seed_signals`), not merely score them. This is a separate decision from weight and it sets the ceiling on recall: a pair the seed query never returns cannot be scored at any threshold.
- **Junk values** — `ignore_values`, keyed by field path, for placeholders that would otherwise read as evidence.

### 2a. If your data has no dates, say so in the config

A dataset with identity fields and no lifecycle events can find duplicates but not succession. That is expressed by **omitting the `lifecycle` block** and setting `population.mode` to `all-entities`: no temporal signal, no gap guards, no direction claimed. `CMS-Providers/configuration/hospital-duplicates/` is a worked example — four config files, 5,419 records, 3,835 pairs, and no framework code.

Two things that example is worth reading for:

- **Its metrics deliberately avoid the other project's vocabulary.** No `canary`, no `triage`. Those name a fraud shape, and a duplicate sweep over hospital records is finding legitimate multi-record facilities. Importing the words would make resemblance read as an accusation.
- **Its name analyzer stops generic words, chosen by measurement.** `HOSPITAL` appears in 52.7% of facility names. Leaving such words in produced thousands of pairs sharing nothing else; stopping them removed 59% of the low band without losing a single pair above 0.70.

### 2b. How candidate retrieval uses your config

The candidate search has no settings of its own. Its order and its filter are built from settings you already write, so a new dataset gets them by filling those in correctly:

| Retrieval behaviour                                                  | Built from                                                    | When it is absent                   |
| -------------------------------------------------------------------- | ------------------------------------------------------------- | ----------------------------------- |
| Last tie-break, which makes the order the same on every load         | `entity.key`                                                  | Cannot be: `entity.key` is required |
| Among equal scores, the registration nearest the shutdown goes first | `lifecycle.registration_date` and `lifecycle.shutdown_date`   | Skipped; ties fall to the key       |
| Filter to the gap window, so capped slots go to emittable candidates | those dates plus `scoring.min_gap_days` and/or `max_gap_days` | No filter                           |

They are derived rather than configurable on purpose. The window must equal the scorer's own gap gate: set separately, it could be made narrower than the gate and drop pairs the scorer would have kept, with nothing reporting it. The tie-break must end on a unique field to be total, and the entity key is the one unique field every project declares.

Why the order matters at all: most predecessors match more records than `max_candidates`, and BM25 ties hundreds of name matches at the cutoff. Sorted on BM25 alone, Lucene broke those ties by segment layout, which changes on every load; measured on unchanged DOT-Commercial data, 2026-11-06, a reload lost 2,234 pairs and gained 1,793, all 16 lost pairs scoring ≥ 0.60 among them.

What your mappings must provide, because the sweep refuses to start otherwise:

- **`entity.key` sortable**: keyword or numeric, not `text`. A text key fails every candidate search.
- **`lifecycle.registration_date` mapped as `date`**. On a keyword field the candidate sort fails every search, and the window filter compares text, silently dropping dates in any form other than ISO, such as FMCSA's legacy `12-SEP-25`.

**Keep the registration date out of a nested object.** Elasticsearch cannot read a nested field from the top-level candidate query or its sort script without a nested query, which this search does not use. Nothing is lost: every candidate is kept and ties fall back to the key. But the dataset gets neither the window nor the proximity ordering, so the sweep logs a warning at startup naming the nested object rather than refusing to run. Verified 2026-11-07 on a scratch nested index, where a candidate registered six years outside the window was still returned. The shutdown date has no such limit, because it is read from the predecessor's own record in Python.

### 2c. If your data records successions, use them as known matches

Most datasets cannot say whether a match is right, so a sweep's score stays an opinion. A dataset whose source records "this entity was succeeded by that one" (the FDIC's `NEWCERT`, a registry's successor field) can say, and that turns tuning from guesswork into a measurement. [`FDIC-Banks`](../FDIC-Banks/README.md) is the worked example.

- **Declare the links.** Add a `declared_links` block naming each recorded succession as a `truth` rule and each non-succession relationship (a shared parent, a multi-step chain) as an `explains` rule. Keep them apart: counting siblings as truth makes recall mostly a measure of sibling retrieval. Set `complete_truth: true` only if the source really records every succession, because that is what lets an undeclared pair count as a false match for precision.
- **Check the denominator before the number.** `scripts/measure_declared_links.py --project P --step S --index <pair index> --half report` prints the recall denominator and every exclusion (a target absent from the index, a successor outside the window, a predecessor with no date). A recall figure over links the sweep could never reach is a configuration problem that reads as a matcher failure.
- **Tune on one half, report on the other.** `--half tune` and `--half report` select links by a stable hash of the predecessor key. Choose weights and thresholds from `tune` only, then quote `report`. Where `complete_truth` is false (GLEIF-Entities), tune by hand-read precision instead and keep the registered successions as a tripwire: recall against an incomplete record is not the target. Otherwise the published figure describes how well the matcher was fitted.
- **Choose the overlap from the data.** `--gaps` bins the days from each predecessor's shutdown to its successor's registration. Pick the overlap in the valley between a cluster near the shutdown (reappearance) and one years earlier (absorption), not at a coverage percentile, and run the two as separate sweeps whose windows meet there. The overlap is not a key of its own: it sets reappearance's `scoring.min_gap_days` to −overlap and absorption's `scoring.max_gap_days` to −overlap − 1. If there is no valley, keep 180 days and say so, as FDIC-Banks does.
- **A date sentinel is not a date.** Check how "not ended" is written (FDIC uses `12/31/9999`) and drop it at load, or every active record shuts down in year 9999.

**When the data records parents as well as successors, only the successor is truth.** GLEIF records both: an inactive entity's own successor, and each entity's direct and ultimate parent, fund manager, umbrella fund, master fund and head office. A parent may share its subsidiary's name and headquarters, so the pair can score like a succession, but the parent did not take the business over, and counting it as truth makes recall a measure of how often parents are retrieved. Make the recorded successor the one `truth` rule and every other relationship an `explains` rule. Declare each relationship in both directions (the predecessor naming the candidate as its parent, and the candidate naming the predecessor as its own), plus a `shared` rule for two entities with one parent, so a related pair stays out of the findings whichever side carries the field. A multi-step chain needs the same care: when A names B and B names C, the A–C pair is the registrar's own record, not a finding, so compute each chain's end before loading and explain pairs that share one, as the FDIC's `ULTCERT` already does. The truth rule itself must be a forward key, read from the predecessor's own field, because recall needs each predecessor's right answers as a fixed list. A reverse or shared rule puts them on other records, which only a search of the whole index could collect, so a pair could be tagged truth that recall never counts; `declared_links` refuses either kind as truth. [`GLEIF-Entities`](../GLEIF-Entities/README.md#sweeps) lists its rules.

Anonymization follows the tag: the two entities of a `truth` pair may be named, because the registrar recorded that succession; an `explains` or `none` pair never may. The README's hazard 9 names the tests guarding each failure above.

### 2d. Keep legal forms out of both name signals

If your names carry legal forms (`LLC`, `Inc.`, `GmbH`, `S.r.l.`, `N.A.`), keep them out of the name evidence. A shared legal form says two parties are the same kind of company, not the same company. It is easy to miss, because it inflates the score by a few hundredths rather than producing an obvious false match. On GLEIF, pairs matching only on an exact address totalled 0.243, and a shared `GmbH` or `LLC` lifted them to 0.28–0.34. Two places need the list, because the two name signals see different tokens:

- **`name-token` takes a `legal_forms` list.** It compares the words of the `clean` subfield, which keeps every word, so the signal deletes the listed forms from both names itself before comparing.
- **The phonetic analyzers' stop filter must stop the same forms.** Phonetic subfields hold sound codes, and a code can't be matched against a word list. So a form has to be removed before encoding, by the stop filter in the analyzer chain (`carrier_suffix_stop`, `institution_word_stop`, `entity_word_stop`, `hospital_generic_stop` are the existing ones). Stop filters apply at index time: adding a form means reindexing the source before any sweep sees it.

The effect on `name-token`, with `<A>`, `<B>` and `<C>` standing for distinctive name words:

| Names compared                       | Score before | Score after   | Why                                              |
| ------------------------------------ | ------------ | ------------- | ------------------------------------------------ |
| `<A> GmbH` vs `<B> GmbH`             | 0.42         | 0.0           | Sharing a legal form is no evidence              |
| `<A> <B> S.r.l.` vs `<A> <C> S.r.l.` | 0.58         | 0.42          | Only the real shared word counts                 |
| `<A> GmbH` vs `<A> AG`               | 0.42         | 1.0           | A change of form no longer dilutes the same name |
| `<A> S.r.l.` vs `<A> SRL`            | 0.42         | 1.0           | Two spellings of one form                        |
| `GmbH` vs `<A> GmbH`                 | 0.75         | not evaluable | Nothing left to compare, like an absent name     |

Write each entry the way the analyzer tokenizes it:

- **Dotted forms become one token with spaces.** The standard tokenizer keeps `S.r.l.` whole and `punct_white` turns the dots into spaces, so the token is `s r l`. List `s r l`. `name-token` also drops the spaced spelling `S R L` when all three letters are present. A stop filter can't do that, so in the phonetic arms the spaced spelling survives. Never stop single letters to catch it: that deletes every initial in every name.
- **A form that repeats a letter** (`s a s`, `l l c`) only matches as its dotted token in `name-token`. As loose words it would be `{s, a}` and strip the initials of `S. A. <A>`.
- **Spelled-out forms are separate words.** In `name-token` list the phrase (`societa per azioni`); it is dropped when every word is present. In the stop filter list each word that is specific to the form (`azioni`), since the filter stops words one at a time.
- **Accents are folded,** so `Società` arrives as `societa`. `legal_forms` entries are folded the same way, so either spelling works there. Stop-filter entries must be written folded.

To find the forms, count them in your own data as the stop lists were counted (GLEIF-Entities' "Name stop list" describes the method). Look up the country's legal-form codes rather than guessing. Then add your config to `SHIPPED` in `tests/test_legal_forms.py`, with the forms it must drop written in the test. `test_every_shipped_name_token_config_is_listed` fails until you do. The same module checks that each phonetic arm's stop filter covers every form your `legal_forms` names.

### 3. Verify against a live cluster

Configuration that parses can be entirely inert. The commands are in the top-level README; the discipline is: **after every change, ask the cluster what it actually did** rather than trusting that the config was accepted.

The check that matters most is not "does this produce tokens" or "did the load report success" — it is **"do the specific records I expect to match actually match."** Build a small synthetic pair that should trigger the signal you just configured, run it end to end, and confirm that signal appears in the output with the contribution you expect.

## Judgement calls the reference docs do not make for you

These are decisions, not lookups. They come up on every dataset.

**A signal that cannot be evaluated must return "unknown", not "zero".** Missing data means the signal drops out and remaining weights renormalize. Scoring it as zero similarity penalizes an entity for sparse records, which is backwards — and a dataset with 23% blanks will produce mostly-unknown signals, correctly. Blank must never match blank.

**Do not weight several signals that read the same underlying field.** Measured consequence: a pair with a byte-identical address and a 45-day succession gap scored _below_ threshold and was dropped, while two unrelated entities sharing one common word scored above it. The `min_signals` half of this is now handled structurally — `PairScorer` counts distinct evidence sources rather than signal instances, so several arms over one field collapse to one — but the weighting itself is still a judgement call.

**Seed candidate retrieval on discriminating fields only.** Seeding on a value shared by 9% of the corpus returns essentially random candidates and buries the real ones.

**But a field too weak to seed on is not the same as a field that should not seed.** These are opposite failures and both are real:

- Seeding on a _common_ value floods the candidate set with noise. That is the rule above.
- **Declining to seed on a rare, decisive one silently caps recall at zero for an entire fraud profile.** A shared vehicle identifier was scored but not seeded, so an entity that changed its name, address and phone while keeping its equipment could never be retrieved — no threshold, weight, or `max_candidates` value would surface it, because the query never returned the record at all. Raising `max_candidates` from 100 to 500 across a full sweep cost 4× the runtime and produced **zero** new top-tier findings, because relevance ranking already had the reachable ones near the top. The unreachable ones stayed unreachable. (Near the top, but not all inside it: BM25 ties hundreds of name matches at the cutoff, and before the query sorted on a total order, which side of 500 a candidate landed on changed from one load to the next. Measured on unchanged data, 2026-11-06: 16 pairs scoring ≥ 0.60 appeared in one load's sweep and not the next.)

The test is not "is this field rare enough to rank well" but **"if two records shared only this field, would I want to see the pair?"** If yes, it must seed, regardless of what else it does.

**A unique identifier is only unique until you measure it.** Fields that look like globally-unique keys are exactly where placeholders hide, because the systems producing them require a value and the humans filling them in do not always have one. Measured in FMCSA crash reports: the literal VIN `GGGG` on 158 carriers, `UNKNOWN` on 79, `99999999999999999` on 51. A binary "shared identifier" signal scores 1.0 on those, so every pair that both filed a placeholder reads as a perfect identity match, and seeding on one retrieves all 158 at once. **Before trusting any identifier field, run a `terms` aggregation on it and look at the head of the distribution.** Then handle what you find in both places — `ignore_values` for what you can name, and a frequency threshold for what you cannot.

**Averaging cannot express "this one fact settles it".** A weighted mean dilutes a decisive signal in proportion to how many other signals exist. A shared vehicle identifier at its original weight of 0.08 contributed ~0.11 to a pair sharing nothing else, well under a 0.35 floor, so the strongest available evidence was discarded while weaker corroborated pairs passed. Raising the weight enough to clear the floor unaided (~0.46 here) makes that signal dominate every _other_ pair it touches, which is a worse outcome. Mark the signal `conclusive` instead: it is a guard, not a weight, so it changes only the pairs where that evidence stands alone.

**Choose each name matcher on your own sweep, not on a benchmark.** A matcher that wins on synthetic edits can still lose on real data, because synthetic edits test whether a true variant survives, not how many unrelated names sit one edit apart. Fuzzy word matching (`fuzzy_edits`) kept the most edited carrier names of any matcher at a 1% false-match rate, then added 3,722 to 7,177 mostly unrelated carrier pairs and 541 hospital pairs on the real sweeps, so both shipped projects leave it off. Run the same process for any new dataset before turning on a matcher that changes how names compare:

1. Measure the candidates on the dataset's own name field: `scripts/compare_name_matchers.py` for exact words, fuzzy words, edit distance and trigrams, and `scripts/compare_phonetic_encoders.py` for the phonetic encoders.
2. Run the sweep with the setting and without it, and compare the two by pair id with `scripts/compare_pair_ids.py`. Equal counts prove nothing: a pair lost and a pair gained in one score band cancel.
3. Break the lost and gained pairs down by score band and by what they matched on, and count how many existing pairs crossed each top tier.
4. Read a sample of the gained pairs and the tier crossings locally, and never copy the names anywhere.
5. Keep the setting only when the pairs it adds look like real matches.

Where the data comes from predicts the answer. Typos are rare in a curated or validated registry, and the ones that exist may be deliberate. They are common in data people type in themselves, such as CRM records, which is where typo tolerance is most likely to pay.

**Check whether a new dataset can join at all.** Every dataset currently in the project links via a shared identifier. One that has no such key is not a drop-in enrichment source — it needs either a fuzzy pre-join or a parallel sweep whose output corroborates the main one. That distinction changes the size of the work substantially, so resolve it before estimating.

**Flag inconsistencies you notice in passing, even outside your task.** The recurring failure here is a mismatch nobody looked for — a join field typed differently on two sides, an analyzer naming a column that was renamed, an enrichment carrying a payload that gets discarded at the last hop. Several real bugs were found exactly that way, including the `dot_number` type boundary now recorded in the open work items, which surfaced while assessing an unrelated candidate dataset.

**When a measurement contradicts a document, trust the measurement and update the document.** That is how this material got written.

## Working in this repo

- Everything runs from `.venv/bin/python`, never the system Python.
- `ruff check .` must pass; JSON and Markdown are prettier-formatted.
- Mappings and analyzers are immutable on a live index — edit config, delete the index, re-run `index-create`/`index-map`, reload. Deleting is expected. **Delete by explicit name and read the response**: a wildcard is refused with an HTTP 400 body rather than a failing exit code, so it is easy to silence and leave the index alive. See the [top-level README](../README.md) § Local Elasticsearch for the trap and its symptom.
- Record what you measured in the project's README: cardinality numbers, the key choice and its evidence, and any signal you rejected and why. The rejected signals are the expensive part to rediscover.
- Conventions are in [CLAUDE.md](../CLAUDE.md).
