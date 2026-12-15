# Entitopia

## Purpose

Entitopia is a **configuration-driven framework for loading data into Elasticsearch and matching entities across it**. You describe indexes, analyzers, enrichment policies, ingestion pipelines, and matching rules in JSON; the framework executes them. The goal is that adding a new dataset means writing configuration, not code.

The initial focus is **entity resolution** — finding records that describe the same real-world thing despite differing spelling, punctuation, abbreviation, or deliberate obfuscation — but nothing in the framework is specific to that.

### Reference implementations

The framework ships with four example projects. They exist to prove the framework works against real, messy, public data, and each one is where that dataset's specifics live:

| Project                             | Dataset                                                                           | What it proves                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ----------------------------------- | --------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`CMS-Providers`](CMS-Providers/)   | Medicare provider data (~5.6M rows across three datasets)                         | Scale, composite document IDs, and phonetic/fuzzy analyzers on names and addresses. No enrichment.                                                                                                                                                                                                                                                                                                                                                   |
| [`DOT-Commercial`](DOT-Commercial/) | FMCSA commercial trucking data (~25M rows across seven datasets)                  | Multi-dataset enrichment, two-level enrichment chains, ingestion pipelines, and entity matching — detecting "chameleon carriers" that reopen under a new ID.                                                                                                                                                                                                                                                                                         |
| [`FDIC-Banks`](FDIC-Banks/)         | FDIC BankFind institution records (27,838 institutions, one dataset)              | **Measured** entity resolution: the FDIC records each bank's successor, so a sweep can be scored against known matches. Two sweeps (reappearance and absorption) split at one overlap window, with recall and precision reported on a half of the links kept apart from tuning.                                                                                                                                                                      |
| [`GLEIF-Entities`](GLEIF-Entities/) | GLEIF golden copy (3,508,047 legal entities and 494,092 relationships, two files) | Measurement against an **incomplete** record: GLEIF registers a successor only when the filer reports one, so precision cannot be measured. Registered successions only tag known ones out of the review list and act as a regression tripwire; tuning is by precision from a hand-read sample of each score interval. Parent, fund and branch relationships become `explains` rules, and successor chains are followed to their end before loading. |

Each project has its own README covering its datasets, the steps it runs, its index relationships, and the dataset-specific problems solved there. **This README covers the framework and the hazards common to any dataset.**

Adding a new dataset? Start with [docs/adding-a-dataset.md](docs/adding-a-dataset.md) — it walks the decisions in order and points back here for the details.

### A note on the numbers in this document

Every record count, distinct-value count, match count and percentage here is a
**point-in-time measurement against one extract**, kept because the _magnitude_
is what makes an argument concrete — "two different dates returned the same
39,400 documents" lands where "some dates collided" does not.

A precise number is not the same as a true one. This document has carried a
retracted figure — "36,788 of 5,647,567 documents dropped" — for weeks, quoted
across three files, because it was specific enough to sound measured and nobody
checked it against a mapping. Cite the measurement _and_ how it was taken.

They are not invariants. The source agencies republish on their own schedules,
so row counts drift, placeholder values come and go, and a threshold tuned
against one extract can behave differently against the next. Treat a number
here as evidence that a problem is real and roughly how big it was, never as a
value to assert against in a test or to expect on your own download. If a
measurement you take disagrees with one written here, **trust yours** and
update the document — that is how this material was written in the first place.

## Glossary

Two vocabularies meet in this repo: **entity resolution**, where most terms come from record-linkage research, and **Elasticsearch**, where they come from the engine. Several words mean something narrower here than in general use, and a few — `seed`, `signal`, `suppression` — appear in both worlds with different senses. This section is the reference; the rest of the README assumes it.

### Matching and entity resolution

- **Entity resolution** — deciding that two records describe the same real-world thing when no field matches exactly. The alternative to an exact join, and the reason this project exists.
- **Sweep** — one full run of the `entity-match` phase: walk a population of interest, retrieve candidates for each, score every pair, write what survives. "The sweep" is the noun used throughout for that pass.
- **Predecessor / successor** — the two halves of a pair. The predecessor is drawn from the population being investigated (in DOT-Commercial, carriers ordered out of service); the successor is a candidate that may be the same operation continuing under a new identity. Direction matters: the pair is an assertion that the successor _followed_ the predecessor.
- **Pair** — one predecessor plus one candidate successor, scored together. The unit written to the output index.
- **Candidate** — a record retrieved as a possible successor for one predecessor, **before** any scoring. Retrieval and scoring are separate: being a candidate means "worth comparing", not "matches".
- **Candidate generation / retrieval** — the step that produces candidates. It sets the ceiling on what can ever be found, because a record never retrieved cannot be scored at any threshold.
- **Blocking** — the classical record-linkage name for candidate generation: partition the corpus so only plausible pairs are compared, avoiding the N² comparison. This project uses a relevance-ranked query rather than strict partitions, and calls it **seeding**.
- **Seed** — to retrieve candidates from a predecessor's own values. A signal that can do this is **seedable**.
- **Seed clause** — one Elasticsearch query clause built by a signal from the predecessor's values, e.g. a `match` on a phonetic name subfield or a `terms` on shared VINs. Produced by `signal.seed_clauses()`.
- **Seed query** — all the seed clauses for one predecessor, combined into a single `bool.should` query with `minimum_should_match: 1`. What actually runs against the index.
- **`seed_signals`** — the config list naming which signals may seed. A signal absent from it still scores pairs; it just cannot widen the search. This is the single most consequential recall setting in the project.
- **Truncation / the candidate ceiling** — the seed query is capped at `max_candidates`. When a predecessor returns that many hits, real matches beyond the cap were cut off and the run says so. Common name tokens make this the normal case, not the exception. Two things keep the cut honest. The query sorts in a total order (BM25, then registration nearest the shutdown, then the entity key), because BM25 alone ties hundreds of candidates at the cutoff and Lucene then breaks the tie by segment layout, which changes on every load. And for a lifecycle project it filters to the scorer's gap window, so the capped slots go to candidates the scorer could emit.
- **Signal** — one kind of evidence that two records are the same entity: name similarity, a shared address, a shared phone, timing between shutdown and re-registration. Each returns a score in `[0.0, 1.0]`, or `None`.
- **Not evaluable (`None`) vs no similarity (`0.0`)** — the distinction the whole scoring model rests on. `None` means the evidence is missing on one or both sides and the signal drops out; `0.0` means it was compared and disagreed. Conflating them penalizes a record for having sparse data. Blank must never match blank.
- **Evidence source** — the set of underlying fields a signal reads. Several signals over the same fields (two phonetic encoders plus a cleaned form of one name) are one source, not three, so corroboration counts sources rather than signals.
- **Identity signal vs corroborating signal** — an identity signal can establish that two records are the same (name, address, shared phone, shared VIN). A corroborating one only strengthens a link that already exists — timing proximity is meaningless on its own when hundreds of thousands of records were shut down.
- **Conclusive signal** — a signal marked `"conclusive": true` in config, whose firing reports the pair even when the blended score falls below `min_total_score`. For evidence that settles the question rather than merely supporting it. Averaging cannot express "this one fact is decisive": a shared VIN scoring 1.0 at its original weight of 0.08 (0.16 since the rebalance) left a pair sharing nothing else at ~0.11 against a 0.35 floor.
- **Weight / blended score / `total_score`** — each signal's configured share of the verdict, and the weighted mean of the signals that were evaluable. **It is uncalibrated confidence, not probability.** Nothing has been fitted against known outcomes, so 0.9 does not mean 90% likely.
- **Renormalization** — dividing by the summed weight of the _evaluable_ signals rather than all configured ones, so missing data neither helps nor hurts.
- **Guard** — a threshold a pair must clear to be reported at all: `min_signals` (enough distinct evidence sources), `require_identity_signal` (at least one identity signal actually fired), `min_total_score` (the score floor). A pair can fire several signals and still be rejected.
- **Strong band** — an _analysis convention_, not a setting: the subset of output worth a human's time. For DOT-Commercial that is a pair re-registered within a year of shutdown, scoring ≥ 0.70, sharing a VIN or a phone/email. Elsewhere in the docs this is also called the **reviewable set**. It exists because raw output is dominated by low-scoring noise.
- **Fingerprint vs filter** — a high-cardinality field that can identify an entity, versus a low-cardinality one that can only narrow a population. Confusing the two is the most common configuration error here; see [Measure the data first](#measure-the-data-first).
- **Non-identifying value** — a value that cannot establish identity even though two records genuinely share it. Two kinds, needing the same treatment: outright **placeholders** (`UNKNOWN`, `(000) 000-0000`, a VIN of `GGGG`), and values that are **entirely correct but widely shared** — a filing agent's email, a corporate parent's phone. The second kind cannot be repaired, because nothing is wrong with it.
- **Suppression / exclusion / ignoring** — the same operation under three names: removing a non-identifying value from consideration so it neither seeds retrieval nor scores as a match. Deliberately done at query time, not by editing the data, because the value is often correct and the audit trail is worth keeping.
- **`ignore_values`** — values an operator declares non-identifying, keyed by field path (`"*"` for all fields). Covers what is known in advance.
- **Frequency scan** — the automatic half: a per-field pass over the corpus at sweep start that finds values shared by too many records to identify anything. Covers what nobody knew to declare. Both halves merge into one per-field ignore set.
- **`max_shared_records`** — how many records may share a value before the frequency scan treats it as non-identifying. Per field, because the right number belongs to the attribute: siblings legitimately share a phone; two records sharing a VIN is already suspicious.
- **Rarity weighting (IDF)** — scoring a shared value by how rare it is, rather than treating every match equally. Used where a field is real evidence but a weak one.
- **Declared link** — a relationship the data itself records between two entities, named in `declared_links` in `entity-match.json`, such as the FDIC's recorded successor of a closed bank. Every emitted pair is tagged `declared: truth | explains | none` with the name of the rule that fired (`declared_by`). The point is to measure a sweep against something other than opinion, so a pair is tagged and kept, never dropped for being explained: dropping the truth pairs would destroy the measurement. A rule recognizes a related pair one of three ways: a forward key (the predecessor's own field names the candidate, as a recorded successor or a parent does), a reverse key (the candidate's field names the predecessor, as a child names its parent) or a shared value (both name the same parent or the same chain end). GLEIF-Entities declares every parent relationship both ways, a parent rule and a child rule, so a pair is explained whichever side is the parent. Only a forward key may be `truth`, because recall needs each predecessor's right answers listed on its own record, and the other two kinds put them on other records.
- **Undated band** — the pairs whose candidate has no registration date, counted apart from the score intervals: `undated` and each interval's `none_undated` in `scripts/measure_declared_links.py`'s output, and a stratum of its own in `scripts/sample_declared_bands.py`. The window cannot check such a pair's timing, so an absorption sweep, which keeps undated candidates, would otherwise mix pairs nobody could date into the dated intervals' counts and samples. In GLEIF-Entities' absorption sweep they are 17,403 of the report half's 66,908 pairs.
- **Truth link** — a declared link whose role is `truth`: a recorded succession. Truth links alone form the known-match set, which is the recall denominator, the target of retrieval accounting and the source of the gap distribution. A pair tagged `none` is a finding; a `truth` pair is the matcher agreeing with the registrar.
- **Explains link** — a declared link whose role is `explains`: a recorded relationship that is not a succession (a shared holding company, a multi-step merger chain). It keeps the pair out of the findings and out of the precision figure's false matches, and is not counted toward recall. Counting parents and siblings as truth would make recall mostly a measure of sibling retrieval.
- **Overlap window** — the span of days between a predecessor's shutdown and a candidate's registration that a sweep will consider, set by `scoring.min_gap_days` and `scoring.max_gap_days`. A negative lower bound is the overlap: an operator who forms the new company before the old one stops trading has a successor registered before the shutdown, and it is still a reappearance. The scorer's gate, the candidate search's filter and the `temporal` signal's look-back all read this one setting, so they cannot disagree.
- **Absorption sweep** — the companion to a reappearance sweep, covering candidates registered before the overlap window began and not yet ended at the shutdown: an established company taking the business over. Its window starts where the reappearance window ends, so each pair belongs to exactly one sweep. It runs without a `temporal` signal, since an established company being alive at the time proves little.
- **Tune half / report half** — a stable hash of the predecessor key assigns each truth link to one of two halves. Weights and thresholds are tuned on `tune` and recall and precision are quoted from `report` (GLEIF-Entities tunes by hand-read precision instead and keeps recall as a tripwire), so the quoted figures describe how well the matcher works and not how well it was fitted.
- **Chameleon carrier** — the DOT-Commercial target: a trucking company shut down for safety or insurance reasons that reopens under a new identifier while reusing the same addresses, phones, vehicles, and near-identical names.

### Elasticsearch

Terms are linked to the official documentation where a fuller treatment helps.

- **[Index](https://www.elastic.co/guide/en/elasticsearch/reference/current/documents-indices.html)** — the store documents live in. This project creates date-stamped indexes (`carriers-2026.08.02-000001`) behind a stable **alias** (`carriers-000001`), so a reload can build a new index and swap without downtime. The swap is one atomic `update_aliases` call that detaches the previous index as it attaches the new one, leaving the alias naming exactly one index. That matters more than it sounds: an alias naming two indexes is not an error, it just returns every document twice. Pass `--retain-aliases` to keep the previous index attached, which is only ever wanted for a deliberate read-side cutover.
- **Document / `_id`** — one record. `id_field` in config makes the `_id` deterministic from the data, so re-running a load overwrites rather than appends. Without it, every rerun duplicates the corpus.
- **[Mapping](https://www.elastic.co/guide/en/elasticsearch/reference/current/mapping.html)** — the schema: which field is which type. Immutable on a live index, which is why the development loop deletes and rebuilds.
- **[`keyword` vs `text`](https://www.elastic.co/guide/en/elasticsearch/reference/current/keyword.html)** — `keyword` stores the value verbatim and matches exactly; `text` is broken into tokens and matched loosely. Getting this wrong is the difference between a `term` query working and silently matching nothing.
- **[Multi-field / subfield](https://www.elastic.co/guide/en/elasticsearch/reference/current/multi-fields.html)** — indexing one source field several ways at once, written `legal_name.phonetic`. This project leans on it heavily: one name is stored raw, cleaned, and under two phonetic encoders, so different signals can read different views of the same text.
- **[Analyzer](https://www.elastic.co/guide/en/elasticsearch/reference/current/analysis.html) / token / term** — the pipeline that turns text into indexed **tokens** (lowercasing, stripping punctuation, applying synonyms, phonetic encoding). A **term** is what ends up in the index. Signals compare token sets, never raw strings.
- **Phonetic encoder** — an analyzer filter that maps a word to how it sounds, so misspellings collide. DOT-Commercial uses **double metaphone** and **Beider-Morse** together because they fail differently; CMS-Providers' hospital names use double metaphone alone, which measured best there.
- **[BM25 / relevance score](https://www.elastic.co/guide/en/elasticsearch/reference/current/index-modules-similarity.html)** — how Elasticsearch ranks text matches, rarer terms counting for more. Distinct from this project's `total_score`: BM25 orders the seed query's candidates, then the signals score them independently.
- **[`bool` query](https://www.elastic.co/guide/en/elasticsearch/reference/current/query-dsl-bool-query.html)** — combines clauses. `should` = optional and score-contributing, `must_not` = exclusion, `minimum_should_match` = how many optionals must hit. The seed query is a `bool.should` with `minimum_should_match: 1`.
- **[`terms` aggregation](https://www.elastic.co/guide/en/elasticsearch/reference/current/search-aggregations-bucket-terms-aggregation.html) / bucket / `min_doc_count`** — counts the most common values of a field. The frequency scan is exactly this, with `min_doc_count` set just above the sharing limit so only over-shared values come back.
- **[Term vectors / `_mtermvectors`](https://www.elastic.co/guide/en/elasticsearch/reference/current/docs-multi-termvectors.html)** — retrieves the analyzed tokens for documents. Fetched from Elasticsearch rather than recomputed in Python so scoring sees exactly what the index sees, with no risk of a local phonetic implementation drifting from the plugin's.
- **[Point in time (PIT)](https://www.elastic.co/guide/en/elasticsearch/reference/current/point-in-time-api.html) / `search_after`** — a consistent snapshot plus a cursor, for paging past the 10,000-result limit. How a sweep walks tens of thousands of predecessors without the corpus shifting underneath it.
- **[Refresh](https://www.elastic.co/guide/en/elasticsearch/reference/current/near-real-time.html)** — newly indexed documents are not searchable until a refresh, by default up to a second later. A recurring source of silent bugs here: anything reading documents written moments earlier sees nothing and reports success.
- **[Ingest pipeline / processor](https://www.elastic.co/guide/en/elasticsearch/reference/current/ingest.html)** — transformations applied as documents are indexed: parsing dates, attaching enrichment.
- **[Enrich policy / enrich index](https://www.elastic.co/guide/en/elasticsearch/reference/current/ingest-enrich.html)** — joins data from another index onto a document at ingest time. The policy is a **point-in-time snapshot**: it must be re-executed to see new data, and forgetting is one of this project's documented hazards ([hazard 6](#6-enrichment-policies-go-stale-without-erroring)).
- **`parallel_bulk` / 429 / rejected execution** — the bulk indexing helper, and what happens when Elasticsearch is asked for more than it can queue. A 429 here is **permanent data loss**, not a retry, because `parallel_bulk` has no retry support ([hazard 7](#7-enrichment-back-pressure-drops-documents-and-the-count-looks-like-deduplication)).

## How it works

A **project** is a directory containing configuration and data. Running it executes **steps** in order; each step runs one or more **phases**.

```mermaid
flowchart LR
    CSV[Source CSV] --> Populate

    subgraph project["--project directory"]
        Config[configuration.json<br/>defines steps and phases]
        PhaseCfg[per-step phase config<br/>index-mappings, pipelines, ...]
    end

    subgraph phases["phases, per step"]
        direction TB
        Create[index-create<br/>index + alias]
        Map[index-map<br/>field types + analyzers]
        Policies[enrichment-policies<br/>build enrich indexes]
        Pipelines[pipelines<br/>ingest processors]
        Populate[index-populate<br/>parallel bulk load]
        Match[entity-match<br/>score entity pairs]
    end

    Config --> phases
    PhaseCfg --> phases

    Create --> Map --> Populate
    Policies -.->|enrich source| Pipelines
    Pipelines -.->|transform on ingest| Populate
    Populate --> Index[(Elasticsearch index<br/>loaded entities)]
    Index --> Match --> Output[(Elasticsearch index<br/>candidate pairs)]
```

### `execute_project.py` command line options

- `--project=` project directory containing configuration and data
- `--step=` run a single step
- `--phase=` run a single phase within the selected steps
- `--num-rows=` cap the rows loaded per dataset, overriding each index-config's `num_rows`
- `--retain-aliases` leave the previous index on the alias instead of swapping (see the flag's help for why this is off by default)
- `--preflight` read-only: run the checks every run makes before its first phase, report them, and exit without running a phase (0 when nothing would stop the run, 2 otherwise). Today the only check is the enrich-policy one below. It is not a dry run: it does not predict what the phases would do.
- `--fix-bound-pipelines` when a stale enrich policy is held by an ingest pipeline, delete the pipeline so the policy can be replaced. Done only when the same step recreates that pipeline later in the run.

```bash
.venv/bin/python execute_project.py --project=CMS-Providers
.venv/bin/python execute_project.py --project=DOT-Commercial --step=carriers --phase=index-map
.venv/bin/python execute_project.py --project=DOT-Commercial --preflight
```

**Every run checks enrich policies before its first phase.** Each run points its policies at that day's index, and Elasticsearch can neither edit a policy in place nor delete one an ingest pipeline uses. On a cluster loaded on an earlier day, that used to stop a reload midway, after earlier steps had already created new indexes and moved aliases. Now the check predicts it: without `--fix-bound-pipelines` the run stops with exit 2 before writing anything, naming each policy and pipeline. With the flag it deletes each blocking pipeline, which its own step's `pipelines` phase recreates. It refuses when a pipeline belongs to another step, or when `--phase` leaves out the `pipelines` phase, because deleting it then would leave an index with no pipeline.

### Steps

Steps bundle related work. They are declared in a project's `configuration.json`. Each step's configuration lives in `project/configuration/<step>/`, one file per phase.

```mermaid
flowchart LR
    Target["--project"]
    Target-->Config --> ConfigFile[configuration.json]
    Target-->Data

    Config-.->Step1[Step 1]
    Config-.->Step2[Step 2]
    Config-.->Step3[Step 3]

    Step1-.->Phase11[Phase ...]
    Step1-.->Phase12[Phase ...]
    Step1-.->Phase13[Phase index-populate]

    Step2-.->Phase21[Phase ...]
    Step2-.->Phase22[Phase ...]

    Step3-.->Phase31[Phase index-populate]
```

### Phases

Each step contains zero or more phases. Phases are the units of work, implemented in [`phase_providers`](phase_providers):

1. `index-create` — create an index and alias
1. `index-map` — apply field mappings and analyzer settings
1. `enrichment-policies` — create enrichment policies and their enrich indexes
1. `pipelines` — create Elasticsearch ingestion pipelines
1. `index-populate` — load data into an index, directly or through a pipeline
1. `entity-match` — score pairs of related entities and write ranked candidates to an output index
1. `validate` — check a step's configuration against its schema, against itself, and against the live index mapping, and fail the run before any work if it is wrong. A step lists it before the phases it protects: first in a load step, after `index-map` in a sweep step

#### Inside `entity-match`

Retrieval and scoring are separate problems, and a match must survive both. A pair the seed query never returns cannot be scored at any threshold, so recall is set by seeding, not by the signal weights.

```mermaid
flowchart TB
    Sel[PopulationSelector<br/>the swept population] --> Seed

    subgraph retrieve["retrieval — sets what CAN be found"]
        direction TB
        Seed["each signal builds its own seed clauses<br/>signal.seed_clauses, limited to seed_signals"]
        Cands["bool.should query<br/>gap-window filter · total sort order<br/>capped at max_candidates"]
        Tokens["one _mtermvectors call<br/>signal.token_subfields"]
        Seed --> Cands --> Tokens
    end

    subgraph score["scoring — sets what IS reported"]
        direction TB
        Sig["each signal scores the pair<br/>None = not evaluable, ≠ 0.0"]
        Norm["renormalize over<br/>evaluable weights only"]
        Guard{"guards<br/>min_signals · identity fired<br/>min_total_score"}
        Sig --> Norm --> Guard
    end

    subgraph exclude["exclusion — what is not identity evidence"]
        direction TB
        Scan["corpus frequency scan<br/>signal.exact_evidence_fields<br/>over max_shared_records"]
        Decl["ignore_values<br/>declared per field"]
    end

    Scan --> Ignore[(ignored values<br/>per field)]
    Decl --> Ignore
    Ignore -.->|"a filing service's email<br/>must not retrieve"| Seed
    Ignore -.->|"nor score 1.0"| Sig

    Tokens --> Sig
    Conc["a conclusive signal fired"] -.->|"bypasses the score floor only"| Guard
    Guard -->|kept| Out[("Elasticsearch index<br/>chameleon-candidates")]
    Guard -->|rejected| Drop["discarded"]
```

Retrieval and exclusion are wired to the same values on purpose. If a value could seed but not score — or the reverse — the sweep would retrieve candidates it then refuses to credit, which reads as a silent recall loss rather than an error.

Five configuration knobs shape this, all in the step's `entity-match.json`:

- **`candidates.seed_signals`** — which signals may retrieve, not merely corroborate. Each signal builds its own clauses, so this list is the whole extent of what the sweep can reach. A signal absent here still scores pairs; it just cannot widen the search. `agent` is deliberately excluded: 87 BOC-3 agents cover 519,139 filings, so seeding on one returns essentially random carriers.
- **`signals[].conclusive`** — when this signal fires, report the pair even if the blended total falls under `min_total_score`. For evidence that is decisive rather than merely strong. A weighted average of eight signals cannot express "this one fact settles it": a shared VIN scored 1.0 at its original weight of 0.08 (0.16 since the rebalance), so a pair sharing nothing else totalled ~0.11 against a 0.35 floor and was discarded. Only the score floor is bypassed — `min_signals` and `require_identity_signal` still apply.
- **`signals[].fuzzy_edits`** — on a `name-token` signal, `"AUTO"` counts two words equal when they are within Elasticsearch's `fuzziness: AUTO` edit budget (none up to 2 letters, one up to 5, two beyond, judged on the shorter word). `"AUTO:low,high"` moves the thresholds as Elasticsearch's own syntax does; `"AUTO:4,6"` leaves three-letter words, mostly initials, to exact matching. Both shipped projects leave it off, because on their real sweeps it added more unrelated pairs than typos (see the closed work item). Before turning it on for a new dataset, measure it by pair id as [`docs/adding-a-dataset.md`](docs/adding-a-dataset.md) describes. Exact words left a one-letter typo costing the whole distinctive word, and the phonetic signals fare worse: a typo changes the sound code while a look-alike with the same surname keeps it. `scripts/compare_name_matchers.py` measured the gap before this existed. It changes scoring only; a typo'd name is still retrieved only through a seed signal such as address or phone.
- **`signals[].legal_forms`** — on a `name-token` signal, the legal forms (`LLC`, `GmbH`, `S.r.l.`) dropped from both names before they are compared. A shared legal form says two parties are the same kind of company, not the same company, so it must never create a match or be the only name evidence a pair has. A name that is nothing but a legal form scores `None`, like an absent name. `name_clean` keeps legal forms as words, so the signal drops them itself rather than requiring every source to be reindexed. A dotted form reaches the scorer as one token with spaces (`S.r.l.` becomes `s r l`) and a spaced one as separate words, so a multi-word entry matches either way, and an entry that repeats a letter (`s a s`) only as the dotted token, so it never strips a name's initials. The phonetic arms read sound codes, so they cannot take this list; their analyzers' stop filters drop the same forms instead: a dotted form as its one token, any other form word by word. `tests/test_legal_forms.py` requires every shipped `name-token` signal to drop its population's forms, and every phonetic arm's stop filter, found through the source mapping, to drop them too.

  What the list does to the `name-token` score, with `<A>`, `<B>` and `<C>` standing for distinctive name words:

  | Names compared                       | Before | After         |
  | ------------------------------------ | ------ | ------------- |
  | `<A> GmbH` vs `<B> GmbH`             | 0.42   | 0.0           |
  | `<A> <B> S.r.l.` vs `<A> <C> S.r.l.` | 0.58   | 0.42          |
  | `<A> GmbH` vs `<A> AG`               | 0.42   | 1.0           |
  | `<A> S.r.l.` vs `<A> SRL`            | 0.42   | 1.0           |
  | `GmbH` vs `<A> GmbH`                 | 0.75   | not evaluable |

  The phonetic side, on GLEIF: `<A> <B> LLP` encoded as `[ALF, PT, LP]` before `LLP` joined the stop filter, and as `[ALF, PT]` after. [Adding a dataset](docs/adding-a-dataset.md#2d-keep-legal-forms-out-of-both-name-signals) explains how to write a new population's list. Each project README lists the forms its population drops.

- **`ignore_values`** and **`max_shared_records`** — values that carry no evidence on a given field, and how many records may share an unknown value before it stops counting as identity. Both are keyed by field path with `"*"` as a default, because a value that is junk in one attribute is fine in another: `"0"` is not a VIN but is a real street number, and a phone tolerates more sharing than a VIN does.

  Every signal that scores a shared value `1.0` is asserting that the value picks out one thing in the world, and real data breaks that promise two different ways. Outright placeholders are the obvious half — the literal VIN `GGGG` on 158 carriers, `UNKNOWN` on 79, the phone `(000) 000-0000` on 664. The subtler half is values that are **entirely correct and still not identifying**: a permit-filing service, an insurance agency, or a corporate parent puts its own phone or email on every carrier it files for, so one address legitimately covers hundreds of unrelated carriers. Measured here: 200 email addresses sit on more than 20 carriers each, the largest on 755.

  That second half is why this is a query-time exclusion rather than a data-cleaning pass. There is nothing to repair — the filing service's email really is that carrier's contact address. It just cannot establish that two carriers are the same operation. Deleting it would destroy correct data and the audit trail with it.

There is no knob that removes candidates by category. One was planned for GLEIF-Entities, to keep funds and branches out of the candidate sets, and not built: excluding them retrieved 139 of the tune half's absorption truth links instead of 146, because some registered successors are themselves funds ([`GLEIF-Entities/README.md`](GLEIF-Entities/README.md#where-the-absorption-links-are-lost)).

#### Lifecycle window and declared links

Two optional blocks of `entity-match.json` turn a sweep from "pairs that look alike" into something that can be measured. Both default to the behaviour a project had before they existed, so DOT-Commercial and CMS-Providers are unchanged by them. Their keys are in [`schema/README.md`](schema/README.md).

**The window is one setting read three times.** `scoring.min_gap_days` and `scoring.max_gap_days` bound the days from a predecessor's `lifecycle.shutdown_date` to a candidate's `lifecycle.registration_date`. The scorer gates on them, the candidate search filters on them so capped slots go to candidates the gate could pass, and the `temporal` signal looks back as far as `min_gap_days` and discounts a successor registered before the shutdown by its own `before_shutdown_scale` (default 0.5). The look-back used to be a constant of 180 days, so widening the window in configuration moved what was retrieved while the signal kept scoring against the old curve. `tests/test_lifecycle.py` pins that the signal now follows the setting.

Three more settings stop a window from reading "not evaluable" as "inside":

- **`lifecycle.end_date`** is the candidate's own end. A candidate that ended before the predecessor shut down took nothing over, so retrieval and the scorer both drop it; a candidate with no end date is kept as still operating.
- **`scoring.undated_candidates`** is `keep` (default) or `exclude`. Two sweeps that must partition the links would otherwise both emit every undated candidate, so reappearance sets `exclude` and absorption sets `keep`.
- **`scoring.undated_predecessors`** is `unbounded` (default) or `skip`. A predecessor with no shutdown date either searches the whole index or is counted in the run totals and given no search.

**Declared links tag, they do not filter.** `declared_links.rules` each name a `role` (`truth` or `explains`) and a `kind`: `key`, where a predecessor field holds the candidate's entity key (and `reverse` reads the candidate's field against the predecessor's key), or `shared`, where both sides carry the same non-ignored value. When several rules fire, `truth` wins. A rule with role `label` writes its name into the pair's `labels` list instead and never changes the tag; the `name-variant` kind, which compares the two names at one address (two companies whose names differ only by a series number or a word such as `Holding`), may only label, because the same name shapes mark registered mergers inside one group. `sample_declared_bands.py --skip-labeled` or `--label NAME` filters a draw on labels. `complete_truth: true` states that the truth rules cover every real succession, which is what makes an undeclared pair presumptively a false match and so makes precision measurable; without it only recall is reported. A sweep records how many truth links it declared, retrieved and emitted in the pair index's `_meta.declared_accounting` and fails if links exist and none were retrieved, because that means the tag or the search is broken and every number from the run is meaningless. `scripts/measure_declared_links.py --project P --step S --index <pair index> --half tune|report` recomputes recall per link (retrieved versus emitted, with the denominator and every exclusion printed) and `--gaps` bins the days from shutdown to successor registration, which is how the overlap is chosen (`--gaps fine` narrows the bins near the shutdown). Its output holds no entity names. It also counts every pair per score interval by tag (`pairs_in_band`) and keeps the links and pairs whose successor has no registration date apart (`undated`, the undated band). Where `complete_truth` is false there is no precision, and those counts stand in for it, beside a hand-read sample per interval drawn by `scripts/sample_declared_bands.py`. [`GLEIF-Entities/README.md`](GLEIF-Entities/README.md#undeclared-successions-by-band) is the worked example.

### Data staging

Source data lives in `data` subdirectories named after the step that consumes it. Setup-only steps have no data.

```mermaid
flowchart LR
    Target-->Config --> ConfigFile[configuration.json]
    Target-->Data
    Data-.->Step1[Step 1]-.->CSV-1
    Data-.->Step2[Step 2]-.-Empty-2[<i>Empty</i>]
    Data-.->Step3[Step 3]-.->CSV-3
```

## Common data-loading hazards

Every one of these was hit for real in at least one reference project, usually more than once. They share a signature: **the run reports success and the data is quietly wrong.** Read this section before adding a dataset. Each ends with the test that guards it, or says nothing does; a hazard with no test is avoided only by doing what it says.

### Measure the data first

Most of the hazards below are decidable before you write a line of configuration, and cheaper to find there than after a load. `scripts/profile_dataset.py` runs the measurements that catch them:

```bash
.venv/bin/python scripts/profile_dataset.py DOT-Commercial/data/carriers/carriers.csv
.venv/bin/python scripts/profile_dataset.py <path.csv> --key col_a --key col_b   # test a candidate id_field
.venv/bin/python scripts/profile_dataset.py <path.csv> --rows 200000             # sample a huge file
```

It reports, per column: distinct count, blank rate, detected date formats, and the specific conditions that break a load — columns mixing numeric and non-numeric values, identifiers carrying leading zeros, and non-ISO dates. It also splits columns into **fingerprints** (high cardinality, can identify an entity) and **filters** (low cardinality, can only narrow a population), and tests whether a candidate key is unique — distinguishing real collisions from byte-identical source rows, which call for opposite responses.

These measurements were previously done ad hoc, one throwaway snippet at a time, which is why the same mistakes recurred across datasets. Run it before configuring; act on every WARNING it prints.

**Guarded by:** `tests/test_profile_dataset.py`.

### Then check the config against the data

Profiling tells you what a column contains. It cannot tell you what that column will _become_, because that depends on the mappings — and **an unpinned column is indexed as `text` regardless of what its values look like**, since the loader hands Elasticsearch strings so the mappings can do the typing. `scripts/check_mapping_coverage.py` compares the two:

```bash
.venv/bin/python scripts/check_mapping_coverage.py --project=DOT-Commercial
.venv/bin/python scripts/check_mapping_coverage.py --project=CMS-Providers --step=hospitals
```

For each step it reports columns with no pin (and the type their own values argue for), pins naming a column the CSV no longer has, and non-ISO date columns — which are the one case where neither `text` nor a naive `date` pin is right. It exits non-zero when anything is unpinned, so it can gate a reload.

This exists because the two halves were never compared. When the loader stopped inferring types, 66 fields across three DOT-Commercial datasets silently changed type, with no error anywhere; the four datasets that were already fully pinned moved not one field. Run both scripts before configuring, and again before any reload.

**Guarded by:** `tests/test_mapping_coverage.py`.

### 1. Dynamic type inference silently drops or breaks documents

Elasticsearch infers a field's type from the first document that carries it. That inference is made under concurrency, so it is not even deterministic across runs — and once made, non-conforming values fail with `document_parsing_exception` and **the whole document is rejected**, not just the field.

Observed failures, each verified against a mapping rather than inferred from a column's contents:

- An ID inferred as `float` in one index and `keyword` in another made an enrichment policy match **zero** documents (DOT-Commercial `crashes.dot_number`).
- Enriched object fields inferred as `text` rather than `keyword`, so `term`/`terms` queries matched nothing — an uppercase query value never matches the lowercased analyzed token (DOT-Commercial predecessor selectors).
- A step whose `index-mappings.json` named another step's index. GLEIF-Entities' German and Italian sweeps were copied from the US ones with only `index-config.json` renamed, so `index-map` put their mapping on the US pair index and left theirs dynamically mapped (`declared` and `run_id` as `text`). Every phase logged success, and the measurements came out identical to a correctly mapped re-run (checked on 2026-11-28 for four sweeps, both halves), because the values queried are single lowercase words. It surfaced only when a country sweep ran on a day the US index did not yet exist. `index-map` now refuses a mapping file whose index differs from the one the step creates.

**The rule: pin every field you rely on in `index-mappings.json`.** Identifiers and codes are `keyword` even when they look numeric. Anything an enrich policy writes onto a document must be mapped explicitly, because the enriched value inherits the _target_ index's mapping, not the source's.

**Two entries were removed from that list on 2026-08-12 because measurement contradicted them, and the reason they were wrong is worth more than the entries were.** Both claimed a mixed numeric/non-numeric column was inferred as a numeric type, dropping rows: 36,788 of 5,647,567 for DOT-Commercial `insp_carrier_state_id`, and 62 rows plus mangled leading zeros (`00602` → `602`) for CMS-Providers `ZIP Code`. Neither could happen through this loader even then. `pd.read_csv` was called with no `dtype`, so **pandas resolved each column's type once over the whole file before Elasticsearch saw a document.** A column that mixes types resolved to `str`, every value arrived as a JSON string, and dynamic mapping picked `text`, which accepts all of them. Measured at the time: `insp_carrier_state_id` inferred `str` and both the pre-fix and post-fix indexes held all 5,662,304 rows; `DAC_NationalDownloadableFile.csv`'s ZIP column inferred `str`, kept its 62 `…ND` values, and preserved all 294,151 leading-zero ZIPs unmangled.

The pins stay — `keyword` is right for these columns regardless — but the danger was the opposite of what had been written down. **A column was at risk precisely when it was _uniformly_ numeric in the file pandas saw**, because pandas then handed Elasticsearch actual numbers: `Hospital_General_Information.csv`'s ZIP column inferred `int64`. A mixed column was self-protecting; a clean one was the trap. That is no longer a live hazard — the loader now reads every column with `dtype=str`, so the mappings do the typing and pandas types nothing (see the closed item on leading zeros). It is recorded because of how the wrong version survived: both retracted entries described plausible mechanics in convincing detail — a named exception, concurrency, row counts to five figures — and lasted across three documents for weeks because the inference was assumed from the data, never read from a mapping. Checking took two `curl`s.

**Guarded by:** `tests/test_csv_load_utils.py` (every column loads as a string, so the mappings do the typing), `tests/test_mapping_coverage.py` (unpinned columns are reported), `tests/test_mapping_target.py` (every shipped mapping file names the index its step creates, and `index-map` refuses one that does not; every step with a label rule maps `labels` as `keyword`) and `tests/test_dot_number_join_contract.py` (every joined dataset pins `dot_number` as `keyword`; its pipeline cases need the cluster).

### 2. Legacy date formats, and why mapping them as `date` is worse

Source data frequently carries non-ISO dates. FMCSA supplies Oracle-style `01-JUN-74`. Elasticsearch's dynamic date detection does not recognize it, so the field silently becomes text.

Mapping it as `dd-MMM-yy` is **worse than leaving it broken**: Java's `yy` pattern pivots to 2000–2099, so a 1974 registration becomes **2074**.

The framework's answer, and the pattern to copy:

- Map the field as `date` with **ISO only**.
- Convert in a Painless `script` ingest processor, applying an explicit century pivot.
- **Validate the result is a real calendar date** — construct it (`LocalDate.of`) rather than pattern-matching digits. A shape-valid but impossible value like `9999-99-99` or `2021-02-29` passes a regex and then costs you the entire document at index time.
- Attach an `on_failure` handler that **removes the field**, so a script failure drops a value rather than a record.

When a date is only ever read client-side, mapping it `keyword` is the safer choice — ISO strings still sort and range-query correctly because they compare lexicographically.

**Guarded by:** partly. `tests/test_profile_dataset.py` checks that `dd-MMM-yy` columns are flagged, and `tests/test_signals.py` pins the century pivot for dates the scorer parses. No test runs the Painless conversion in the ingest pipelines.

### 3. Analyzers referencing columns that no longer exist are silently inert

Elasticsearch accepts a mapping for a field that never appears in the data. It applies nothing, and dynamically maps the real column as plain `text` instead. All three CMS-Providers datasets shipped this way after CMS renamed its columns: the phonetic and cleaning analyzers were configured, looked correct, and never ran.

**Verify analyzers against real data, not against the mapping file.** `GET <index>/_analyze` and a `_mapping` check on the actual field names will catch this in seconds.

**Guarded by:** `tests/test_config_liveness.py`, which covers the validate phase's check of every field the config names against the live mapping.

The same test module covers a second form of this failure: an `exact-identifier` signal that names a `phone_fields` or `text_fields` entry whose mapping declares no `<field>.keyword` subfield. The signal seeds with a term query on that subfield and the shared-value scan aggregates on it, so on a bare `keyword` field both read nothing, the seed retrieves nothing and no value is ever suppressed, while scoring still runs and the sweep logs success. A bare-keyword website field did exactly this in FDIC-Banks, and the only symptom was counts identical to a run without the signal. `validate` now reports it (`_check_identifier_keywords` in `utils/config_liveness.py`).

### 4. Validation samples left switched on in production config

`num_rows` in `index-config.json` caps the load. A sample left at `50000` makes a "full" run silently truncate — and if that index then feeds an enrichment policy, the truncation propagates into everything enriched from it. Set `num_rows: null` for full loads.

**Guarded by:** nothing. Check `num_rows` by hand before a full load.

### 5. Missing `id_field` duplicates every row on rerun

Without `id_field`, Elasticsearch generates document IDs, so re-running a load against the same index appends rather than overwrites. Set `id_field` to a natural key, or to a JSON list of columns that `compute_id()` joins with `|` into a deterministic composite key. Verify the key is actually unique against the full dataset before trusting it.

**Guarded by:** `tests/test_id_utils.py` and `tests/test_phase_index_populate.py` pin deterministic keys, including the fallback for a row whose key is blank. Nothing requires a step to set `id_field`.

### 6. Enrichment policies go stale without erroring

An enrich policy is a **point-in-time snapshot** of its source index. It does not track later changes. Ways this bites:

- A policy bound to a live pipeline **cannot be deleted**. The rebuild used to fail with a conflict that was caught and logged as a warning, so the run continued against the _old_ snapshot. The phase now refuses to execute a policy that disagrees with config, and the check before the first phase predicts the block; see `--preflight` and `--fix-bound-pipelines` above. This left a policy pinned to a 5,000-row validation sample across a full 5.6M-row production run, silently cutting enrichment coverage from ~572K matches to ~4K.
- Worse, and now fixed: `delete_policy`, `put_policy` and `execute_policy` used to share one `try`. On any cluster loaded before, the delete raised `ConflictError`, the put then raised `resource_already_exists_exception`, and **`execute_policy` never ran at all** — so the previous run's enrich index stayed live. On a reused cluster that index was frequently _empty_: carriers loaded with no `out_of_service_orders` field, the population selector (then `PredecessorSelector`, now `PopulationSelector`) matched zero records, and the chameleon sweep logged a tidy `0 pairs` that is indistinguishable from "this data contains no chameleons". Execution is now unconditional, and a policy that cannot be replaced is compared against config rather than executed blind.
- If a source index is missing when policies rebuild, the loop aborts and every policy after it keeps its previous snapshot (see open items).

**After rebuilding policies, check the enrich index document count** rather than trusting an `acknowledged: true`. `phase_enrichment_policies.py` now does this for you: it compares each enrich index against its source and logs an ERROR when the enrich index is empty while the source is not. That is the difference between a run that reports success and a run you can believe.

The measured signature of the bug, for recognition: the step completes in **~1 second** and the enrich index holds **0 documents**. Correctly rebuilt, the same step takes **~3 minutes** and the counts match exactly.

**Guarded by:** `tests/test_phase_enrichment_policies.py` (a stale or empty policy fails the run) and `tests/test_bound_pipelines.py` (the preflight and `--fix-bound-pipelines`).

### 7. Enrichment back-pressure drops documents, and the count looks like deduplication

An enriched load can silently come up short. `parallel_bulk` cannot retry — it has no `max_retries` — so a 429 from the enrich coordinator discards that document permanently. A full DOT-Commercial run lost **91,439 of 2,085,534 carriers (4.4%)** this way.

What makes it dangerous is how the shortfall reads afterwards. Every dataset here uses a deterministic `id_field`, so an index legitimately holding fewer documents than its CSV has rows is normal — repeated keys upsert. A 4.4% gap looks exactly like that, and it is tempting to write it off. Confirm which one you are looking at:

```bash
# rows the loader read vs documents that landed
curl -s "localhost:9200/carriers-000001/_count"
tail -n +2 data/carriers/carriers.csv | cut -d, -f1 | sort -u | wc -l
```

If the **distinct key count** equals the CSV row count but the index holds fewer, nothing was deduplicated and documents were lost. `phase_index_populate.py` also logs the truth directly — `N of M documents failed to index into ...` — so read that line before drawing conclusions from a document count.

The fix is the enrich coordinator queue sizing in the Docker section above. Reruns are idempotent, so reloading fills the gap once the queue is large enough.

**Guarded by:** nothing. The fix is the queue sizing in `docker/compose.yml`, and no test checks the `N of M documents failed` line.

### 8. Index names and same-day re-runs

Every `index-config.json` names its index `<step>-{now/d}-000001`, so two runs on one day used to resolve to the same name. The second `index-create` was refused with `resource_already_exists_exception`, logged as a warning, and every later phase wrote into the first run's index. A re-sweep therefore produced a **union of two sweeps under one name**: pairs both runs emitted were overwritten by `_id`, and pairs only the earlier run emitted stayed behind. Nothing errored, and the earlier sweep was gone as a comparison baseline. The index settings were also not reapplied, so a same-day reload after an analyzer change kept the old analyzers.

The trailing number is now a generation:

- `index-create` takes the next free one. The first run of the day gets `-000001`, a second gets `-000002`, and the alias moves to it. The earlier index is left intact, so the two can be compared, and is deleted by hand when no longer needed.
- `index-map`, `index-populate`, `entity-match` and the enrich policies use the **newest generation of today's index**, which is the one this run's `index-create` just made. Running one of those phases on its own with `--phase` therefore writes into today's newest index, as it did before. When no index exists for today, `index-map`, `index-populate` and `entity-match` refuse rather than let Elasticsearch auto-create one without the analyzers. A step marked `"persistent": true` in `index-config.json` (today only `chameleon-validation`) keeps the index its alias already names instead of taking a new generation.
- A refused create now **fails the run**. The usual cause, a name collision, is gone, so a refusal means Elasticsearch rejected the settings. Carrying on would let `index-populate` auto-create the index with dynamic mappings and none of the analyzers.
- The enrich-policy preflight predicts the same names, so it judges a same-day full reload the way it judges a reload on a new day: a policy that will need repointing and is held by a pipeline is reported before anything is written.

Verified 2026-11-08 by running CMS-Providers `hospital-duplicates` twice: the runs created `hospital-duplicates-2026.11.08-000001` and `-000002`, each held the same 3,627 pair ids, and the alias ended on `-000002`.

**Guarded by:** `tests/test_dated_index_generations.py`, `tests/test_rerun_guards.py` and `tests/test_alias_swap.py`. The `run-entitopia` skill's re-run table lists the other ways a re-run hides earlier work, with their guards.

### 9. A measured sweep can read as matcher failure when the configuration is at fault

Declared links make recall computable, and every way of getting the figure wrong makes a working matcher look broken or a broken one look sound. Each is silent:

- **A declared path that never fires** tags every pair `none` and reads recall as zero. The paths are checked against the live mapping by `validate`, but a mapped field can still hold nothing usable (dropped on reload, or emptied by a too-broad `ignore_values`). So the sweep also fails when its truth rules name no successor for any searched predecessor, and when truth links exist but none were retrieved. A truth rule recall cannot count (`shared`, or `reverse`) is refused at load.
- **Recall over links the sweep could never reach** (a target absent from the index, dated outside the window, or ended before the shutdown) quotes a matcher failure that is really a denominator. Such links leave the denominator and are still counted by exclusion reason.
- **A pair of sweeps whose windows overlap or leave a gap** counts a pair twice, or leaves a succession in neither sweep, so recall reads low and nothing reports it.
- **A tune/report split that moves between runs** lets figures be fitted to the links they are quoted on. The hash is stable and keyed on the predecessor.
- **A date sentinel loaded as a date.** The FDIC's `12/31/9999` "not ended" value became a real shutdown in year 9999 for every active bank.
- **A short or error-page download kept as the data**, which every later phase then loads.
- **A bare street compared across towns.** FDIC lists a number-less "Main Street" for 1,481 banks, and on `ADDRESS` alone each matched every other at 1.0. A town-qualified `STREET_LOCAL` field fixed it; the measured effect is in [`FDIC-Banks/README.md`](FDIC-Banks/README.md).
- **An exclusion written as the values to keep.** A population that lists the allowed categories with `any` silently drops every record whose category is blank. The `not` clause excludes the unwanted value instead and keeps the blanks.
- **A duplicate registration read as a succession.** GLEIF marks the second registration of one legal entity `DUPLICATE` and has it name the first as its successor, so the pair is one entity under one name: the easiest recall there is, and none of it real. The GLEIF population excludes them with a `not` clause.
- **A recall figure resting on undated successors without saying so.** An absorption sweep keeps candidates with no registration date, so some of its truth links count although no window checked their timing: 52 of GLEIF absorption's 521 report-half links. The measurement reports them under `undated`.
- **A zero-weight seed deleted as unused.** GLEIF's reappearance sweep carries `hq-street-seed`, an `address` signal at weight 0 that only retrieves. It seeds because seeding selects signals by type (`matching/candidates.py`) and `address` is in `seed_signals`. Deleting it reads as tidying and quietly undoes a tuned retrieval gain.
- **A golden copy read wrong before loading.** A date converted to UTC from its offset lands a day early and can move a succession into the other sweep, a self-successor can never be retrieved, and a relationships file from another publish attaches stale parents. Each loads cleanly; [`GLEIF-Entities/README.md`](GLEIF-Entities/README.md#hazards) lists them with their tests.

Two more guards protect the naming rule rather than the figures. The anonymization scanner extracts identifiers by pattern, and a 20-character LEI matched none, so text quoting one would have scanned clean without being looked up. And the band sampler's rows carry the paired entities' real names, so a sample written where git does not ignore it could be committed.

**Guarded by:**

- `tests/test_lifecycle_window.py`: retrieval and the scorer gate read one window, including the undated rules.
- `tests/test_lifecycle.py`: the temporal signal's dates, look-back and before-shutdown discount come from the configuration.
- `tests/test_declared_links.py`: each rule kind fires, placeholders never do, and the half assignment is stable.
- `tests/test_declared_accounting.py`: the declared, retrieved and emitted counts, and that retrieving none, or a truth field that names no successor, fails the run.
- `tests/test_measure_declared_links.py`: unreachable links leave the recall denominator, the output names no entity, and a pair index from another step, a superseded source or a sweep without declared links is refused. Every key FDIC-Banks' figures are quoted from keeps the value it had before `undated` and `pairs_in_band` were added, undated links are counted both where they are measured and where they are excluded, and the fine gap bins are those of FDIC-Banks' overlap table.
- `tests/test_succession_window_pairs.py`: the two sweeps' windows partition time and agree on lifecycle, population and declared links, for FDIC-Banks and GLEIF-Entities alike.
- `tests/test_population.py`: `not` excludes the selector it names and reports a cycle or an unknown name, and every shipped population builds the literal query pinned for it, so FDIC-Banks' and DOT-Commercial's did not move when `not` was added.
- `tests/test_entity_match_schema.py`: a `not` clause naming one selector validates, and a list, which reads as "none of these" but is not what the resolver does, is rejected.
- `tests/test_config_schema_shipped.py`: every shipped config file in every project validates against its schema. It once covered only DOT-Commercial and CMS-Providers, so the GLEIF configs' new rule kind was rejected by the schema with no test failing, and the sweep's `validate` step would have refused every GLEIF step.
- `tests/test_name_variant_rule.py`: a `name-variant` rule labels two names that differ only by a series token or a role word at one address, a series token beside a dotted legal form (`<FUND-A> I, L.P.`) included, and not a legal-form change, the same name, another address or no address; it may only label, and a label never changes the tag ([GLEIF hazard 23](GLEIF-Entities/README.md#hazards)).
- `tests/test_config_liveness.py`: a `term` reached only through a `not` is still checked against the live mapping.
- `tests/test_fdic_fetch.py`: the fetch rejects a stub or an error page, does not fuse records across a page boundary, and does not stop early when the server caps its pages.
- `tests/test_fdic_pipeline.py`: the `12/31/9999` sentinel is dropped before the date conversion, and `WEB_DOMAIN` is derived.
- `tests/test_fdic_street_local.py`: both sweeps compare streets only within one town.
- `tests/test_gleif_configs.py`: the reappearance sweep's zero-weight `hq-street-seed` exists and still seeds on `HQ_LOCAL.tokens`; the GLEIF population excludes `DUPLICATE`, `FUND` and `BRANCH`, as written from the project README rather than read from the config; the forward `SUCCESSOR_LEI` key is the only truth rule; a legal-address signal must carry an enforced `max_shared_records` (vacuous today, since no signal reads a legal address); the label rules' `legal_forms` hold every legal form a `name-token` signal drops, so a legal-form change the scorer ignores cannot read to them as a changed name; and the German and Italian sweeps are the US sweeps with only the country changed, so the README's comparisons measure countries rather than configurations.
- `tests/test_gleif_analysis.py`: against a scratch index built from the committed GLEIF settings, German and Italian legal forms and fillers leave no phonetic token, one name under several German or Italian legal forms (or `in liquidazione`) keeps identical codes, `Straße`, `Strasse` and `Str.` fold together in all three street analyzers, and US streets are unchanged. Skipped without Elasticsearch.
- `tests/test_gleif_fetch.py`: the fetch reads the full-file URLs from the publish, never a delta; refuses an error page, a non-200 status, a file below the floor and a body that is not a zip; and a transfer that dies leaves no file behind.
- `tests/test_gleif_prepare.py`: an offset date keeps its calendar day, a self-successor is dropped and counted, successor chains are followed to their end through splits and cycles, parents are joined onto each child, a care-of first line is not taken as the street, and a missing column, a mixed publish or a vocabulary that matches nothing is refused.
- `tests/test_gleif_pipeline.py`: a `*_LOCAL` address needs its city and region, a failed date removes only its own field, and every list column is split.
- `tests/test_sample_declared_bands.py`: the hand-review sample is capped and seed-stable per interval, draws undated pairs as their own stratum and only the requested half, draws exactly the rows it drew before labels existed when no label option is given, refuses `--skip-labeled` or `--label` on a pair index whose mapping has no `labels` field, refuses a `--label` that names no label rule of the step, and refuses an output path git would commit and a redraw over a file holding verdicts.
- `tests/test_scan_identifiers_leis.py`: the scanner extracts an LEI only when its check digits pass, looks it up where the entity key is an LEI, and reads a GLEIF `explains` pair as FLAGGED.

### 10. A list-valued field fails every candidate search it is in

A seed clause built from a field holding a list is a query Elasticsearch rejects (`[match] unknown token [START_ARRAY]`). The rejection fails the predecessor's whole candidate query, every other seed included, so that predecessor gets no candidates at all; the sweep logs one error line per predecessor and finishes. GLEIF-Entities' `OTHER_NAMES` did this to every predecessor with another name, and was caught in the first timed sample. The name signals now seed one clause per value, and a scalar field builds the same clause as before, so the FDIC-Banks and DOT-Commercial queries are unchanged.

The address and shared-identifier signals still send a field's value whole. Every field the shipped configs point them at holds one value, but Elasticsearch rejects a list in their `match` and `term` clauses too (checked with `_validate/query` on 2026-11-27), so pointing one at a list column would fail the same way.

**Guarded by:** `tests/test_signals.py` (`test_list_valued_name_field_seeds_one_clause_per_name`) for the name signals. Nothing guards the address or identifier signals against a list field.

### 11. A literal `NA`, `N/A` or `NULL` loads as no value

pandas' `read_csv` treats a whole cell equal to any of about twenty strings as missing — `NA`, `N/A`, `n/a`, `NULL`, `null` and `None` among them — and the loader used to accept that default for every project. Real data means some of them as values: GLEIF-Entities lost `ENTITY_STATUS` `NULL` on 9,133 records and Namibia's ISO country code `NA` on 109 legal and 103 headquarters addresses. Nothing errored and the document count matched the file, because a missing field is not a failed document.

The loader now reads only a blank cell as missing (`keep_default_na=False, na_values=[""]`; the second argument matters, since the first alone loads blanks as `''`). Every other cell loads as written. A step whose placeholders should stay missing declares them in `index-config.json`:

```json
"na_values": {
  "*": ["NA", "N/A"],
  "LEGAL_STREET": ["N/A", "n/a"]
}
```

Values are exact and case-sensitive, `"*"` applies to every column, and a column the CSV lacks fails the load rather than declaring nothing. Declare a value only where it is a placeholder, and do declare it there: the name and address signals do not read `ignore_values`, so a placeholder loaded as text makes unrelated records agree. That is why the shipped declarations look the way they do, measured on 2026-12-13:

| Project        | Literal cells                                          | Declared missing                                                                                                      | Loads as written                                                            |
| -------------- | ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| DOT-Commercial | 673,688 across five steps                              | all, via `"*"`: each is a placeholder (`NA` as a DBA name on 433 carriers, `N/A` as a shipper on 164,250 inspections) | nothing; the load is unchanged                                              |
| FDIC-Banks     | 1                                                      | `WEBADDR` `N/A`, which would otherwise become a shared `WEB_DOMAIN`                                                   | nothing; the load is unchanged                                              |
| CMS-Providers  | 0 in hospitals; 426 in the two unswept clinician files | `N/A` middle names and address lines                                                                                  | provider first and last names                                               |
| GLEIF-Entities | 27,585                                                 | street, city, postal and `OTHER_NAMES` placeholders                                                                   | `ENTITY_STATUS` `NULL`, `LEGAL_COUNTRY`/`HQ_COUNTRY` `NA`, one `LEGAL_NAME` |

An index loaded before this change keeps the old behaviour until it is reloaded from the CSV with `index-populate`. A `_reindex` will not fix it: it copies each document's `_source` from the old index, missing values included.

Before adding a dataset, count each column's cells holding one of pandas' default NA strings and decide, per column, whether each is a value or a placeholder.

**Guarded by:** `tests/test_csv_literal_na.py` (literals load as written, blank stays missing, declared values are missing only in their column, a misspelled column is refused, and index-populate passes the declaration through).

## Framework code vs project-specific code

The intent is that everything under the repository root is generic, and each project directory owns its own dataset specifics.

**Generic framework code** — `phase_providers/` (phase implementations), `utils/` (config loading, Elasticsearch client, CSV loading, deterministic IDs), `execute_project.py` (the driver), and [`schema/`](schema/) (JSON Schemas for every config file entitopia defines, shared by every project — see [`schema/README.md`](schema/README.md)).

**Project-owned code** — data acquisition lives with its project: [`CMS-Providers/download_cms_provider.sh`](CMS-Providers/download_cms_provider.sh), [`DOT-Commercial/fetch_commercial_carriers.py`](DOT-Commercial/fetch_commercial_carriers.py).

**`matching/`** — sweep mechanics: population selection, candidate retrieval, signal evaluation, scoring. Carries no dataset vocabulary. Everything a project knows about itself reaches it through `entity-match.json`: the entity key and the fields a pair summary shows (`entity`), the dates a gap is measured between (`lifecycle`), which records are swept and how a selector is composed (`population`), and which evidence is scored at what weight (`signals`).

This section used to carry a "known exception" recording that `matching/` was generic in structure but not in vocabulary — `CarrierDoc.dot_number`, and `matching/predecessors.py` hardcoding FMCSA field paths, the literal `"REVOKED"` and a `dot_number` sort. Both are gone; see the closed work items. The claim the change was made for, that a new dataset is onboarded by writing configuration, has since been exercised: CMS-Providers configured a `hospital-duplicates` sweep. It held only in part. The second project needed three framework fixes that DOT-Commercial could not have surfaced; the closed work item "A second project produced scored pairs" records them.

## Local Elasticsearch (Docker)

Development runs against a disposable single-node Elasticsearch in Docker, defined by [`docker/`](docker/) in this repo. Use it rather than a shared cluster: the workflow below deletes and recreates indexes constantly, because **Elasticsearch cannot change an analyzer or a field mapping on a live index.**

```bash
docker compose -f docker/compose.yml up -d --build   # build image and start
docker compose -f docker/compose.yml down            # stop, keep indexed data
docker compose -f docker/compose.yml down -v         # stop and discard all data
```

### Why a custom image

The stock Elasticsearch image will not run this project. `docker/Dockerfile` installs two analysis plugins on top of it:

- **`analysis-phonetic`** — supplies the `double_metaphone` and `beider_morse` encoders used for name matching.
- **`analysis-icu`** — supplies `icu_normalizer` and `icu_folding`, used by every name and street analyzer in both projects.

Without them, index creation **fails outright** — Elasticsearch rejects an analyzer that references an unknown filter type. It is a loud failure, not a silent one.

The server version is pinned to **9.4.1**, matching the `elasticsearch` client pinned in `requirements.txt`. Keep those two in step.

### Non-default settings, and why

Both are in `docker/compose.yml` and both exist because of failures documented above:

- **`ES_JAVA_OPTS=-Xms6g -Xmx6g`** — the 1 GB default trips circuit breakers partway through a multi-million-document load. This must fit inside the container runtime's VM, which on macOS is smaller than the host. Colima defaults to a **2 GB** VM, where a 6 GB heap fails at startup with `Native memory allocation (mmap) failed` and the container exits `70` before Elasticsearch logs anything recognizable. Size the VM first: `colima start --cpu 6 --memory 12`.
- **`thread_pool.write.queue_size=4000`** — `parallel_bulk`'s 8 threads outrun the 1000-slot default write queue on large loads.
- **`enrich.coordinator_proxy.queue_capacity=16384`** and **`max_concurrent_requests=16`** — the write queue above is _not_ the queue that overflows on an enriched load, and raising it never touched the real one. Enrichment has its own coordinator queue, defaulting to 1024. A full DOT-Commercial load rejected **91,439 of 2,085,534 carriers (4.4%)** and 2,197 inspections with `Could not perform enrichment, enrich coordination queue at capacity [1024/1024]`, while the write pool reported `rejected: 0` throughout — which is exactly why the wrong knob looked like the right one for so long. Rejected documents are **dropped, not retried**: `parallel_bulk` exposes no `max_retries` (only `streaming_bulk` does), so a 429 there is permanent. Sizing: `carriers` runs five enrich processors, and 8 threads × 500-document chunks put ~4,000 documents in flight, so a burst can demand ~20,000 lookup slots. Adding an enrich processor means revisiting this; the symptom is a 429 naming the enrich coordination queue.

Security is disabled to match `es_config.json`'s http/no-auth settings. This is a localhost development cluster; do not expose it.

### How it is used in development

The cluster is not just a place to load data — it is the only way to verify most of this project's configuration is correct, because JSON that parses can still be silently wrong.

**Check an analyzer actually does what you think**, rather than trusting the mapping file:

```bash
curl -s -XPOST "http://localhost:9200/<index>/_analyze" -H 'Content-Type: application/json' \
  -d '{"analyzer":"name_phonetic","text":"SMITH TRUCKING LLC"}'
```

This is what catches inert analyzers (hazard 3), stop filters that are not wired in, and encoder changes that do not actually collide the names you expect.

**Dry-run an ingest pipeline before loading millions of rows:**

```bash
curl -s -XPOST "http://localhost:9200/_ingest/pipeline/<name>/_simulate" -H 'Content-Type: application/json' \
  -d '{"docs":[{"_source":{"add_date":"01-JUN-74"}}]}'
```

`_simulate` is how the century-pivot and date-validation behavior in hazard 2 was verified, including the cases that would otherwise reject a whole document.

**Confirm a field is mapped the way you intended**, since a dynamic mapping looks identical until you query it:

```bash
curl -s "http://localhost:9200/<index>/_mapping/field/<field>"
curl -s "http://localhost:9200/_cat/indices?v"
```

**Check an enrich policy actually captured data** after rebuilding it, rather than trusting `acknowledged: true`:

```bash
curl -s "http://localhost:9200/.enrich-<policy-name>*/_count"
```

Because mappings and analyzers are immutable on a live index, the normal loop is: edit config → delete the index → re-run `index-create` / `index-map` → reload. Deleting the index is expected, not a failure.

**Delete by explicit name, and read the response.** This cluster runs with `action.destructive_requires_name`, so a wildcard is refused:

```bash
curl -X DELETE "http://localhost:9200/hospitals-*"
# {"error":{"type":"illegal_argument_exception",
#   "reason":"Wildcard expressions or all indices are not allowed"}}

curl -X DELETE "http://localhost:9200/hospitals-2026.08.19-000001"      # works
```

The refusal returns HTTP 400 with a body, not a non-zero exit code, so `curl -s ... > /dev/null` swallows it and the index quietly survives. That used to combine badly with `{now/d}`: a same-day re-run wrote into the index that was supposed to be gone, and its old documents were still there. It happened here: a sweep emitting 3,627 pairs left a count of 7,347: its own pairs plus 3,720 that the previous run had written and this one did not overwrite. The previous run's documents had never been deleted. A same-day re-run now creates the next generation instead (`…-000002`, see [hazard 8](#8-index-names-and-same-day-re-runs)), so a surviving index no longer contaminates the next run, but it does still take up disk and keep its name.

To find what is actually there before deleting anything:

```bash
curl -s "http://localhost:9200/_cat/indices/hospitals*?h=index,docs.count&s=index"
```

## Setup

1. Start the local Elasticsearch (see above): `docker compose -f docker/compose.yml up -d --build`
1. Clone this repo
1. Requires Python 3.15 or higher (`.python-version`)
1. Create the virtualenv and install dependencies: `bash dependencies.sh`
   - Everything runs from `.venv`; never invoke the system Python.
1. Create an `es_config.json` from `es_config_template.json`
1. Download data using the project's own script (see that project's README)
1. Run a project: `.venv/bin/python execute_project.py --project=CMS-Providers`
1. Verify the indexes were created — Kibana is usually at <http://localhost:5601/>

### Development

```bash
.venv/bin/python -m pytest              # unit tests
.venv/bin/python -m ruff check .        # must report "All checks passed!"
```

Unit tests need no cluster — the matching and scoring logic is pure functions over token sets, deliberately so. Anything touching mappings, analyzers, pipelines, or enrichment needs the Docker cluster. Tests that need the cluster skip when it is not running. The `verify` GitHub Actions workflow runs ruff and pytest on every pull request, without a cluster, and prettier on the Markdown and JSON the pull request changes.

Conventions for working in this repo — comment style, linting, the `.venv` rule, Elasticsearch client usage — are in [CLAUDE.md](CLAUDE.md).

### Claude Code plugins

`.claude/settings.json` declares the `claude-plugins-official` marketplace and enables three plugins for this project: `superpowers` (planning, TDD and subagent-driven development workflows), `claude-md-management` (CLAUDE.md audits) and `skill-creator` (authoring and evaluating the skills under `.claude/skills/`). Trusting the folder adds the marketplace, but enabling a plugin in project settings does not download one hosted outside the marketplace repo — `superpowers` lives in its own repository, so it shows as "enabled in project settings but isn't installed here" until installed once per machine:

```bash
claude plugin install superpowers@claude-plugins-official --scope project
claude plugin install claude-md-management@claude-plugins-official --scope project
claude plugin install skill-creator@claude-plugins-official --scope project
```

The last two are usually no-ops, since plugins stored inside the marketplace repo are fetched automatically; they are listed because the documentation is inconsistent on that point. These installs used to run from a `SessionStart` hook on every session. That was removed: re-running an install never upgrades an existing plugin, so the hook bought nothing after the first run while executing plugin-manager commands unattended at every start. Upgrades come from Claude Code's background auto-update, which is on by default for this marketplace, or deliberately with `claude plugin update <plugin>@claude-plugins-official --scope project`.

`skill-creator` is enabled for the project so that every contributor who authors or tunes this repo's skills has it, including those on an API key, Bedrock, Vertex or a gateway. The copy synced from a claude.ai account (`anthropic-skills:skill-creator`) never reaches those sessions. The cost falls on contributors signed in with a claude.ai account: they load both copies, two near-identical skills competing for the same requests, and the account copy is usually the newer one. Such a contributor can turn the plugin copy off for themselves in the gitignored `.claude/settings.local.json`:

```json
{ "enabledPlugins": { "skill-creator@claude-plugins-official": false } }
```

Nobody needs either copy merely to use this repo's skills or to re-run their evals.

## Status

This is a work in progress.

### Open work items

Framework-level. Dataset-specific items live in each project's README; GLEIF-Entities' include more countries, one step each after Germany's and Italy's, and a join to FDIC-Banks ([its follow-ups](GLEIF-Entities/README.md#follow-ups)).

1. **The `dot_number` join now has an enforced contract, and the loaded indexes still predate it.** The item this replaces described the hazard as a mapping mismatch — `carriers` maps `dot_number` as `keyword` while five datasets mapped their own as `long` — and prescribed retyping the five. Checked against the live cluster 2026-08-15, that diagnosis was wrong in the way that matters: **the join never consults either mapping.** An enrich index maps every field `keyword` regardless of the source mapping and reindexes `_source` verbatim, so what decides a match is the string each side's `_source` value renders to. `carriers` holds the string `"23680"`, `crashes` holds the integer `23680`, and the join works because both render the same digits — not because any type agrees. Retyping the five mappings and stopping there would have changed nothing, reported success, and closed the item. The two failures in the closed list confirm it from the other side: both were `_source` shape changes (a float `3240797.0`, a zero-padded `00023680`) and both produced zero matches with no mapping touched.

   The six datasets were rendering **three different shapes** into their enrich indexes: a JSON integer (`crashes`, `auth-history`, `boc3-agents`, each with a pipeline converting to `long`) and an untouched CSV string (`inspections` and `out-of-service-orders`, which had no `dot_number` processor at all — `out-of-service-orders` had no pipeline whatsoever). Nothing enforced their agreement; they agreed by arithmetic coincidence.

   All six now normalize to one canonical unpadded **string** — the type the enrich index itself uses — and all six declare `dot_number` as `keyword`, so the mapping documents what the pipeline enforces. `out-of-service-orders` gained its first pipeline and an `-ingestion-setup` step. `tests/test_dot_number_join_contract.py` pins the contract by simulating each shipped pipeline against the shapes that have actually broken this join — padded, float-widened, and the `0` placeholder that 159,140 of 1,860,604 `boc3-agents` rows carry — rather than by asserting anything about mapping types, since believing the types were the contract is what produced the wrong diagnosis. One hole is left open deliberately: `ignore_failure` means a `dot_number` that will not parse is left untouched and unjoinable rather than failing the document, on the grounds that dropping a row is worse than losing its enrichment.

   **What remains is the reload.** The configuration is right and the loaded indexes are not — they were built under the old pipelines and still hold the three mixed shapes. Nothing is broken while that is true, because the shapes still coincide, so this is not urgent; but the guarantee is not real until the five datasets, the policies, and `carriers` are rebuilt in that order.

1. **A composite `_id` no longer renders a missing component as `"None"`, and the loaded indexes still carry the old keys.** `compute_id` joined `str(value)` per component, so a row with an absent keyed column keyed as `1498477|2007-09-10|...|INACTIVE|None`. Two consequences: a Python repr in the key space, and a row whose column genuinely holds the string `"None"` colliding with one where the column is missing. Fixed 2026-08-15: a blank component renders as empty, which is what an empty _string_ component already did — so the change makes the two agree rather than adding a third rule, and blankness is judged by the same `_is_blank` the all-blank fallback uses.

   The reach was larger than this item recorded. It named 221,812 of 395,269 `out-of-service-orders` documents (56.1%), and missed that `auth-history` is composite-keyed on nine columns: **4,664,103 of 4,931,415 (94.6%)**. About 4.89M documents re-key in total. CMS `doctors-clinicians` is composite-keyed too and is not loaded here.

   Measured against both source CSVs before changing anything, because the risk in a re-key is two rows collapsing onto one document: no keyed column in either file holds an empty string, a whitespace-only value, or the literal string `"None"`, and the distinct-id count is unchanged across the change on both — 395,269 → 395,269, and 4,931,415 → 4,931,415 (which includes 10,510 genuine duplicate keys that exist today and are unaffected). The re-keying is one-to-one on this extract; nothing collapses.

   **What remains is the reload.** A reload into an index that already exists writes the ~4.89M re-keyed documents a second time under their new ids. `index-create` stamps the index name `{now/d}` and takes the next generation when today's already exists, so every reload lands in a fresh index.

1. Cleaning up on exit
1. Enrichment policies bound to a live pipeline still cannot be **deleted**, so a policy whose _definition_ needs to change (different source index, different `enrich_fields`) still requires deleting the pipeline by hand, then rerunning the ingestion-setup step and reloading anything that was enriched from it. **Measured 2026-08-13**: a full reload left all six policies pointing at indexes twelve days superseded, and `carriers` was then built from them. The run now stops rather than finishing green — see the closed item below — but the manual, ordered recovery is unchanged. A real fix deletes and recreates the dependent pipelines around the policy rebuild.
1. **A `temporal` contribution emits `"fields": []`, so a pair cannot say which dates its gap spans.** Every other signal now carries the config paths it read onto each emitted contribution, which is what replaced the deleted `vin-overlap` type name as the thing telling a reader what evidence fired. `temporal` is the exception, and by construction: its two date paths moved into the `lifecycle` block, while `fields_read()` reads only signal-level config keys. The information is in `entity-match.json`, but the whole argument for per-contribution provenance is that a pair gets read on its own, without the config to hand — so this is the one signal where that argument fails. Fixing it means either teaching `fields_read()` about `lifecycle` or emitting those paths at document level; both change the emitted document, which is why neither landed inside the commit range the compatibility gate certified.

1. **An `all-entities` sweep emits every pair twice, once in each direction.** `seen_pairs` keys on `(left, right)`, which is order-sensitive. For a lifecycle sweep that is right — A followed B and B followed A are different claims. For duplicate detection they are one fact stated twice, so every count is inflated: the CMS hospitals sweep emits 3,627 pairs covering 1,966 distinct unordered pairs, 84% of them present both ways. De-duplicating is not simply keying on a frozenset, because `max_pairs_per_predecessor` is applied per record: if one side's slate is already full, dropping the other direction loses the pair entirely rather than storing it once. A fix has to reconcile the cap with the de-duplication, which is why this is written down rather than patched.

1. **`min_signals` counts evaluable evidence sources, not firing ones, and reads far stronger than it behaves.** A signal that was evaluated and scored 0.0 still contributes its evidence key, so a pair matching on **name alone** satisfies `min_signals: 2` as long as some second signal had data on both sides to compare. Measured on the CMS hospitals sweep: 2,581 of 3,627 pairs matched on nothing but the name, every one of them past a floor written to demand corroboration from a second source. The behaviour is documented on `ScoredPair.signals_present` and is defensible — "evaluated and disagreed" is real information — but no operator reading `min_signals: 2` in config would predict it. Either the guard should count firing sources, or the config key should be named for what it does.
1. **Seeding on an address signal's token subfield takes a second, zero-weight signal.** `address` seeds on its `exact_subfield` only, so GLEIF-Entities' reappearance sweep retrieves on shared street words through `hq-street-seed`, a second `address` signal at weight 0 whose `exact_subfield` is `tokens`. It works only because seeding selects signals by type, and it reads as an unused weight that a tidy-up would delete, undoing a tuned retrieval gain. `test_hq_street_seed_retrieves_on_street_tokens_by_signal_type` now fails if either happens (hazard 9), but the workaround remains. A per-signal option naming the subfield to seed on would say what it means and let the workaround go.
1. **The GLEIF bands below 0.95 are unread since legal forms stopped counting.** Names that differ only in their legal form (`GmbH` to `AG`, `S.r.l.` against `SRL`, a form one side omits) now score as a full name match, so the high bands filled up. In the 2026-12-13 full sweeps the 0.95 reading list went from 273 to 398 pairs on `lei-absorption`, 382 to 415 on `-de` and 140 to 143 on `-it`, and Italy's band at 0.70 and over from 8,566 to 13,508; nearly all of the additions are undeclared. The 0.95 reading lists were re-read the same day and the threshold holds: about half of each is still real (40% US, 45% DE, 53% IT, against 50%, 48% and 46% before; [`GLEIF-Entities/README.md`](GLEIF-Entities/README.md#re-read-after-legal-forms-stopped-counting)). What is unread is everything below it: the 0.90–0.95 interval, where a reviewer going past the threshold would read next, and the lower intervals where Italy grew most. Samples of both are drawn and kept with the re-read, unjudged.

1. `signals[].detail` is specified in the chameleon matching design but was never implemented — `SignalContribution` has no such field. It was to carry human-readable evidence per signal (e.g. `"shared tokens: SM0, TRKN"`). `matched_on` covers the main triage path in the meantime.
1. `parallel_bulk` still cannot retry a 429. Raising `enrich.coordinator_proxy.queue_capacity` removed the observed loss, but the client has no `max_retries` (only `streaming_bulk` does), so back-pressure remains permanent data loss rather than a delay. Any future dataset with more enrich processors, or a smaller VM, reopens this. A real fix is switching the populate phase to `streaming_bulk` with retry/backoff and accepting the lower throughput, or chunking the load so retries are cheap.
1. Support multiple steps for the `--step` command line argument
1. Support multiple phases for the `--phase` command line argument
1. Add support for multiple pipelines in the pipeline phase
1. Add support for target specific processors

### Closed work items

1. **A shared legal form no longer counts as name evidence.** `name-token` compared `name_clean` tokens, which keep legal forms, so two unrelated companies sharing only `GmbH`, `LLC` or `S.r.l.` got name credit for it; on the GLEIF absorption sweeps it lifted pairs matching on an address alone from 0.243 to 0.28–0.34. Each `name-token` signal now drops its `legal_forms` from both names first (see the knob above), and the phonetic stop filters gained the forms they lacked. The scoring half was measured 2026-11-29 by replaying each sweep's own retrieval and scorer with and without the lists, top 10 per predecessor, tune half where the sweep has declared links. The replay without the lists reproduced the GLEIF pair indexes exactly. "Truth" is `declared: truth`.

   | Sweep                                 | Pairs           | Added / dropped | Pairs ≥ 0.70  | Pairs ≥ 0.95 | Truth ≥ 0.35  | Truth ≥ 0.95 |
   | ------------------------------------- | --------------- | --------------- | ------------- | ------------ | ------------- | ------------ |
   | `lei-absorption`                      | 67,978 → 67,034 | 14,273 / 15,217 | 5,973 → 6,419 | 168 → 230    | 67 → 67       | 5 → 8        |
   | `lei-absorption-de`                   | 53,394 → 50,698 | 11,348 / 14,044 | 4,543 → 4,372 | 212 → 209    | 444 → 423     | 39 → 35      |
   | `lei-absorption-it`                   | 88,232 → 82,777 | 17,875 / 23,330 | 4,380 → 6,725 | 65 → 69      | 447 → 443     | 31 → 36      |
   | `bank-absorption`                     | 72,772 → 72,769 | 2,791 / 2,794   | 1,426 → 1,446 | 73 → 75      | 1,352 → 1,353 | 64 → 65      |
   | `bank-reappearance`                   | 5,280 → 5,296   | 50 / 34         | 424 → 428     | 155 → 158    | 493 → 493     | 152 → 155    |
   | `chameleon-detection`, 1 in 20 sample | 6,173 → 5,777   | 543 / 939       | 53 → 52       | 7 → 7        | n/a           | n/a          |
   | `hospital-duplicates`                 | 3,835 → 3,845   | 10 / 0          | 20 → 20       | 18 → 18      | n/a           | n/a          |

   Scores move both ways. Dropping a form both names share can only lower their overlap, so a pair matching on a distinctive word and a legal form falls. A score can rise only when the names carried different forms, or one carried none: a conversion (`GmbH` to `AG`), `S.r.l.` against `SRL`, a form one side omits. Those pairs now score as a full name match, or the name becomes unevaluable when it was nothing but a form. The replay did not count each cause. The rises are where the high bands grow: Italy's undeclared pairs at 0.70 and over go from 4,133 to 6,471 against registered successions from 182 to 189, and the US reading list at 0.95 gains 59 undeclared pairs and 3 registered ones. The German sweep loses 21 registered successions at 0.35 (27 dropped, 6 added), either because a shared legal form had carried them over the floor or because risers pushed them out of the 10-pair limit; the replay did not separate the two.

   **The stop filters took effect on 2026-12-13.** `carriers`, `entities`, `institutions` and `hospitals` were rebuilt by `_reindex` into new generations created from the current settings, with document counts and mappings unchanged and a new analysis fingerprint on each. All ten sweeps were then rerun. Tune-half figures against the replay above separate the two halves of the change. The replay's lists-only figure comes first, then the full rerun's:

   | Sweep               | Pairs           | Pairs ≥ 0.70  | Pairs ≥ 0.95 | Truth ≥ 0.35  | Truth ≥ 0.95 |
   | ------------------- | --------------- | ------------- | ------------ | ------------- | ------------ |
   | `lei-absorption`    | 67,034 → 67,106 | 6,419 → 6,469 | 230 → 230    | 67 → 66       | 8 → 8        |
   | `lei-absorption-de` | 50,698 → 50,673 | 4,372 → 4,454 | 209 → 220    | 423 → 422     | 35 → 39      |
   | `lei-absorption-it` | 82,777 → 82,845 | 6,725 → 6,897 | 69 → 70      | 443 → 436     | 36 → 36      |
   | `bank-absorption`   | 72,769 → 72,156 | 1,446 → 1,460 | 75 → 75      | 1,353 → 1,354 | 65 → 65      |
   | `bank-reappearance` | 5,296 → 5,217   | 428 → 433     | 158 → 168    | 493 → 493     | 155 → 165    |

   The stop filters add less than the scoring change did, and in the same direction. The largest phonetic gain is `bank-reappearance`'s reading list, with 10 more registered successions; which forms moved them was not counted. The GLEIF reappearance sweeps had no replay. Over the whole index their reading lists went from 21 to 38 pairs (US), 16 to 29 (DE) and 17 to 34 (IT), and registered successions in them from 0 / 6 / 0 to 1 / 8 / 1.

   `hospital-duplicates` went from 3,835 to 3,855 pairs, with 20 at 0.70 and 18 at 0.95 as before. On `chameleon-detection`, compared with `scripts/compare_sweeps.py` against the 2026-11-09 sweep, pairs went from 128,907 to 121,608, pairs at 0.70 from 819 to 808 and the canary held at 11. That sweep predates other matching commits, so these totals mix their effect in with this one; the triage pairs below do not. `triage_bounded`, guarded as must-not-fall, went from 200 to 195. Six pairs left it and one joined. Each of the six had crossed 0.70 only because both names carried `LLC` or `INC` beside one shared word. Every other signal scored the same, and without that credit each now totals 0.689 to 0.699. That is the rule working, not a lost match, so the guard's expectation was left as it is and this paragraph records why it fired.

   Figures elsewhere in this README and in the project READMEs predate this change. Each was measured on a sweep run before 2026-12-13.

1. **A name signal that tolerates a typo now exists, and both shipped projects leave it off.** A `name-token` signal with `fuzzy_edits` counts two words equal within an Elasticsearch-style edit budget, judged on the shorter word, with each word matched at most once (`fuzzy_blended_overlap` in `matching/tokens.py`). `"AUTO"` allows no edits below 3 letters, one below 6 and two from 6 on; `"AUTO:low,high"` moves those thresholds. The synthetic measurement that opened this item favoured it: at a cut-off admitting 1% of look-alikes, fuzzy word matching kept 52.4% of edited carrier names and both phonetic encoders kept none. Real sweeps, compared by pair id with `scripts/compare_pair_ids.py`, did not:

   | Sweep                                                     | Pairs             | Lost / gained | Scoring ≥ 0.70 | Existing pairs rising past 0.70 |
   | --------------------------------------------------------- | ----------------- | ------------- | -------------- | ------------------------------- |
   | `hospital-duplicates`, before the state-field fix, `AUTO` | 3,698 → 4,168     | 71 / 541      | 20 → 20        | not measured                    |
   | `chameleon-detection`, `AUTO`                             | 128,904 → 134,715 | 1,366 / 7,177 | 819 → 872      | 53                              |
   | `chameleon-detection`, `AUTO:4,6`                         | 128,907 → 132,033 | 596 / 3,722   | 819 → 858      | 39                              |

   Measured 2026-11-08 and 2026-11-09. The `AUTO` carrier run compares with `chameleon-candidates-2026.11.06-000001`, and the `AUTO:4,6` run with `chameleon-candidates-2026.11.09-000001`, a rerun after the state-field fix that differs from it by 3 added pairs and no changed scores. On both projects every lost pair came from a predecessor whose 10-pair slate filled with higher scorers, and no kept carrier pair's score fell, as expected: fuzzy matching can only raise a name-token score.

   - **Hospitals:** 393 of the 541 gains matched on name alone, mostly hospitals in different states sharing a saint's name.
   - **Carriers, `AUTO`:** the gains almost all scored 0.35 to 0.40, just over the floor. In 3,447 of them the only fuzzy credit came from three-letter words one letter apart, usually initials.
   - **Carriers, `AUTO:4,6`:** no edits up to three letters removed those and halved the gains. What remained draws its credit from common words rather than distinctive ones: plurals, variants of `TRUCKING`, a word missing its last letter, and surnames spelled alike. The name analyzer does no stemming, so fuzzy matching was standing in for it on words that identify no one. In 37 of the 39 kept pairs that rose past 0.70, the successor has no state or street on file, so name and timing were the only evidence. A read of a sample found mostly unrelated businesses.

   The synthetic test asked whether a matcher survives an edit. It never asked how many unrelated names sit one edit apart, and in two million carrier names many do. It also set each name against about five look-alikes, while the full carrier sweep scores each shut-down carrier against about 377 candidates: the 2026-11-09 baseline run (`chameleon-candidates-2026.11.09-000001`) logged 18,287,197 candidates examined across 48,540 predecessors. Typos are also rare in a validated government registry, or deliberate. The knob stays for data whose typos are honest, such as user-entered records, and [`docs/adding-a-dataset.md`](docs/adding-a-dataset.md) gives the measurement to run before turning it on. For carriers, stopping or stemming common name words is the step to measure before trying it again.

1. **The address signal read a hard-coded `phy_state`, so every fuzzy hospital address match was halved.** `AddressSignal.score` compared `pred.value("phy_state")` with the candidate's and halved a fuzzy match (`CROSS_STATE_FUZZY_PENALTY = 0.5`) when they differed. CMS-Providers' hospitals carry `State` and no `phy_state`, so the state read as missing on both sides, every pair counted as cross-state, and every fuzzy hospital address match scored half what it should, with nothing logged. The address signal now reads a required `state_field` (`phy_state` for carriers, `State` for hospitals, or `null` for a dataset with no state), and applies the penalty only when both states are known and differ, so a missing state no longer counts against a pair. The validate phase's live-index check now covers `state_field`, so a config naming a field the index lacks fails before the sweep; pointing the hospital config back at `phy_state` is reported. Measured 2026-11-08 by re-sweeping `hospital-duplicates` and comparing by pair id: 3,698 → 3,835 pairs, 143 gained and 6 lost, every one below 0.60. All 143 gained pairs sit in one state and match on address. Of the 3,692 pairs in both runs, 185 scored higher and none lower. Pairs ≥ 0.70 held at 20 and ≥ 0.90 at 18. It is the fourth carrier-only assumption the second dataset exposed, and it outlasted the first three because the signal still returned a plausible score. Guarded by `tests/test_signals.py` (the configured field, the missing-state rule, `null`), `tests/test_entity_match_schema.py` (`state_field` required) and `tests/test_config_liveness.py` (an undeclared `state_field` reported).
1. **A second project produced scored pairs — and configuration alone was not enough.** CMS-Providers now runs a `hospital-duplicates` sweep in `all-entities` mode: 5,419 facilities, 3,627 pairs, 22 scoring ≥ 0.70 and 18 ≥ 0.90, from four config files and no lifecycle block. So the path a new dataset takes has been exercised, and the answer to "is this onboarded by writing configuration" is **no, not quite** — it took three framework fixes, none of which DOT-Commercial could have surfaced.

   **`_mtermvectors` silently dropped every field whose name contains a space.** The field list was sent as a top-level `fields` parameter, which is comma-joined, so `Facility Name.phonetic` resolved to nothing while `Address.tokens` worked. The field, its mapping and its analyzer were all correct — verified three ways: the explicit request returned nothing, a `Facility*` wildcard returned the very field it could not, and the single-document `termvectors` API returned it too. The consequence was invisible: every name signal returned an empty token set, read it as "not evaluable", and dropped out. The sweep emitted 116 plausible pairs, reported **0 errors**, and had matched on address alone. Fixed by sending the field list per document in the JSON body; the same config then emitted 4,751. Every column in DOT-Commercial is snake_case, which is the only reason this survived a certified sweep of 22 million comparisons.

   **The schema and the signal disagreed about `fuzzy_scale`.** `AddressSignal` reads it with no default while the schema called it optional, so a config passed all three validation tiers and then raised on every scored pair — 532,529 errors, 0 pairs. Made required in the schema rather than defaulted in code, because it sets what a fuzzy address match is worth against an exact one, and a silent default would change what every address score means without anyone choosing it.

   **A sweep in which every comparison failed reported success.** Per-pair errors were counted and logged and nothing more, so that 532,529-error run still logged `entity-match complete` and exited cleanly. Only a separate zero-pairs warning drew attention; had one pair scored, it would have read as a small success. Now raises above a 10% error share — a threshold rather than any-error-at-all, because one malformed record must not discard the work done on every other.

   The pattern is worth more than the three fixes. Each defect was invisible to the project that wrote the code, needed no unusual data to trigger, and produced plausible output rather than an error. **A second dataset was the cheapest possible test and it found all three on first contact.**

1. **`matching/` is dataset-agnostic, and DOT-Commercial's sweep is unchanged by the change.** `CarrierDoc.dot_number` became `EntityDoc.entity_key` read from `entity.key`; `matching/predecessors.py` became `matching/population.py`, with the four FMCSA selectors moved into project configuration and assembled from a closed four-clause menu — `nested-exists`, `term`, `all`, `any` — that stays in code. `agent` rarity generalized to a per-field rarity table, and the `vin-overlap` signal type was deleted in favour of `shared-token`, which the class was already registered under.

   **`nested-exists` is one clause kind rather than three composable ones on purpose.** Flattening is a known defect here, not a style preference: under an object mapping an ACTIVE 2015 order and an INACTIVE 2022 order jointly satisfied filters no single order met, and the temporal signal then reported a date from an element the selector never intended to match. If `exists`, `terms` and `range` could be combined freely, a project could rebuild that shape out of config that looks entirely reasonable.

   Two changes were made for correctness rather than portability and are worth knowing about independently. The dates a pair's gap spans lived in **two** places — on the `temporal` signal and again as literals where the phase computed the emitted `gap_days` — with nothing checking they agreed, so a pair could be scored on one pair of dates and reported with a gap measured between another; both now read one `lifecycle` block. And the emitted pair summary was a fixed five-field FMCSA list, so any other project's pairs would have carried five keys holding nulls.

   **One deliberate behavior change:** the gap window used to switch off when no `temporal` signal was configured, because the gate borrowed that signal's field paths; it now switches off when no `lifecycle` block is present. A config with the window set, a lifecycle block and no temporal signal therefore gates where it previously did not. That is the better reading — the window says which pairs are coherent enough to emit, not which signals happen to be configured — and it cannot affect DOT-Commercial, which configures both.

   **Verified 2026-08-17 against the live cluster**, sweeping `carriers-2026.08.13-000001` (stamped `0595ca890d9ec6fb`) with no reload in between, since reloading first would have conflated this work with the `dot_number` and composite-`_id` re-keying still queued above. All eleven metrics in `baseline-post-reload.json` were **exactly equal**, and the pair `_id` sets **identical at 75,537 each** — a separate check, because eleven aggregate counts agree just as readily when a pair is lost and another gained inside the same score band. The sweep's own figures corroborate from a third direction: 48,540 predecessors and 43,111 truncated candidate sets, both matching what `DOT-Commercial/README.md` records for the baseline run, so the config-defined `out-of-service` selector picks the same population the hardcoded one did. Full record in [the runbook](docs/superpowers/plans/2026-08-16-compatibility-gate-runbook.md).

   Metric equality was checked by direct comparison, **not** through `utils.sweep_compare.compare()`: that engine judges whether an intentional change moved the right metrics in the right direction, and its vocabulary has no way to say "must not change at all", so a real regression could have cleared it wearing `informational`.

1. **A scored pair now records which index, analyzed which way, produced it.** The check was already there and was only a log line; the pairs are what survives the run. `phase_entity_match` reads the source index's stamp once in `_preflight` — the same read the staleness check uses, so the value reported and the value stored cannot drift — and carries it two ways: `_meta.source_index` / `_meta.source_alias` / `_meta.source_analysis_fingerprint` on the candidates index, and the same three on every pair document. Both, not either: a pair is routinely read on its own — pulled by `_id`, exported into a review sample, quoted in a README — and at that point the index's `_meta` is not in the reader's hands.

   Three shapes worth keeping. **`source_index` is resolved to the concrete index, not the configured name**: `entity-match.json` says `carriers-000001`, which is an _alias_, and every rebuild repoints it — so stamping what config says would answer "which index produced this pair?" with a name meaning a different index next month, which is the ambiguity the stamp exists to remove. `get_mapping` is keyed by concrete name even when queried through an alias, so the real name costs no extra round trip; the configured name is kept as `source_alias`, and omitted when the two agree rather than duplicated. Second, the index-level keys are `source_*` because **the candidates index has no analyzers of its own**; a bare `analysis_fingerprint` there would be read as this index's own stamp, compared against the wrong config, and report a mismatch on every run. Third, a source index that predates the stamp leaves the field **absent rather than null**, so nobody can later quote a fingerprint the pair never had — the same distinction `_check_analysis_fingerprint` already draws between "unknown" and "wrong".

   Verified 2026-08-15 against the live cluster: `put_mapping(index=..., meta=...)` round-trips on the pinned 9.4.1 server, and sweeping the configured `carriers-000001` resolves to `carriers-2026.08.13-000001` carrying `0595ca890d9ec6fb` — the value every figure in `DOT-Commercial/README.md` cites — so pairs from the next sweep defend themselves whether or not that alias still points there. A source alias resolving to **more than one** index now warns, since the sweep reads all of them but can attribute its pairs to only one; that shape is the accumulated-alias bug `retain_aliases` exists to avoid, not a supported configuration. Existing candidates indexes are **not** retro-stamped; they predate this and stay dependent on their source index.

1. **A row whose `id_field` value is blank now keys by a hash of the whole row.** `id_utils.compute_id` returned the field's _value_, and `phase_index_populate` has already replaced `NaN` with `None` by then, so `_id` was `None` and Elasticsearch generated a fresh random one each run; the `KeyError` fallback beside it covers an _absent column_, not a present-but-blank value, which is why nothing reported it. **Measured 2026-08-13**: `boc3_agents.csv` carries exactly one blank `docket_number` among 1,860,604 rows, and re-populating the existing index left it holding 1,860,605 documents.

   Resolved by falling back rather than failing the load, because the phase can fix this one: a `blank-key:<sha256 of the canonical row>` id is a property of the data, so a reload overwrites instead of appending. Failing was the alternative considered and rejected — one keyless row out of 1.86M would abort a multi-hour load, and the repo's rule is that a phase raises when it _cannot_ fix a problem. Two consequences stated rather than discovered later: byte-identical keyless rows collapse onto one document (correct — nothing in the row distinguishes them, and the alternative is unbounded growth), and the `blank-key:` prefix is in the data on purpose so an operator can find those rows with a `prefix` query. The phase reports the count and the field name once at the end of the load, not per row.

   The same fallback catches the composite case, which fails the other way: an all-empty composite key joins to one constant string, so every such row would collapse onto a single document. Blankness is judged on the component values **before** the join. That was originally what kept every existing `_id` byte-identical; the `"None"` item above has since made the partial case use the same judgment, so the rule now serves consistency rather than preservation.

1. **Four phases in a row detected a real problem, logged below the level anyone reads, and returned success.** They are recorded together because the pattern matters more than any one of them: a phase that _knows_ something is wrong and still exits 0 turns a broken run into a clean-looking one, and the exit code is the only part of a long unattended run anybody checks. All four are now raises.

   - `phase_enrichment_policies` logged `ERROR` for a drifted or unexecutable policy and continued — measured as six policies pointing at indexes twelve days superseded, six `ERROR` lines, exit 0, and a `carriers` index built from them.
   - `phase_index_mappings` caught a refused `put_mapping` and logged it at **INFO**, then populated the index anyway. Elasticsearch cannot convert an existing object field to `nested`, so rerunning `carriers` after that change would have refused the mapping, indexed 2,085,534 documents under the old one, and reported success while the sweep's nested selector kept failing.
   - `phase_pipelines` caught a refused `put_pipeline` and logged it at **INFO** too. Found 2026-08-15 while adding the `out-of-service-orders` pipeline, and the worst of the three to lose, because the load that follows still succeeds and still looks right: a `dot_number` pipeline only normalizes a join key, so a rejected one costs no documents and raises no error — it just leaves an enrichment silently matching nothing, which is the failure that has already cost this project 546,042 and 565,299 enriched documents on two separate occasions. It is also the one way the join contract above can be reverted at runtime without anyone editing it.
   - The same enrichment fix then exposed a client-side timeout that had been swallowed underneath it (below).

   **When a phase detects a problem it cannot fix, raise.** Logging is for things the operator may want to know; a wrong index is not one of them.

1. **A policy rebuild that could not succeed logged `ERROR` and let the run exit 0.** Both ways enrichment goes quietly wrong were already _detected_ — a bound policy whose definition has drifted to an earlier day's index, and a policy executed against unrefreshed data that produces an empty enrich index — and both merely logged. Measured on a real reload: six drifted policies, six `ERROR` lines, exit code 0, and a `carriers` index built from them. The phase now collects failures and raises, so the step fails; collected rather than raised at the first, because reporting one of six would have left the operator to rediscover the rest a rerun at a time. A separate item claiming `NotFoundError` aborts the rebuild loop was **stale** — `_execute_policy` catches `Exception` broadly, so every policy is still attempted — and is dropped rather than carried forward.

   Making that raise immediately exposed a second defect it had been hiding: `execute_policy` reindexes the whole source, so it scales with the source rather than the request, and elasticsearch-py's default request timeout expired on the 9.6M-document policy while Elasticsearch went on to build all 9,632,353 documents successfully. The client gave up, not the server, and the run reported a failure that had not happened. Now given an hour, set on the `Elasticsearch` object — `EnrichClient` has no `options` of its own, and calling one on it fails only at runtime, on the long policy the timeout exists to protect.

1. **Preserving a source value exactly and making it joinable are different requirements.** FMCSA zero-pads `dot_number` to eight characters in `auth_history.csv` and `boc3_agents.csv` and does not pad it in `carriers.csv`. An enrich index coerces every field to `keyword` regardless of the source mapping, so the padded string is what the join compares and `'00023680'` never matches `'23680'`. That join had only ever worked because the loader was discarding the padding; fixing the loader took `carriers` enrichment from 546,042 `auth_history` and 565,299 `boc3_agents` documents to **zero**, with no error anywhere — caught only by comparing coverage against the pre-reload index. Fixed with an ingest pipeline per dataset converting `dot_number` to a `long`, mirroring what `crashes` already did. (Superseded: the pipelines now normalize to the canonical unpadded _string_ the enrich index compares — see "The `dot_number` join now has an enforced contract" above.) **When a key is padded on one side of a join and not the other, normalize it in a pipeline; do not rely on a numeric mapping, because the enrich index will not honour it.**

1. **The loader stripped leading zeros before Elasticsearch ever saw them, and a `keyword` mapping could not prevent it.** `pd.read_csv` was called without `dtype`, so pandas typed each column by inspecting it and an all-numeric column became `int64`. Confirmed live at the time: CMS `Facility ID` is pinned `keyword` and CMS facility IDs are zero-padded six digits, yet `010001` indexed as `10001` — in `_source` and, because that column is the `id_field`, in the document `_id` too. Fixed by reading with `dtype=str` so the mappings do the typing; Elasticsearch coerces strings into numeric fields, so nothing is lost by deferring the decision. Rebuilding hospitals afterwards gives `_id` `'010001'`.

   **It reached DOT-Commercial as well, which the item never recorded**: `crashes.report_time` (`0046` → `46`, 124,272 of 333,120 rows), `inspections.insp_start_time` and `insp_end_time`, `county_code` in both (`013` → the float `13.0`, since a NaN in the column also widened it to float64), `upload_dot_number`, and `auth_history.dot_number`, zero-padded eight wide on every row. None is read by a matching signal, so no score ever depended on them, but the data was wrong on disk.

   Two consequences worth keeping, because neither was obvious before the fix was made:

   **Every unpinned field becomes `text`.** Inference used to hide the gap — an unpinned numeric column still arrived numeric, so nobody had to notice it was unpinned. Measured across a capped end-to-end run, 66 fields moved: 21 in carriers, 23 in crashes, 22 in inspections, and **zero** in the four datasets that were already fully pinned. One of the 66 was `report_date`, which `DOT-Commercial/crash_lift.py` documents as depending on a `long` mapping. That is what `scripts/check_mapping_coverage.py` now exists to catch, before a reload rather than after.

   **`float` is 32-bit, and this data exceeds it.** Restoring the old types blindly would have been wrong twice over: `county_code` was `float` _because_ `013` had already become `13.0`, and pinning it back numeric would re-destroy the padding. Worse, integers above 2^24 round to even, so on the pre-fix cluster `term final_status_date=20250919` and `=20250920` returned **the same 39,400 documents**, and querying the 17th returned the 16th's records. The same exposure applied to `mcs150_mileage` (max 6,854,256,455), `crashes.docket_number` and `registration_date`. Not one of the 66 columns contains a decimal point, so all 44 non-padded ones are pinned `long`, 8 zero-padded ones `keyword`, and 14 flags `boolean`. **Prefer `long`/`double` over `float` for anything that might exceed seven significant digits.**

1. Add support for multiple policies in a policy phase.
1. Add support for --step command line argument to run a single step.
1. Add support for --phase command line argument to run a single phase.
1. Bind all phases to only one controller
1. Supports daily indexes and alias so you can do zero downtime index creation/reload
1. `_id` is autogenerated if `id_field` is not specified in configuration
1. Add example fingerprint `_id` field hashed from multiple fields - deterministic `_id`
1. Warn if no step executed
1. Implemented compound/composite `id_field` support: `phase_index_populate.py`'s `id_field` config value can now be a JSON list, not just a single column name — `compute_id()` joins the listed fields' values with `|` to build a deterministic `_id`, falling back to the existing single-column behavior when `id_field` is a string, and to ES auto-generated IDs when unset. Both reference projects now use it; see their READMEs for the per-dataset uniqueness analysis.
1. Added the `entity-match` phase — configuration-driven pair scoring over a fixed menu of signal types, with weight renormalization over evaluable signals and guards against thin evidence. Proven out in DOT-Commercial's `chameleon-detection` step.
1. Enrichment policies are now always executed, and verified. `delete_policy`/`put_policy`/`execute_policy` shared a `try`, so on a reused cluster the execute was skipped entirely and the previous — often empty — enrich index stayed live, producing carriers with no enrichment and a chameleon sweep that reported zero pairs without erroring. Execution is unconditional, the resulting enrich index is compared against its source, and a bound policy whose definition has drifted from config is refused rather than executed.
1. Sized the enrich coordinator queue. A full load silently dropped 91,439 of 2,085,534 carriers (4.4%) to `enrich coordination queue at capacity [1024/1024]`; the pre-existing `thread_pool.write.queue_size` setting addressed a different queue and never affected it. See the Docker section for the sizing arithmetic.
1. Candidate retrieval is no longer domain-aware. `candidates.py` held a hard-coded whitelist of seedable signal types plus a clause-builder per type, so teaching the sweep a new kind of evidence meant editing retrieval code that had no business knowing about phone numbers or vehicle identifiers. Signals now answer `seed_clauses()` and `token_subfields()` about themselves and `CandidateFinder` just asks; the dataset-specific part is confined to configuration.
1. Shared unique identifiers can seed retrieval, closing a real blind spot: a carrier that re-registers under a new name, address and phone but keeps its vehicles was unreachable at **any** `max_candidates` value, because the seed query never returned it. `vin-overlap` is generalized to `SharedTokenSignal` (alias `shared-token`) since nothing about the logic is vehicular. Placeholder values are suppressed from the corpus and from operator-declared `ignore_values` — without that, 94% of the apparent recall gain was junk like the literal VIN `GGGG` on 158 carriers.
1. A signal can declare itself `conclusive`, reporting a pair even when the blended total falls under `min_total_score`. Averaging cannot express "this one fact settles it".

## Government Datasets

- DOT Commercial <https://ai.fmcsa.dot.gov/SMS/Tools/Downloads.aspx>
- Medicare Providers <https://data.cms.gov/provider-data/>

## References

### Elasticsearch indexing

- <https://dev.to/makalaaneesh/updating-the-mapping-of-an-elasticsearch-index-3h9n>

### Analyzers

- <https://www.informit.com/articles/article.aspx?p=1848528>
