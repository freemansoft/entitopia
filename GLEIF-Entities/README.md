# GLEIF-Entities

The GLEIF golden copy: every Legal Entity Identifier (Level 1) and the
parent and fund relationships between them (Level 2). The sweeps look for
undeclared successions. The successions GLEIF itself records (an inactive
entity's `SuccessorEntity` names the LEI that took over its business) tag
known ones out of the review list and act as a regression tripwire; tuning is
by precision from hand review of undeclared pairs ("Measured against GLEIF's
registered successors").

Everything below is an aggregate. No entity, LEI or address is named, except
the registered-agent addresses in "Shared legal addresses" and the words of
the name stop list, one of them a sponsor's series word, which are named
because they are shared values to be filtered out, not matches.

## Fetching

```bash
.venv/bin/python GLEIF-Entities/fetch_gleif.py        # about 2 minutes
.venv/bin/python GLEIF-Entities/prepare_gleif.py      # about 4 minutes
.venv/bin/python GLEIF-Entities/prepare_gleif.py --print-header
```

`fetch_gleif.py` asks
`https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest` for the
latest publish, which returns `data.lei2`, `data.rr` and `data.repex`, each with
`full_file.{csv,json,xml}.url` and a `delta_files` block. It downloads the two
`full_file.csv` zips. The file names carry the publish timestamp
(`<yyyymmdd>-<hhmm>-gleif-goldencopy-lei2-golden-copy.csv.zip`), so they are
resolved on every run, never hard-coded. No key; GLEIF publishes the golden
copy under CC0, three times a day.

| File                | Zip on 2026-11-26 | Inside         | Records   | Floor |
| ------------------- | ----------------- | -------------- | --------- | ----- |
| `data/raw/lei2.zip` | 488 MB            | one 5.1 GB CSV | 3,508,047 | 10 MB |
| `data/raw/rr.zip`   | 23 MB             | one 246 MB CSV | 494,092   | 1 MB  |

`prepare_gleif.py` streams both zips (never extracting them) into
`data/entities/entities.csv` (734 MB) and writes its counters to
`data/entities/prepare-stats.json`. It reads the Level 1 file twice: once to
collect the successor map that `SUCCESSOR_CHAIN_END` needs, once to write rows.

Disk, checked 2026-11-26 before the download: about 1 TB free on the host and
75.5 GB available on the Colima VM's Elasticsearch data disk, against about
20 GB needed for the raw zips, the CSV and the index.

## Columns

Source names were read from the 2026-11-26 headers (LEI-CDF 3.1, RR-CDF 2.1)
and are pinned in `EntityColumns` and `RelationshipColumns`. The prepare step
refuses a header missing any of them.

| Column                       | Source                                                                                                                                                                                   |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `LEI`                        | `LEI`                                                                                                                                                                                    |
| `LEGAL_NAME`                 | `Entity.LegalName`                                                                                                                                                                       |
| `OTHER_NAMES` (list)         | `Entity.OtherEntityNames.OtherEntityName.1-5` and the five transliterated names                                                                                                          |
| `LEGAL_*`, `HQ_*`            | `Entity.LegalAddress.*` and `Entity.HeadquartersAddress.*`: `FirstAddressLine` as the street (`AdditionalAddressLine.1` after a care-of line), `City`, `Region`, `Country`, `PostalCode` |
| `CATEGORY`                   | `Entity.EntityCategory`                                                                                                                                                                  |
| `LEGAL_FORM`                 | `Entity.LegalForm.EntityLegalFormCode` (an entity legal form, or ELF, code)                                                                                                              |
| `ENTITY_STATUS`              | `Entity.EntityStatus`                                                                                                                                                                    |
| `REGISTRATION_STATUS`        | `Registration.RegistrationStatus`                                                                                                                                                        |
| `CREATION_DATE`              | `Entity.EntityCreationDate`, truncated to the calendar day                                                                                                                               |
| `SHUTDOWN_DATE`              | `Entity.EntityExpirationDate`, else the latest completed terminal event (see "Shutdown date")                                                                                            |
| `SUCCESSOR_LEI` (list)       | `Entity.SuccessorEntity.1-5.SuccessorLEI`, cleaned                                                                                                                                       |
| `SUCCESSOR_CHAIN_END` (list) | computed: the LEIs reached by following `SUCCESSOR_LEI` to its end                                                                                                                       |
| `DIRECT_PARENT_LEI` (list)   | Level 2 `IS_DIRECTLY_CONSOLIDATED_BY`                                                                                                                                                    |
| `ULTIMATE_PARENT_LEI` (list) | Level 2 `IS_ULTIMATELY_CONSOLIDATED_BY`                                                                                                                                                  |
| `BRANCH_OF_LEI` (list)       | Level 2 `IS_INTERNATIONAL_BRANCH_OF`                                                                                                                                                     |
| `FUND_MANAGER_LEI` (list)    | Level 2 `IS_FUND-MANAGED_BY`                                                                                                                                                             |
| `UMBRELLA_FUND_LEI` (list)   | Level 2 `IS_SUBFUND_OF`                                                                                                                                                                  |
| `MASTER_FUND_LEI` (list)     | Level 2 `IS_FEEDER_TO`                                                                                                                                                                   |

List columns are joined with `|`; `EntityColumns.list_valued()` names them for
the ingest pipeline. In Level 2 the start node is the child and the end node
the parent. Every row's node type is `LEI` (494,092 of 494,092).

## Profile (publish of 2026-11-26 16:00)

`scripts/profile_dataset.py --key LEI` over `entities.csv`: 3,508,047 rows,
`LEI` unique. Blank shares: `OTHER_NAMES` 83.8%, `LEGAL_REGION` 26.0%,
`CREATION_DATE` 17.1%, `SHUTDOWN_DATE` 92.6%, `SUCCESSOR_LEI` 99.0%,
`SUCCESSOR_CHAIN_END` 98.2%, `DIRECT_PARENT_LEI` 96.4%, `ULTIMATE_PARENT_LEI`
96.2%. Postal codes carry leading zeros (179,737 legal, 195,415 headquarters)
and `LEGAL_FORM` mixes numeric-looking codes with letters, so all of them must
be mapped as `keyword`.

| Value                                  | All records | US inactive |
| -------------------------------------- | ----------- | ----------- |
| Records                                | 3,508,047   | 19,413      |
| `CATEGORY` GENERAL                     | 3,107,633   | 14,454      |
| `CATEGORY` FUND                        | 256,699     | 4,944       |
| `CATEGORY` SOLE_PROPRIETOR             | 134,626     | 12          |
| `CATEGORY` RESIDENT_GOVERNMENT_ENTITY  | 7,034       | 2           |
| `CATEGORY` BRANCH                      | 1,966       | 1           |
| `CATEGORY` INTERNATIONAL_ORGANIZATION  | 89          | 0           |
| `ENTITY_STATUS` ACTIVE                 | 3,238,245   | –           |
| `ENTITY_STATUS` INACTIVE               | 260,669     | 19,413      |
| `ENTITY_STATUS` NULL                   | 9,133       | –           |
| `REGISTRATION_STATUS` ISSUED           | 2,011,759   | 0           |
| `REGISTRATION_STATUS` LAPSED           | 1,225,741   | 0           |
| `REGISTRATION_STATUS` RETIRED          | 261,036     | 19,413      |
| `REGISTRATION_STATUS` DUPLICATE        | 6,527       | 0           |
| `REGISTRATION_STATUS` ANNULLED         | 1,804       | 0           |
| `REGISTRATION_STATUS` PENDING_TRANSFER | 797         | 0           |
| `REGISTRATION_STATUS` PENDING_ARCHIVAL | 383         | 0           |

US means `LEGAL_COUNTRY` `US` (366,339 records). The 19,413 US inactive records
match the count the GLEIF API reported the same day.

**US inactive records:**

| Fact                                                  | Value                                                            |
| ----------------------------------------------------- | ---------------------------------------------------------------- |
| Blank `CREATION_DATE`                                 | 6,320 (32.6%)                                                    |
| Blank `SHUTDOWN_DATE`                                 | 21 (0.1%)                                                        |
| Naming a `SUCCESSOR_LEI`                              | 1,840 (9.5%), one successor each                                 |
| Successor present in the file                         | 1,840 of 1,840 links                                             |
| Successor with a `CREATION_DATE`                      | 1,670 of 1,840 links (90.8%); 1,282 of 1,401 distinct successors |
| `REGISTRATION_STATUS` of the successor-naming records | RETIRED, all 1,840                                               |
| Successor's `ENTITY_STATUS`                           | ACTIVE 1,206, INACTIVE 193, NULL 2 (distinct successors)         |
| Successor's `LEGAL_COUNTRY`                           | US 1,395 of 1,401 distinct successors                            |
| Identical `LEGAL_NAME` on both sides                  | 43 links                                                         |
| Excluding `FUND` and `BRANCH`                         | 14,468 records, 1,120 naming a successor                         |

**Stop gates: all pass.**

| Gate                                               | Measured                                     | Limit        |
| -------------------------------------------------- | -------------------------------------------- | ------------ |
| Successor targets lacking `CREATION_DATE`          | 9.2% of links, 8.5% distinct                 | at most half |
| US inactive records lacking `SHUTDOWN_DATE`        | 0.1%                                         | at most half |
| US inactive records naming a successor in the file | 1,840 (1,120 after the population exclusion) | at least 200 |

### Prepare counters

| Counter                   | Count   | Meaning                                                               |
| ------------------------- | ------- | --------------------------------------------------------------------- |
| `self_successor`          | 0       | successor equal to the record's own LEI, dropped                      |
| `successor_without_lei`   | 18,373  | successor named with no LEI, not written; no truth link can hold it   |
| `successor_bad_format`    | 0       | successor LEI of the wrong shape, dropped                             |
| `separator_replaced`      | 418     | a `\|` inside a value, replaced by a space                            |
| `undated_creation`        | 599,199 | no parseable `Entity.EntityCreationDate` (all records)                |
| `no_shutdown_date`        | 2,107   | inactive records with no end date and no completed terminal event     |
| `care_of_street_replaced` | 695,803 | a care-of first line replaced by the next address line (legal and HQ) |
| `care_of_no_street`       | 100,730 | a care-of first line with no next line; street left blank             |

### Successor chains

`successor_chain_ends` over the cleaned successor map (every record, not only
US inactive ones): 62,911 chain members, 130 records naming more than one
successor, and **0 cycles**. Steps from a member to its farthest end:

| Steps | Members |
| ----- | ------- |
| 0     | 27,349  |
| 1     | 34,070  |
| 2     | 1,412   |
| 3     | 72      |
| 4     | 6       |
| 5     | 2       |

The 1,492 members two or more steps from their end are the pairs the
`gleif-successor-tree` explains rule exists for: without a shared chain end,
a matched pair two steps apart would be reported as an undeclared succession.

### Relationships

Level 2 rows by type and relationship status. Every type and status is kept;
306,855 children carry at least one parent column.

| Type                            | ACTIVE  | INACTIVE | NULL |
| ------------------------------- | ------- | -------- | ---- |
| `IS_DIRECTLY_CONSOLIDATED_BY`   | 127,735 | 21       | 2    |
| `IS_ULTIMATELY_CONSOLIDATED_BY` | 133,927 | 36       | 4    |
| `IS_FUND-MANAGED_BY`            | 153,459 | 1        | 195  |
| `IS_SUBFUND_OF`                 | 75,124  | 0        | 171  |
| `IS_INTERNATIONAL_BRANCH_OF`    | 2,007   | 1        | 0    |
| `IS_FEEDER_TO`                  | 1,409   | 0        | 0    |

## Decisions from the profile

- **Duplicate registrations exist, and the population excludes them.** 6,527
  records carry `REGISTRATION_STATUS` `DUPLICATE` (1,441 of them US), and every
  one names another LEI as its successor, the registration it duplicates: one
  legal entity registered twice, not a succession, whose identical name would read as easy recall. All
  6,527 have `ENTITY_STATUS` `NULL`, so a population of `INACTIVE` entities
  already leaves them out. The sweep population still excludes them explicitly
  with a `not` clause on `REGISTRATION_STATUS` `DUPLICATE`, so a later publish that
  marks a duplicate inactive cannot bring one in silently. The 43 identical-name
  links among the 1,840 are not duplicates by GLEIF's own status (all
  `RETIRED`), and only 1 of the 30 with both creation dates shares the date, so
  they read as re-registrations after a conversion or move. They stay truth
  links.
- **The `FUND` and `BRANCH` exclusion stays.** Together they are 4,945 of the
  19,413 US inactive records (25.5%, almost all `FUND`), far above the 5% below
  which the spec says to drop it.
- **Every further relationship type is kept as a parent column**:
  `BRANCH_OF_LEI`, `FUND_MANAGER_LEI`, `UMBRELLA_FUND_LEI` and
  `MASTER_FUND_LEI`, beside `DIRECT_PARENT_LEI` and `ULTIMATE_PARENT_LEI`. Each
  lets an explains rule recognize a fund and its manager, a sub-fund and its
  umbrella, a feeder and its master, or a branch and its head office as
  related rather than as a finding. The rules are forward and reverse key
  rules only, so two funds of one manager are not recognized through the
  manager (that would need a `shared` rule on `FUND_MANAGER_LEI`). The excluded categories still appear as
  candidates, so their links matter there.

## Shutdown date

`Entity.EntityExpirationDate` is blank on all 3,508,047 records, so in practice
the shutdown date is the effective date of the latest completed terminal event.
The terminal types, from the profile of every event type:

| Type                       | Completed on inactive records |
| -------------------------- | ----------------------------- |
| `DISSOLUTION`              | 197,494                       |
| `MERGERS_AND_ACQUISITIONS` | 39,844                        |
| `LIQUIDATION`              | 16,116                        |
| `ABSORPTION`               | 6,767                         |
| `BREAKUP`                  | 147                           |

`ABSORPTION` and `BREAKUP` end the entity by definition and were added to the
expected list. `BANKRUPTCY` (1,075 completed on inactive records) and
`INSOLVENCY` (175) are not terminal: an entity survives both, and a later
dissolution or liquidation dates its end. `DEMERGER`, `SPINOFF` and the
`TRANSFORMATION_*` types leave the entity in place. Events with status
`IN_PROGRESS` or `WITHDRAWN_CANCELLED` never date a shutdown.

## Shared legal addresses

Most US legal addresses are a registered agent's. 287,464 of the 366,339 US
legal addresses (78.5%) have a care-of first line (`C/O ...` or `CARE OF ...`),
against 62,631 headquarters addresses (17.1%). The prepare step reads the
street from the next address line for those (276,015 legal and 54,038
headquarters addresses in the US) and leaves it blank when there is none
(11,449 legal and 8,593 headquarters). Worldwide the counts are 695,803
replaced and 100,730 blanked, legal and headquarters together.

After that, the 10 most shared US legal street plus city values are
registered-agent and filing-service street addresses, carried by entities
that have nothing else in common. They are named here because they are
values to be excluded, not matches:

| Street / city                                        | Entities |
| ---------------------------------------------------- | -------- |
| 251 LITTLE FALLS DRIVE / WILMINGTON                  | 46,424   |
| CORPORATION TRUST CENTER / WILMINGTON                | 36,878   |
| CORPORATION TRUST CENTER 1209 ORANGE ST / WILMINGTON | 10,795   |
| 850 NEW BURTON ROAD / DOVER                          | 6,395    |
| 1209 ORANGE STREET / WILMINGTON                      | 5,261    |
| 2711 CENTERVILLE ROAD / WILMINGTON                   | 3,410    |
| `<AGENT-STREET-A>` / DOVER                           | 2,747    |
| 850 NEW BURTON ROAD SUITE 201 / DOVER                | 2,248    |
| `<AGENT-STREET-B>` / WILMINGTON                      | 2,141    |
| `<AGENT-STREET-C>` / WILMINGTON                      | 1,948    |

Three streets are shown as placeholders. Each is a filing agent's address
here, but in another project's index one carrier or bank at the same street
was matched by an accusatory sweep, so naming the street would name it too.

One agent's address appears under several spellings (with and without the
building name, the suite, or `STREET` abbreviated), so an exact-value ignore
list would need every spelling. That is why the address signal reads the
headquarters address, and why any legal-address signal needs a
`max_shared_records` limit rather than an ignore list.

## Name stop list

The phonetic analyzers drop the words below (`entity_word_stop` in
`configuration/entities/index-settings.json`), so two unrelated entities do not
score as alike because both are an "LLC" or a "GmbH". The analyzers themselves
are FDIC-Banks' with this list in place of the bank words. Measured 2026-11-26,
before the first load, as the share of `LEGAL_NAME` values containing each
word (a word counted once per name), in two populations: the 366,339 US
records, where the predecessors are, and all 3,508,047 records, where the
candidates come from. The list is the union of both.

Words are counted as the stop filter sees them: the `name_phonetic` chain up
to the filter (standard tokenizer, `icu_normalizer`, `icu_folding`,
`punct_white`), applied by Elasticsearch to a scratch index of the names and
counted with a terms aggregation. That matters for dotted spellings: the
standard tokenizer keeps `L.L.C.` as one token and `punct_white` turns its dots
into spaces, so the stopword that matches it is `l l c`, with spaces. A
stopword written `l.l.c.` would never match anything. The four single
characters are the ideographs of the Chinese legal form for a limited company,
which the standard tokenizer splits one per token.

| Word         | US     | All    | Word            | US    | All   |
| ------------ | ------ | ------ | --------------- | ----- | ----- |
| `llc`        | 52.35% | 5.56%  | `co`            | 1.01% | 1.65% |
| `inc`        | 11.90% | 2.21%  | `management`    | 1.64% | 1.07% |
| `limited`    | 1.15%  | 10.41% | `equity`        | 1.62% | 0.68% |
| `fund`       | 8.35%  | 3.62%  | `s l`           | 0.00% | 1.59% |
| `gmbh`       | 0.00%  | 5.55%  | `investment`    | 1.57% | 0.96% |
| `trust`      | 5.10%  | 3.21%  | `corporation`   | 1.55% | 0.44% |
| `lp`         | 4.85%  | 0.80%  | `a`             | 0.96% | 1.54% |
| `b v`        | 0.00%  | 4.79%  | `realty`        | 1.47% | 0.21% |
| `private`    | 0.40%  | 4.59%  | `associates`    | 1.45% | 0.26% |
| `l p`        | 4.19%  | 0.72%  | `oy`            | 0.00% | 1.44% |
| `holdings`   | 4.06%  | 1.32%  | `invest`        | 0.11% | 1.42% |
| `s r l`      | 0.00%  | 3.99%  | `investments`   | 1.40% | 1.12% |
| `ltd`        | 0.86%  | 3.91%  | `global`        | 1.38% | 1.15% |
| `holding`    | 0.61%  | 3.80%  | `series`        | 1.37% | 0.24% |
| `限`         | 0.00%  | 3.03%  | `s a`           | 0.00% | 1.34% |
| `有`         | 0.00%  | 3.02%  | `s`             | 0.62% | 1.32% |
| `公`         | 0.00%  | 3.01%  | `property`      | 1.30% | 0.34% |
| `司`         | 0.00%  | 3.01%  | `iii`           | 1.27% | 0.35% |
| `owner`      | 2.93%  | 0.31%  | `international` | 1.24% | 0.93% |
| `ab`         | 0.15%  | 2.83%  | `bank`          | 1.23% | 0.33% |
| `partners`   | 2.75%  | 0.70%  | `income`        | 1.22% | 0.34% |
| `etf`        | 2.74%  | 0.50%  | `apartments`    | 1.21% | 0.13% |
| `ii`         | 2.71%  | 0.77%  | `portfolio`     | 1.19% | 0.34% |
| `company`    | 2.69%  | 1.15%  | `and`           | 1.19% | 1.04% |
| `l l c`      | 2.61%  | 0.29%  | `credit`        | 1.16% | 0.38% |
| `capital`    | 2.55%  | 1.55%  | `partnership`   | 1.15% | 0.24% |
| `of`         | 2.32%  | 0.70%  | `real`          | 1.12% | 0.40% |
| `aps`        | 0.00%  | 2.31%  | `kg`            | 0.01% | 1.10% |
| `properties` | 2.22%  | 0.42%  | `park`          | 1.08% | 0.22% |
| `the`        | 2.19%  | 2.16%  | `energy`        | 1.05% | 0.49% |
| `sl`         | 0.07%  | 2.19%  | `estate`        | 1.04% | 0.38% |
| `i`          | 1.92%  | 0.99%  | `di`            | 0.01% | 1.02% |
| `as`         | 0.07%  | 1.90%  | `cap`           | 1.01% | 0.19% |
| `street`     | 1.89%  | 0.27%  | `corp`          | 0.90% | 0.28% |
| `group`      | 1.78%  | 1.12%  | `srl`           | 0.00% | 0.89% |
| `de`         | 0.21%  | 1.76%  | `sa`            | 0.06% | 0.77% |

The cut is every word at or above 1% in either population. `corp`, `srl` and
`sa` are also stopped although each is under 1%, because each is another
spelling of a stopped form (`corporation`, `s r l`, `s a`). As with FDIC the
list holds generic words as well as legal forms (`street`, `owner`, `ii`,
`properties`); a word in more than 1% of names identifies nobody whatever it
means. A name made only of stopped words has no phonetic tokens and the phonetic
signals read it as not evaluable; in a seeded sample of 5,000 names that was 2
US names (0.04%) and 4 worldwide (0.08%). The `name-token` signal reads the
unstopped `clean` subfield and still scores them, except for the legal forms its
`legal_forms` list removes first. A name that is nothing but legal forms is
not evaluable there either (see "Legal forms in both name signals" below).

The legal forms on this list that the anonymization scanner's suffix list
lacked were added to it in the same change (`LIMITED`, `HOLDING`,
`PARTNERSHIP`, `B.V.`, `S.R.L.`, `S.L.`, `SA`, `AB`, `APS`, `AS`, `OY`, `KG`
and their spellings), so a GLEIF name ending in one is extracted and looked up
(`tests/test_scan_identifiers_leis.py`,
`test_gleif_stop_list_legal_forms_are_extracted`).

### German stop words

The list above was cut on US names and on the whole register, where no single
country outside the US weighs much, so German legal forms below 1% worldwide
were not on it. Measured 2026-11-27 the same way, on `LEGAL_NAME.clean` of
`entities-2026.11.26-000001`, in the 13,184 records of the German population
(`LEGAL_COUNTRY` `DE`, the US population's other filters) and a sample of
10,000 of the 260,978 German records drawn with `random_score` (seed
20261127). `gmbh` (69.49% of the population), `co` (28.85%), `kg` (28.30%),
`holding`, `management`, `invest` and `capital` were already stopped. These 33
were not, and were added:

| Word                 | DE population | All DE | Word                       | DE population | All DE |
| -------------------- | ------------- | ------ | -------------------------- | ------------- | ------ |
| `mbh`                | 8.08%         | 4.07%  | `mit`                      | 1.68%         | 1.66%  |
| `und`                | 5.29%         | 6.65%  | `beschrankter`             | 1.62%         | 1.47%  |
| `stiftung`           | 0.82%         | 5.64%  | `haftung`                  | 1.62%         | 1.48%  |
| `ms`                 | 4.92%         | 0.57%  | `volksbank`                | 1.44%         | 0.22%  |
| `eg`                 | 3.31%         | 0.74%  | `vermogensverwaltung`      | 1.23%         | 1.41%  |
| `haftungsbeschrankt` | 2.81%         | 3.19%  | `consulting`               | 1.18%         | 1.41%  |
| `ug`                 | 2.85%         | 3.13%  | `objekt`                   | 1.38%         | 0.35%  |
| `e v`                | 0.52%         | 2.72%  | `der`                      | 0.74%         | 1.37%  |
| `gbr`                | 2.30%         | 2.59%  | `raiffeisenbank`           | 1.37%         | 0.11%  |
| `gesellschaft`       | 2.51%         | 2.10%  | `1`                        | 1.24%         | 0.49%  |
| `ag`                 | 2.47%         | 1.51%  | `deutschland`              | 1.15%         | 0.72%  |
| `schiffahrts`        | 2.29%         | 0.19%  | `vermogensverwaltungs`     | 1.14%         | 0.85%  |
| `fur`                | 1.93%         | 2.19%  | `service`                  | 1.14%         | 0.81%  |
| `verwaltungs`        | 2.11%         | 1.89%  | `schiffahrtsgesellschaft`  | 1.04%         | 0.16%  |
| `immobilien`         | 1.84%         | 1.95%  | `beteiligungsgesellschaft` | 1.03%         | 0.71%  |
| `beteiligungs`       | 1.87%         | 1.26%  | `zedora`                   | 1.02%         | 0.08%  |
| `fonds`              | 0.63%         | 1.77%  |                            |               |        |

The cut is the same 1% in either population. `icu_folding` has already turned
`ä`, `ö` and `ü` into plain vowels, which is why `beschränkter` is stopped as
`beschrankter`, and `ß` into `ss`. `ms` is the motor-ship prefix that
single-ship partnerships put before the ship's name, and `schiffahrts` and
`schiffahrtsgesellschaft` the shipping words beside it; together they are why
the population, closed companies, has more shipping words than German names at
large. `zedora` is one sponsor's vehicle-series word, on 1.02% of the German
population and 0.08% of German records, stopped by the same rule: like `owner`
or `iii` above it says which family of vehicles a name belongs to, not which
entity, and left in it would make every vehicle of the series score alike.

What the additions reach, counted on `entities-2026.11.27-000001` after the
reload: 5,425 of the German population's 13,184 names carry at least one of
the 33, against 230 of the US population's 14,468, and 36 German names (12
US) are left with no phonetic code at all, which the phonetic signals read as
not evaluable and `name-token` still scored at the time. The US sweeps' recall did not
move (under "German sweeps").

`tests/test_gleif_analysis.py` pins the additions on the analyzers
themselves: each German form and filler (`mbH`, `UG (haftungsbeschränkt)`,
`e.V.`, `GbR`, `eG`, `AG`, `Gesellschaft mit beschränkter Haftung`,
`und für der`) leaves no token in `name_phonetic` or `name_phonetic_bm`, and
one name under four legal forms keeps identical codes. The anonymization
scanner's suffix list gained `mbH`, `UG`, `GbR`, `eG` and `e.V.` in the same
change (`test_country_stop_list_legal_forms_are_extracted`).

### Italian stop words

Measured 2026-11-27 the same way, on `entities-2026.11.27-000001` after the
German additions, in the 19,859 records of the Italian population and a sample
of 10,000 of the 264,663 Italian records (seed 20261127). `s r l` (49.63% of the
population), `srl`, `di`, `a`, `holding`, `group`, `service` and `trust` were
already stopped. These 22 were not, and were added:

| Word             | IT population | All IT | Word           | IT population | All IT |
| ---------------- | ------------- | ------ | -------------- | ------------- | ------ |
| `in`             | 23.66%        | 5.38%  | `cooperativa`  | 2.61%         | 1.80%  |
| `liquidazione`   | 21.23%        | 2.87%  | `semplice`     | 1.16%         | 1.66%  |
| `societa`        | 10.39%        | 11.66% | `italia`       | 1.41%         | 1.54%  |
| `s p a`          | 9.19%         | 6.49%  | `per`          | 1.17%         | 1.40%  |
| `c`              | 7.32%         | 6.57%  | `la`           | 1.33%         | 1.37%  |
| `e`              | 5.59%         | 6.15%  | `del`          | 0.86%         | 1.18%  |
| `limitata`       | 3.85%         | 4.85%  | `costruzioni`  | 1.00%         | 1.17%  |
| `responsabilita` | 3.85%         | 4.79%  | `semplificata` | 0.68%         | 1.15%  |
| `s a s`          | 4.06%         | 3.45%  | `fondazione`   | 0.05%         | 1.05%  |
| `s n c`          | 3.64%         | 3.03%  | `banca`        | 1.02%         | 0.18%  |
| `immobiliare`    | 3.12%         | 3.04%  |                |               |        |
| `agricola`       | 1.69%         | 2.77%  |                |               |        |

`spa`, `sas` and `snc` (0.61%, 0.69% and 0.66% of the population) are also
stopped, as `corp`, `srl` and `sa` are, because each is an undotted spelling of
a stopped form. `c` and `e` are the `& C.` and `e` of a partnership's name
(`<PARTNER> & C. S.n.c.`).

**`in liquidazione` is the one that matters.** It is the status an Italian
company carries in its name while it is wound up, so it sits on 21% of the
population, the closed companies, against 3% of Italian names at large, and
its successor is registered without it. Left in, it put two phonetic codes on
every company in liquidation that its successor lacks, and gave every
liquidating company two codes in common with every other.

Neither the US nor the German word counts have a status word at 1% or more.
`tests/test_gleif_analysis.py` pins the forms and fillers against the
analyzers, and one name with and without `in liquidazione`, as an `S.p.A.` and
as a partnership, keeps identical codes. The anonymization scanner's suffix
list gained `S.p.A.`, `S.a.s.` and `S.n.c.` with their undotted spellings
(`test_country_stop_list_legal_forms_are_extracted`).

### Legal forms in both name signals

The lists above were cut by frequency, so a legal form under 1% stayed in
unless it was another spelling of a stopped one. That was harmless while legal
forms were only a phonetic question. It stopped being harmless once
`name-token` was found crediting them. On the absorption sweeps' tune half, a
pair matching only on an exact headquarters address totals 0.243, and a
shared `GmbH`, `S.r.l.` or `LLC` lifted many such pairs to 0.28–0.34. Two
rules now hold, and `tests/test_legal_forms.py` fails if either slips:

- Every GLEIF sweep's `name-token` signal carries one `legal_forms` list, the
  US, German and Italian forms together. The country configs must stay the US
  config with only the country changed. The listed forms are deleted from both
  names before their words are compared.
- `entity_word_stop` stops every form that list names, so the phonetic arms
  never encode one either.

What the second rule added (2026-11-29). The count in brackets is how many
loaded documents carry the token:

- **US and common-law forms:** `llp` (27,788), `plc` (7,818), `incorporated` (1,878), `pc` (676),
  `pllc`, `lllp`, and the dotted `l l p`, `p c`, `p l l c`.
- **German:** `aktiengesellschaft` (1,992), `se` (1,793), `ohg` (758), `kgaa` (240),
  `vvag` (193), `partg`, `partgmbb`, `mbb`, the dotted `g m b h`, `co kg` and
  `e g`, and the words of `eingetragene Genossenschaft` and `eingetragener
Verein`.
- **Italian:** `srls` (624), `sapa`, `scarl`, `scrl`, the dotted `s r l s`, `s a p a`,
  `s c a r l`, `s c r l` and `s s`, and the words of the spelled-out forms
  (`azioni`, `accomandita`, `collettivo`, `nome`, `consortile`).

A dotted form is listed as its single token. Listing its letters would stop
every initial `S`, `R` or `L` in every name. So a form typed with spaces
between its letters (`S R L`) still reaches the phonetic arms as loose letters;
`name-token` drops it only when every letter is present. The additions took
effect when `entities` was reindexed into `entities-2026.12.13-000001`.

What this does to a pair, with `<A>`, `<B>` and `<C>` standing for
distinctive name words:

| Names compared                       | `name-token` before | after         | phonetic codes after            |
| ------------------------------------ | ------------------- | ------------- | ------------------------------- |
| `<A> GmbH` vs `<B> GmbH`             | 0.42                | 0.0           | unchanged (`gmbh` was stopped)  |
| `<A> <B> S.r.l.` vs `<A> <C> S.r.l.` | 0.58                | 0.42          | unchanged (`s r l` was stopped) |
| `<A> GmbH` vs `<A> AG`               | 0.42                | 1.0           | unchanged (both were stopped)   |
| `<A> <B> LLP` vs `<C> LLP`           | 0.38                | 0.0           | `LP` no longer encoded          |
| `GmbH` vs `<A> GmbH`                 | 0.75                | not evaluable | not evaluable, as before        |

Dropping a shared form can only lower a pair's name score. Scores rose where
the two names carried different forms, or one carried none, because the form
no longer dilutes an identical name. That rise is why the reading lists grew
in the 2026-12-13 sweeps (the top-level README's closed item has the figures).
Their 0.95 interval was re-read the same day, and about half of it is still
real ("Re-read after legal forms stopped counting").

## Phonetic encoders

`name_phonetic` uses `double_metaphone` at its default code length of 4, and
`name_phonetic_bm` uses `beider_morse` pinned to English and Spanish, chosen
with `scripts/compare_phonetic_encoders.py` before the load. The script was run
on `LEGAL_NAME` in the scratch index of all 3,508,047 names used for the stop
list, with the stop list applied (`--base-filters
icu_normalizer,icu_folding,punct_white,entity_word_stop`). All-edits AUC on 600
names, three seeds, 2026-11-26:

| Encoder                            | Seed 20261126 | Seed 7 | Seed 99 |
| ---------------------------------- | ------------- | ------ | ------- |
| `double_metaphone`, max_code_len 4 | 0.860         | 0.871  | 0.860   |
| `double_metaphone`, max_code_len 6 | 0.851         | 0.863  | 0.854   |
| `metaphone`                        | 0.851         | 0.862  | 0.852   |
| `beider_morse` english+spanish     | 0.772         | 0.787  | 0.782   |
| no encoder (cleaned tokens)        | 0.737         | 0.745  | 0.748   |

The order held on every seed, so the code length is 4, as CMS-Providers chose
for hospital names, rather than FDIC-Banks' and DOT-Commercial's 6. The margin
is under 0.01, a small gain rather than a fix. Recall at a 1% false-match rate
agrees (66.6%, 68.2% and 67.3% at length 4 against 66.3%, 66.4% and 66.2% at
6). Beider-Morse scores below every metaphone variant on its own but is kept as
the second arm: it is its own subfield, so a sweep can weight it on its
own, and DOT-Commercial showed it catching cross-language respellings that
double-metaphone keeps apart ("Name and address analyzers" there), which
matters more in a register that is mostly non-US names. The sampled names are
only those written in Latin capitals, digits and common punctuation, because
the script's edits are defined over A-Z.

## Loading

```bash
.venv/bin/python scripts/check_mapping_coverage.py --project=GLEIF-Entities --step=entities
.venv/bin/python execute_project.py --project=GLEIF-Entities --step=entities-ingestion-setup
.venv/bin/python execute_project.py --project=GLEIF-Entities --step=entities   # about 3 minutes
```

The coverage check reports 0 of 27 columns unpinned. It lists `HQ_LOCAL` and
`LEGAL_LOCAL` as "pinned but not in CSV", which is expected: the ingest
pipeline derives both.

Loaded 2026-11-26 into `entities-2026.11.26-000001`, behind the alias
`entities-000001`: 3,508,047 documents from 3,508,047 CSV rows, no failed
documents, in 174 seconds for the whole step (2 minutes 42 seconds of
indexing). The primary store is 2,788 MB on one shard once later merges
settle (read 2026-11-27; 5,375 MB at load; the replica is unassigned on the
one-node cluster). `CREATION_DATE` and
`SHUTDOWN_DATE` are mapped as `date` (`strict_date_optional_time||yyyy-MM-dd`),
the parent and successor columns as `keyword` arrays.

Checked against the CSV after the load:

| Field                 | CSV rows with a value | Indexed documents with it |
| --------------------- | --------------------- | ------------------------- |
| `CREATION_DATE`       | 2,908,848             | 2,908,848                 |
| `SHUTDOWN_DATE`       | 258,562               | 258,562                   |
| `SUCCESSOR_LEI`       | 35,562                | 35,562                    |
| `SUCCESSOR_CHAIN_END` | 62,911                | 62,911                    |
| `DIRECT_PARENT_LEI`   | 127,758               | 127,758                   |
| `ULTIMATE_PARENT_LEI` | 133,967               | 133,967                   |
| `FUND_MANAGER_LEI`    | 153,655               | 153,655                   |
| `UMBRELLA_FUND_LEI`   | 75,295                | 75,295                    |
| `BRANCH_OF_LEI`       | 2,008                 | 2,008                     |
| `MASTER_FUND_LEI`     | 1,409                 | 1,409                     |

No date was dropped by the pipeline's `on_failure`. Every list column was
split: the indexed values equal the CSV's `|`-separated values
(`SUCCESSOR_LEI` 35,723, `SUCCESSOR_CHAIN_END` 63,048), and no indexed
`SUCCESSOR_LEI` contains a `|`. Of the 19,413 US inactive records, 21 have no
`SHUTDOWN_DATE`, the profile's figure; those are the predecessors
`undated_predecessors: "skip"` will skip. 6,320 have no `CREATION_DATE`, also
as profiled.

Reloaded twice on 2026-11-27, each time the same 3,508,047 documents: into
`entities-2026.11.27-000001` (184 seconds) for the German stop words and
street fold ("German sweeps"), and into `entities-2026.11.27-000002` (178
seconds) for the Italian stop words ("Italian sweeps"). The alias points at
`-000002`; the earlier generations are kept for the before figures in those
two sections.

`HQ_LOCAL` is on 2,566,272 documents and `LEGAL_LOCAL` on 2,563,963; the rest
lack a street, a city or a region (`LEGAL_REGION` is blank on 26.0% of
records, mostly outside the US). 10,809 US records have no `HQ_LOCAL`.

**Literal "NA"-like strings: placeholders stay missing, values load.** The
shared loader used to read a whole cell `NA`, `N/A`, `n/a`, `NULL`, `null` or
`None` as no value (root README hazard 11). It now loads every cell as
written, and this step's `index-config.json` declares under `na_values` the
columns whose literals are placeholders. In this file:

| Column(s)                      | Literal cells                            | Now              |
| ------------------------------ | ---------------------------------------- | ---------------- |
| `ENTITY_STATUS`                | 9,133 `NULL`, GLEIF's own value          | loads as `NULL`  |
| `LEGAL_COUNTRY` / `HQ_COUNTRY` | 109 / 103 `NA`, the ISO code for Namibia | loads as `NA`    |
| `LEGAL_NAME`                   | 1 `NA`                                   | loads as `NA`    |
| `LEGAL_STREET` / `HQ_STREET`   | 4,562 / 4,547, almost all `N/A`          | declared missing |
| `LEGAL_CITY` / `HQ_CITY`       | 4,385 / 4,389, almost all `N/A`          | declared missing |
| `LEGAL_POSTAL` / `HQ_POSTAL`   | 166 / 165                                | declared missing |
| `OTHER_NAMES` (whole cell)     | 25                                       | declared missing |

The placeholders stay absent because `HQ_LOCAL` and `LEGAL_LOCAL` are built
from street and city, and the address signal does not read `ignore_values`:
loaded as text, `N/A | N/A` would be one shared address on thousands of
entities. They are also why `HQ_LOCAL`, `LEGAL_LOCAL` and `OTHER_NAMES` sit 17,
20 and 25 documents short of a strict count of non-blank CSV cells.

**Every index loaded before this change still lacks the values**, including
`entities-2026.12.13-000001` and its predecessors: there a `term` query for
`ENTITY_STATUS` `NULL` finds nothing, and `must_not exists` is the way to find
those records. A reload from the CSV (`index-populate`) fixes it; a `_reindex`
does not, because it copies each document's `_source` from the old index
and so carries the missing values forward. The sweeps are not expected to
move: the predecessor population selects `INACTIVE` US records, so neither
value enters it, and no candidate query or signal reads `ENTITY_STATUS` or
`LEGAL_COUNTRY`. A Namibian candidate's pair summary shows `NA` where it showed
nothing, and the one `NA` legal name can now be retrieved and scored as a name.
See hazard 17.

## Hazards

1. **An offset date converted to UTC moves a day.** GLEIF writes
   `1996-01-01T00:00:00+01:00`; in UTC that is 1995-12-31, enough to move a
   same-day successor between the two sweeps. `iso_day` truncates to the
   calendar day. Guarded by `tests/test_gleif_prepare.py`
   (`test_offset_date_keeps_calendar_day`).
2. **A self-successor is a recall miss nothing can fix**, because the
   candidate search excludes the predecessor's own id. Dropped and counted (0
   in this publish). Guarded by `test_self_successor_dropped_and_counted`.
3. **A renamed or missing column would load as blanks**: millions of entities
   with no successor or date, and a successful load. `read_zip_csv` refuses a
   header missing any configured column, and a zip that holds anything but one
   CSV (FDIC hazard 3's lesson). Guarded by `test_missing_column_refused` and
   `test_zip_must_hold_one_csv`.
4. **A stub, an error page or a cut-off transfer saved as data** (the CMS
   incidents). `download` refuses a non-200 status, a body starting with `<`,
   a file below the floor and a file that is not a zip. Guarded by
   `tests/test_gleif_fetch.py`.
5. **Two files from different publishes.** The prepare step joins Level 2 onto
   Level 1, so an old `rr.zip` kept beside a new `lei2.zip` would attach stale
   parents and report success. A failed download removes any earlier copy of
   its file as well as the partial one (`test_failed_download_leaves_nothing`),
   but a run killed between the two downloads still leaves a mixed pair. So the
   prepare step reads the publish stamp that starts each zip's member name
   (`<yyyymmdd>-<hhmm>-gleif-goldencopy-...`) and refuses two that differ, or a
   member with no stamp. Guarded by `test_mixed_publish_refused`.
6. **A delta file mistaken for the full file.** The publish JSON lists
   last-day and last-week deltas whose zips are valid and well above the
   floors. Only `full_file.csv` is read. Guarded by
   `test_resolves_full_file_urls`.
7. **A `|` inside a value would split it in the ingest pipeline.** 418 values
   carried one; each became a space. Guarded by
   `test_separator_in_value_replaced_and_counted`.
8. **The surviving side of a merger carries the merger event too**: 3,574
   completed `MERGERS_AND_ACQUISITIONS` events sit on active records. A
   shutdown date taken from it would mark a live acquirer as ended, so events
   date only inactive records. Guarded by
   `test_shutdown_prefers_own_end_date_then_latest_terminal_event`.
9. **Successor cycles.** None in this publish (0). A cycle would loop forever,
   so each is collapsed into one node. A cycle with an exit resolves to the
   ends its exit reaches; only a closed cycle gives its members its smallest
   LEI as their chain end. Guarded by `test_chain_end_survives_a_cycle` and
   `test_chain_end_of_a_cycle_with_an_exit`.
10. **The CSV keeps only five of each repeated element.** Successors, names
    and events past the fifth are not in the file at all. 14 records fill the
    fifth successor slot and 21,620 the fifth event slot, so a terminal event
    past the fifth would be lost; inactive records left without any shutdown
    date number 2,107. Nothing guards this: only the JSON or XML golden copy
    would carry the rest.
11. **Successors named without an LEI** (18,373) cannot be truth links. They
    are counted, not guessed at.
12. **A vocabulary that stops matching leaves a column blank everywhere.** A
    relationship type renamed in a new RR-CDF release would leave its parent
    column empty on every entity, and a renamed terminal event type or status
    would leave every inactive record without a shutdown date. Both would
    load. The prepare step refuses a configured relationship type that
    matches no Level 2 row, and a run in which no inactive record gets a
    `SHUTDOWN_DATE`, including one with no `INACTIVE` record at all (a renamed
    status value would make every record look active). Guarded by
    `test_relationship_type_with_no_rows_refused`,
    `test_no_dated_inactive_record_refused` and `test_no_inactive_record_refused`.
13. **A care-of first line is the agent, not the street.** Kept as the street,
    the `*_LOCAL` address fields derived from it would hold the filing agent's
    name, and every client of one agent would match every other on address.
    When the first line starts `C/O` or `CARE OF` (any case), the street is
    read from the first additional line, or left blank when there is none (see
    "Shared legal addresses" for the counts). Guarded by
    `test_care_of_street_read_from_next_line`.
14. **A street without its town matches every same-named street.** FDIC
    listed a bare "Main Street" for 1,481 banks, and compared on the street
    alone each matched every other at 1.0 across state lines (FDIC hazard 5).
    `HQ_LOCAL` and `LEGAL_LOCAL` copy FDIC's `STREET_LOCAL`:
    `<street> | <city> <region>`, set only when all three parts are present,
    because `<street> | ` would again match every namesake with no town.
    Guarded by `tests/test_gleif_pipeline.py`
    (`test_local_address_needs_city_and_region`).
15. **A date that fails the strict mapping drops the whole entity.**
    Elasticsearch rejects the document, not the value, so one malformed
    creation date would remove a predecessor or its successor from every
    sweep, and the load would report one failure among millions. Each date
    processor removes its own field on failure instead. Guarded by
    `test_date_failure_removes_field`.
16. **A `|`-joined column left unsplit is one long keyword.** A parent or
    successor LEI inside it would never equal the other record's `LEI`, so
    every declared link through it would read as missing while the load
    succeeded. The pipeline splits every column `EntityColumns.list_valued()`
    names, read from the prepare script itself so a new list column cannot be
    missed. Guarded by `test_list_columns_are_split`.
17. **The loader turned a literal `NA`, `N/A` or `NULL` into no value.**
    `utils/csv_load_utils.py` read with pandas' default `na_values`, which
    every project's load shared, so Namibia's country code `NA` and GLEIF's
    `ENTITY_STATUS` `NULL` loaded as absent (counts under "Loading"). Nothing
    errored and the count matched. Fixed: only a blank cell is missing, and
    this step declares its placeholder columns in `na_values`. Indexes loaded
    before the fix still lack the values until reloaded from the CSV; a
    `_reindex` copies them forward missing. Guarded by
    `tests/test_csv_literal_na.py`.
18. **A duplicate registration read as a succession.** A `DUPLICATE` record
    names the LEI it duplicates as its successor, so the pair is one entity
    with one name: the easiest recall there is, and none of it real. The sweep
    population excludes `REGISTRATION_STATUS` `DUPLICATE`, `CATEGORY` `FUND`
    and `CATEGORY` `BRANCH` through `not` clauses ("Decisions from the
    profile"). Guarded by `tests/test_gleif_configs.py`
    (`test_population_excludes_what_profiling_found`, whose expected
    exclusions are written from this README, not read from the config) and by
    the literal query pinned in `tests/test_population.py`
    (`test_shipped_configs_build_unchanged`).
19. **A list-valued name field failed every candidate search it was in.**
    `OTHER_NAMES` is a list, and the name signals passed it whole as a `match`
    query, which Elasticsearch rejects (`[match] unknown token [START_ARRAY]`).
    The rejection failed the predecessor's whole candidate query, address seed
    included, so every predecessor with another name got no candidates; the
    sweep logged one error line per predecessor and carried on. Found in the
    first timed sample. The name signals now seed one clause per name; a
    scalar field builds the same clause as before, so FDIC's and
    DOT-Commercial's queries are unchanged. This governs seeding only: scoring
    still reads the `OTHER_NAMES` token set from mtermvectors, which is the
    union of up to ten names, so containment can be met by tokens drawn from
    different names (see follow-up 7). Guarded by `tests/test_signals.py`
    (`test_list_valued_name_field_seeds_one_clause_per_name`).
20. **A registered agent's address on a legal-address signal links every
    client of the agent** (see "Shared legal addresses"). The address signal
    reads `HQ_LOCAL`, and any signal reading a `LEGAL_*` address field must
    carry a `max_shared_records` limit that the corpus frequency scan
    actually enforces. Guarded by `test_legal_address_is_rarity_limited`,
    which passes vacuously today because no signal reads a legal address.
    Shared headquarters addresses are not limited: see "Shared headquarters
    addresses" under "Sweeps".
21. **An analyzer edit that breaks German or Italian names, or German
    streets, logs success.** The country stop words and the `Straße` /
    `Str.` fold live in the index settings, so the signals compare whatever
    tokens they get and a sweep on a broken analyzer finishes cleanly with
    lower recall. Guarded by `tests/test_gleif_analysis.py`, which builds a
    scratch index from the committed settings and checks the German and
    Italian forms leave no phonetic token, one name under several legal
    forms (or `in liquidazione`) keeps identical codes, the three street
    spellings fold together and US streets are unchanged (skipped without
    Elasticsearch). A country sweep tuned apart from the US one would make
    the comparisons under "German sweeps" and "Italian sweeps" measure two
    configurations; `test_country_sweep_is_the_us_sweep_with_another_country`
    fails if anything but the country differs.
22. **A copied step's mapping lands on the step it was copied from.** The
    country steps' `index-mappings.json` named the US pair index, so
    `index-map` mapped the US index and left each country's dynamically
    mapped, with every phase logging success ("Italian sweeps"). Guarded by
    `tests/test_mapping_target.py`: every shipped mapping file must name the
    index its step creates, and `index-map` refuses one that does not.
23. **A rule that compares names, used as a tag, would hide successions.**
    Two names that differ only by a series number or `Holding` mark related
    companies, but they also mark mergers inside one group, and GLEIF
    registers many of those as successions (see "Labels for related names").
    Tagged `explains`, the unregistered ones would leave the reading list
    while every phase logged success. A `name-variant` rule may only label: one
    with role `truth` or `explains` is refused when the config loads, and a
    label never changes a pair's tag. Guarded by `tests/test_name_variant_rule.py`
    (`test_a_name_variant_rule_cannot_explain`,
    `test_a_label_never_changes_the_tag`, and the cases a rule must not fire
    on: a legal-form change, the same name, another address, no address) and
    `tests/test_gleif_configs.py`
    (`test_name_variant_rules_label_related_names_and_spare_legal_form_changes`).
    The schema rejected these rules when they were first added, and no test
    noticed, because only the DOT and CMS configs were validated;
    `tests/test_config_schema_shipped.py` now validates every project's.

## Sweeps

Two sweeps over `entities-000001` partition time at one overlap value
(`-180` days, the reappearance `min_gap_days`), as FDIC-Banks' do, so each
succession is searched by exactly one of them
(`tests/test_succession_window_pairs.py`):

| Step               | Gap window (successor `CREATION_DATE` minus predecessor `SHUTDOWN_DATE`) | Undated candidates | Temporal signal                                      |
| ------------------ | ------------------------------------------------------------------------ | ------------------ | ---------------------------------------------------- |
| `lei-reappearance` | -180 to +365 days                                                        | excluded           | yes, `max_gap_days` 365, `before_shutdown_scale` 1.0 |
| `lei-absorption`   | up to -181 days, no lower bound                                          | kept               | none                                                 |

The population (`us-inactive`) is `ENTITY_STATUS` `INACTIVE` and
`LEGAL_COUNTRY` `US`, less `FUND`, `BRANCH` and `DUPLICATE`: 14,468 records.
Predecessors with no `SHUTDOWN_DATE` are skipped. Candidates are drawn from
the whole register.

**Signals.** `name-phonetic` (`phonetic` and `phonetic_bm`) and `name-token`
(`clean`), each over `LEGAL_NAME` and `OTHER_NAMES` with `cross_field`, and
`address` on `HQ_LOCAL` (`clean` exact, `tokens` fuzzy, state `HQ_REGION`);
`lei-reappearance` adds `temporal`. The starting weights were part 1's tuned
`bank-absorption` weights, scaled by 0.73 in reappearance beside `temporal` at
0.27, the split `bank-reappearance` uses; the committed weights, seeds and caps
are under "Tuned configuration". There is no phone, email, website or vehicle
identifier to use. No placeholder was found on the LEI columns, so
`ignore_values` is empty.

**Declared links.** `complete_truth` is false: GLEIF records a successor only
when the filer reports one. The one `truth` rule is the forward
`SUCCESSOR_LEI` key (`gleif-successor`); only a forward key rule can be truth,
because recall counts the targets a predecessor names itself
(`test_only_truth_rule_is_the_successor`). Everything else is `explains`:

| Rule                                                         | Kind                   | Field                 |
| ------------------------------------------------------------ | ---------------------- | --------------------- |
| `gleif-direct-parent` / `gleif-direct-child`                 | key, forward / reverse | `DIRECT_PARENT_LEI`   |
| `gleif-ultimate-parent` / `gleif-ultimate-child`             | key, forward / reverse | `ULTIMATE_PARENT_LEI` |
| `gleif-head-office` / `gleif-branch`                         | key, forward / reverse | `BRANCH_OF_LEI`       |
| `gleif-fund-manager` / `gleif-managed-fund`                  | key, forward / reverse | `FUND_MANAGER_LEI`    |
| `gleif-umbrella-fund` / `gleif-sub-fund`                     | key, forward / reverse | `UMBRELLA_FUND_LEI`   |
| `gleif-master-fund` / `gleif-feeder-fund`                    | key, forward / reverse | `MASTER_FUND_LEI`     |
| `gleif-shared-direct-parent`, `gleif-shared-ultimate-parent` | shared                 | the two parent fields |
| `gleif-successor-tree`                                       | shared                 | `SUCCESSOR_CHAIN_END` |

`gleif-successor-tree` is GLEIF's `fdic-merger-tree`: two entities in one
recorded chain or tree (A paired with C when A names B and B names C, or two
entities absorbed into one successor) are explained, not found.

Two more rules, `gleif-name-series` and `gleif-name-role-word`, have role
`label`: they write a label on the pair and leave its tag alone. See "Labels
for related names".

### Shared headquarters addresses

Many headquarters addresses are shared too, though by fewer records than the
legal ones: a filing agent's street used as the headquarters, or one asset
manager's office on every fund and vehicle it runs. Counted 2026-11-26 on
`HQ_LOCAL.keyword` folded to lower case (the `clean` subfield the signal
compares is analyzed text and cannot be aggregated, so these are a lower
bound: spellings that differ only in punctuation count apart):

| Records sharing one `HQ_LOCAL` | US records (355,530 with `HQ_LOCAL`) | All records (2,566,272) |
| ------------------------------ | ------------------------------------ | ----------------------- |
| at least 300                   | 42 values, 37,796 records            | 132 values, 103,037     |
| at least 1,000                 | 7 values                             | 24 values               |
| most shared                    | 5,965                                | 6,208                   |

**No limit is set, because none would take effect.** `max_shared_records`
reaches only fields a signal reports through `exact_evidence_fields`, which
the corpus frequency scan reads. The address signal reports none and never
consults the ignored values, so an `HQ_LOCAL` entry would pass validation and
change nothing. Limiting a shared address needs the address signal to report
its exact subfield to the scan, a framework change outside this sweep.

The cost is precision, not retrieval. The address signal scores an exact
`HQ_LOCAL` match 1.0. At the starting weight (0.4 in `lei-absorption`) that
alone cleared `min_total_score` 0.35; at the tuned 0.25 of 1.03 and 0.22 of
1.02 ("Tuned configuration") a shared office alone no longer clears the floor,
but it still dominates the top of the absorption list: 4,459 of the 5,745
tune-half `none` pairs at 0.70 and above in the final run (77.6%) share an
exact headquarters address, against 95% before tuning. The shared addresses do
not fill the candidate cap: see "Full sweeps".

### Timed sample and the candidate filter

A local, uncommitted `population.max_records: 1000` on both sweeps
(2026-11-26), the first 1,000 predecessors by `LEI`, run before the full
sweeps (it found hazard 19). **Successor category of emitted pairs:**

| Step               | `GENERAL` | `FUND` | `BRANCH` | Other | `FUND` + `BRANCH` |
| ------------------ | --------- | ------ | -------- | ----- | ----------------- |
| `lei-absorption`   | 8,017     | 629    | 7        | 62    | 636 (7.3%)        |
| `lei-reappearance` | 8,272     | 1,158  | 5        | 265   | 1,163 (12.0%)     |

**Decision: no candidate filter (plan Task 7 skipped).** The rule is set on the
absorption sample, where funds and branches are 7.3% of emitted pairs, under
the 10% at which they were judged to cost recall through the candidate cap.
The capped candidate sets were re-run with their categories read back: funds
and branches fill 10.1% of the absorption sets' slots (16.5% for
reappearance), and are the majority of a set in 49 of 959 capped absorption
sets (44 of 691 for reappearance; the re-run also searched the sample's 2
undated predecessors), so funds are not what fills the cap.

Reappearance is above 10% (12.0%). Its funds are noise in the findings rather
than a recall cost: of the 74 truth links its sample names, none was matched by
the seeds and the window but cut by the cap. In absorption, 9 of 74 were. Those
9 are a cap cost of general entities, which a fund filter would not recover.

### Full sweeps

The first full sweeps ran 2026-11-26 at the starting weights (runs A0 and R0
of the tuning log, pair indexes `lei-absorption-pairs-2026.11.26-000003` and
`lei-reappearance-pairs-2026.11.26-000002`), skipping the 19 predecessors with
no `SHUTDOWN_DATE`; neither reported a lookup, scoring or index error. The
tuned runs' figures are under "Tuned full sweeps".

The candidate cap binds on 96% of absorption's 14,449 searched predecessors
and 70% of reappearance's, far more than FDIC's 1,056 of 23,634. The
`name-phonetic` seed fills it. Counted on 200 predecessors drawn at random
from the population (seed 20261126), each seed's own clauses under the
sweep's window filter and own-id exclusion, read-only `_count`:

| Seed alone reaching 500 | `lei-absorption` | `lei-reappearance` |
| ----------------------- | ---------------- | ------------------ |
| `name-phonetic`         | 190 (95.0%)      | 144 (72.0%)        |
| `address`               | 8 (4.0%)         | 2 (1.0%)           |
| both seeds together     | 190 (95.0%)      | 145 (72.5%)        |

The address seed never reached the cap where the name seed did not. Tuning
the cap is therefore a question about the name seed (phonetic codes shared
across 3.5 million names), not about shared addresses, which matter for
precision instead (see "Shared headquarters addresses").

## Measured against GLEIF's registered successors

**Registered successions are not the tuning target** (decided 2026-11-28).
They do two jobs: they tag known successions out of the review list
(`declared: truth`), and they are a regression tripwire: if the share of
name-sharing registered successions caught ("Recall against registered
successors understates the sweeps") falls after a change, stop and look; it is
never tuned up. Tuning is by precision from hand review of undeclared pairs, as
with the chameleon sweep. The committed weights below were tuned before that
decision, against recall at 0.70 on registered successions; the tuning log
records how, and its rejected changes still stand.

Truth links are split by a hash of the predecessor's `LEI` (`split_half`,
`matching/declared.py`). Everything below was chosen on the `tune` half only;
the `report` half was measured once on the final configuration, after tuning
stopped, and once on the starting runs for comparison ("Report half").
GLEIF's record is incomplete (`complete_truth` false), so there is no
precision. In its place the tuning read the **truth share at 0.70 and above**:
the `truth` pairs over all `truth`, `explains` and `none` pairs in the
0.7-0.8, 0.8-0.9 and 0.9+ intervals of `pairs_in_band`.

Everything in this section and the next was measured on
`lei-absorption-pairs-2026.11.27-000003` and
`lei-reappearance-pairs-2026.11.27-000001`, the final configuration swept from
`entities-2026.11.26-000001`, and on the tuning log's earlier generations.
Re-swept on each reload since, every US band on both halves holds the same
links ("German sweeps", "Italian sweeps"); the aliases now point at the
re-sweeps listed under "Current pair indexes".

### Choosing `overlap_days`: kept at 180

The valley rule wants a gap between a reappearance spike near the shutdown and
the absorption mass years before it. Tune-half `SUCCESSOR_LEI` links with both
dates (520 of the half's 569; 49 successors have no `CREATION_DATE`), binned by
successor `CREATION_DATE` minus predecessor `SHUTDOWN_DATE`, from the
`gap_histogram` of `measure_declared_links.py --gaps fine` on
`lei-absorption-pairs-2026.11.26-000003` (the reappearance index prints the
same histogram, because it bins every link of the half). Each bin includes
both of its bounds, in whole days.

| Gap (days)     | Links | Per 30 days |
| -------------- | ----- | ----------- |
| before -3650   | 434   |             |
| -3650 to -1096 | 32    | 0.4         |
| -1095 to -366  | 12    | 0.5         |
| -365 to -181   | 7     | 1.1         |
| -180 to -91    | 5     | 1.7         |
| -90 to -61     | 2     | 2.0         |
| -60 to -31     | 4     | 4.0         |
| -30 to -8      | 11    | 14.3        |
| -7 to -1       | 2     | 8.6         |
| 0              | 4     |             |
| 1 to 6         | 0     | 0           |
| 7 to 365       | 0     | 0           |
| after 365      | 7     |             |

GLEIF has too few reappearance-shaped links to show a valley. 17 links (3.3% of 520) fall in the 30 days before the shutdown or on the day itself, a third of
the research sample's 10%, and only 4 are same-day, against FDIC's 651. 434
(83%) were registered more than ten years before the shutdown. From -3650 to
the shutdown the density rises to 14 links per 30 days in -30 to -8 (8.6 in
the last week), so there is no minimum between the spike and the mass to aim
at. 180 sits on that slope, with 5 links in the -180 to -91 bin on its
reappearance side and 7 in the -365 to -181 bin on the other, so `overlap_days` stays 180 in both configs and
`tests/test_succession_window_pairs.py` is unchanged.

### Where the absorption links are lost

Retrieval, not scoring, loses most absorption links, and no retrieval change
reached the 0.70 band. Of the 533 tune-half links in the absorption window, the
seeds match 198 at any depth and return 146 within the 500-candidate cap (154
within 1,000, 176 within 2,000, 188 within 5,000). The other 335 successors
share no phonetic name code and no exact headquarters address with their
predecessor at all, so no cap can reach them. What those 335 do share (a link
can share more than one):

| Evidence shared with the predecessor                        | Links |
| ----------------------------------------------------------- | ----- |
| any unstopped name word (`clean`), mostly stop-listed words | 265   |
| any headquarters street word (`HQ_LOCAL.tokens`)            | 93    |
| the same headquarters city                                  | 39    |
| a phonetic name code, but only across fields (see below)    | 22    |
| the same legal address (`LEGAL_LOCAL.clean`)                | 10    |
| the successor is the predecessor's parent                   | 4     |
| the successor shares a parent with the predecessor          | 4     |
| none of the above                                           | 48    |

Seeds that would reach some of them were replayed (next section) and moved
links into retrieval but none to 0.70 or above: an absorbed entity whose
successor shares only a generic word or a street name scores low on every
signal. The 22 cross-field links are successors that carry the predecessor's
name among their other names, which the scorer compares (`cross_field`) but the
seed does not query. Querying every name against every name field was replayed
too, by patching the seed in the replay only, and retrieved fewer links (400
not retrieved instead of 387 at the A1 weights), because the extra clauses
fill the cap. Funds and branches cost no truth retrieval: excluding them from
the candidates retrieves 139 links instead of 146 in absorption, because 9 of
the seed-matched successors are themselves funds, and 16 of 28 either way in
reappearance (at R3). So the candidate filter (plan Task 7) would not recover
anything.

38 retrieved truth links were cut by `max_pairs_per_predecessor` 10 before
tuning, 14 of them scoring 0.70 or above. All 14 belong to one issuer's
numbered trust series at one headquarters address, whose names differ only in
the series number: each ranks 87th to 124th among its predecessor's scored
candidates, tied at its own score with 17 to 133 others from the series. No per-predecessor limit up to 50 recovers them.

### Tuned configuration

| Setting                                                       | `lei-absorption`           | `lei-reappearance`                           |
| ------------------------------------------------------------- | -------------------------- | -------------------------------------------- |
| Weights: phonetic dm / bm / name-token / address              | 0.30 / 0.24 / 0.24 / 0.25  | 0.219 / 0.1314 / 0.1752 / 0.22               |
| `temporal`                                                    | none                       | 0.27, `max_gap_days` 365 (unchanged)         |
| Address `fuzzy_scale`                                         | 0.85 (was 0.7)             | 0.7 (unchanged)                              |
| Seeds                                                         | `name-phonetic`, `address` | `name-phonetic`, `address`, `hq-street-seed` |
| `max_candidates`                                              | 500 (unchanged)            | 1,000 (was 500)                              |
| `min_total_score`, `min_signals`, `max_pairs_per_predecessor` | 0.35, 2, 10 (unchanged)    | 0.35, 2, 10 (unchanged)                      |

Starting values were dm 0.3, bm 0.18, name-token 0.12, address 0.4 in
absorption, and those times 0.73 in reappearance. The weights are not
renormalized (they sum to 1.03 and 1.0156); the scorer divides by the summed
weight of the signals present, so the sum matters only where a band edge sits
on it. One does: in absorption, a pair whose names agree fully and whose
address does not now scores 0.78 / 1.03 = 0.757, inside the 0.70 band, where
the starting weights gave it 0.60. Part of the recall gained at 0.70 is pairs
crossing that edge.

**`hq-street-seed` is a seed, not a signal.** It is a second `address` signal
on `HQ_LOCAL` with `weight` 0.0 and `exact_subfield` `tokens`, so it retrieves
candidates sharing street words (`HQ_LOCAL.tokens`, the street without the
town) and changes no score: at weight 0 it adds nothing to a pair's total or
to the weight it is divided by, and it reads the same field as `address`, so
`min_signals` counts it as the same evidence. A seed on the fuzzy subfield is
not otherwise expressible: `address` seeds on its exact subfield only.
Removing it as an unused weight would quietly undo R3. Guarded by
`tests/test_gleif_configs.py`
(`test_hq_street_seed_retrieves_on_street_tokens_by_signal_type`), which
builds the real finder from the committed config and fails if the signal is
removed or seeding stops selecting by signal type. It does appear in each
pair's `signals` list and `signals_present` count.

### Tuning log (tune half)

Each run was compared by pair id with `scripts/compare_pair_ids.py` against the
run it changed, and measured with `measure_declared_links.py --half tune`. The
rule then (superseded as the tuning target, above): keep a change only if it
raises recall at 0.70 without lowering the truth share at 0.70 and above. Before each sweep, candidates were screened with
an exact replay of the sweep's own components over just the tune-half
predecessors that name a successor (it reproduced A0's and R0's
`recall_by_band` exactly), and weights with a rescoring of the stored signal
scores; only the best candidate was swept.

| Run | Change                            | Pair index                                 | Pairs   | Pair ids lost / gained | Recall at 0.70 | Truth share at 0.70+ | Kept       |
| --- | --------------------------------- | ------------------------------------------ | ------- | ---------------------- | -------------- | -------------------- | ---------- |
| A0  | starting weights (Task 6)         | `lei-absorption-pairs-2026.11.26-000003`   | 126,177 |                        | 0.0469 (25)    | 0.00372 (25 / 6,723) |            |
| A1  | `name-token` 0.12 to 0.24         | `lei-absorption-pairs-2026.11.26-000004`   | 124,390 | 14,115 / 12,328 vs A0  | 0.0507 (27)    | 0.00439 (27 / 6,154) | yes        |
| A2  | `address` 0.4 to 0.3              | `lei-absorption-pairs-2026.11.26-000005`   | 132,779 | 7,080 / 15,469 vs A1   | 0.0563 (30)    | 0.00516 (30 / 5,809) | yes        |
| A3  | `address` 0.3 to 0.25             | `lei-absorption-pairs-2026.11.27-000001`   | 134,368 | 4,849 / 6,438 vs A2    | 0.0619 (33)    | 0.00567 (33 / 5,821) | yes        |
| A4  | address `fuzzy_scale` 0.7 to 0.85 | `lei-absorption-pairs-2026.11.27-000002`   | 134,612 | 2,868 / 3,112 vs A3    | 0.0638 (34)    | 0.00573 (34 / 5,933) | yes        |
| A5  | `phonetic_bm` 0.18 to 0.24        | `lei-absorption-pairs-2026.11.27-000003`   | 134,746 | 6,819 / 6,953 vs A4    | 0.0657 (35)    | 0.00587 (35 / 5,961) | yes: final |
| R0  | starting weights (Task 6)         | `lei-reappearance-pairs-2026.11.26-000002` | 140,596 |                        | 0.107 (3)      | 0.00101 (3 / 2,959)  |            |
| R1  | `name-token` 0.0876 to 0.1752     | `lei-reappearance-pairs-2026.11.26-000003` | 139,517 | 15,554 / 14,475 vs R0  | 0.143 (4)      | 0.00292 (4 / 1,370)  | yes        |
| R2  | `address` 0.292 to 0.22           | `lei-reappearance-pairs-2026.11.26-000004` | 140,159 | 11,136 / 11,778 vs R1  | 0.179 (5)      | 0.00381 (5 / 1,311)  | yes        |
| R3  | `hq-street-seed` added            | `lei-reappearance-pairs-2026.11.26-000005` | 141,686 | 8,109 / 9,636 vs R2    | 0.214 (6)      | 0.00455 (6 / 1,320)  | yes        |
| R4  | `max_candidates` 500 to 1,000     | `lei-reappearance-pairs-2026.11.27-000001` | 141,923 | 11,075 / 11,312 vs R3  | 0.250 (7)      | 0.00528 (7 / 1,326)  | yes: final |

Recall at 0.70 counts links out of 533 (absorption) and 28 (reappearance), so
every reappearance step and the last two absorption steps (A4, A5) are one link
each; A1 added 2 and A2 and A3 added 3 each. Overall tune-half recall (every
emitted pair) went from 0.128 to 0.126 in absorption and from 0.393 to 0.464 in
reappearance.

**Changes replayed but not swept**, because the replay left recall at 0.70
where it was and the rule cannot keep such a change:

| Change                                                                                 | Replayed at          | Recall at 0.70 | Links not retrieved |
| -------------------------------------------------------------------------------------- | -------------------- | -------------- | ------------------- |
| `name-token` added to the seeds (part 1's R6)                                          | A0, A2, A4           | 25, 30, 34     | 387 to 365          |
| `hq-street-seed` in absorption                                                         | A0, A2, A4           | 25, 30, 34     | 387 to 372          |
| absorption `max_candidates` 1,000                                                      | A0, A2, A4           | 25, 30, 34     | 387 to 379          |
| absorption `max_pairs_per_predecessor` 20 / 50                                         | A0 (20, 50), A4 (20) | 25, 25, 34     | unchanged           |
| reappearance `name-token` seed, `max_candidates` 2,000, `max_pairs_per_predecessor` 20 | R4                   | 7, 7, 7        | 11 to 10, 11, 11    |

Recall at 0.70 is given as a link count; each equals the count of the measured
run it was replayed against. `min_total_score` was not tried: the floor is
below 0.70 and the per-predecessor cut keeps the highest-scoring pairs, so no
floor at or under 0.70 can change which pairs land there. A `LEGAL_LOCAL`
address signal was not built: only 19 of the 387 missed absorption links share
a legal address, and an `address` signal cannot carry an enforced
`max_shared_records` (hazard 20), so `test_legal_address_is_rarity_limited`
would refuse it.

**Why tuning stopped.** Absorption: after A5 every single-step weight
neighbour screened (`phonetic` down, `phonetic_bm` and `name-token` up,
`address` up and down, `fuzzy_scale` 0.8 and 1.0) lowered recall at 0.70 or
the truth share, and every retrieval change
had left recall at 0.70 unchanged at three different weightings. Reappearance:
after R4 every weight neighbour screened (`name-token` up, `address` down,
`temporal` up and down, `fuzzy_scale` 0.85) left recall at 0.70 at 7 links or
lowered it, and the three retrieval changes replayed left recall unchanged. No
candidate remained that could be kept, so no further sweep was spent.

### Tuned full sweeps

As for FDIC, `truth_links` counts every successor a searched predecessor
names, in both sweeps, and each sweep can retrieve only those inside its own
window, so these are not recall figures.

| Step               | Wall time   | Pairs   | `truth_links` | `truth_retrieved` | `truth_emitted` | Truncated candidate sets | Errors |
| ------------------ | ----------- | ------- | ------------- | ----------------- | --------------- | ------------------------ | ------ |
| `lei-reappearance` | 76 min 29 s | 141,923 | 1,119         | 36                | 27              | 13,504                   | 0      |
| `lei-absorption`   | 37 min 15 s | 134,746 | 1,119         | 289               | 130             | 13,895                   | 0      |

Doubling the reappearance cap doubled its time (14.0 million candidates
examined, against 7.1 million at R3) and made the cap bind on 13,504
predecessors, against 14,070 at R3 and 10,046 before `hq-street-seed`, which
adds candidates to almost every search. Funds and branches are 8.3% of the final
absorption pairs (11,239) and 11.3% of reappearance's (16,050), about the
starting runs' 8.7% and 11.4%.

### Report half

Measured once on 2026-11-27, after tuning stopped, on the final pair indexes.
No setting changed after it. `lei-absorption`:

```bash
.venv/bin/python scripts/measure_declared_links.py --project GLEIF-Entities \
  --step lei-absorption --index lei-absorption-pairs-2026.11.27-000003 \
  --half report
```

```json
{
  "half": "report",
  "pair_index": "lei-absorption-pairs-2026.11.27-000003",
  "denominator": 521,
  "exclusions": {
    "target_missing_from_index": 0,
    "target_outside_window": 29,
    "target_undated": 0,
    "predecessor_undated": 1,
    "predecessor_not_searched": 0
  },
  "recall": 0.12092130518234165,
  "recall_by_band": {
    "0.35": 0.12092130518234165,
    "0.5": 0.10940499040307101,
    "0.6": 0.08253358925143954,
    "0.7": 0.05950095969289827,
    "0.8": 0.030710172744721688,
    "0.9": 0.02111324376199616
  },
  "misses": {
    "not_retrieved": 378,
    "retrieved_not_emitted": 80
  },
  "explains_by_band": {
    "0.35": 266,
    "0.5": 256,
    "0.6": 220,
    "0.7": 172,
    "0.8": 81,
    "0.9": 13
  },
  "undated": {
    "target_links_measured": 52,
    "target_links_excluded": 1,
    "pairs_by_band": {
      "0.35": 17403,
      "0.5": 10529,
      "0.6": 5507,
      "0.7": 2998,
      "0.8": 1921,
      "0.9": 191
    }
  },
  "pairs_in_band": {
    "0.35-0.5": {
      "truth": 6,
      "explains": 10,
      "none": 31774,
      "none_undated": 6868
    },
    "0.5-0.6": {
      "truth": 14,
      "explains": 36,
      "none": 21223,
      "none_undated": 5013
    },
    "0.6-0.7": {
      "truth": 12,
      "explains": 48,
      "none": 8035,
      "none_undated": 2496
    },
    "0.7-0.8": {
      "truth": 15,
      "explains": 91,
      "none": 2701,
      "none_undated": 1007
    },
    "0.8-0.9": {
      "truth": 5,
      "explains": 68,
      "none": 2438,
      "none_undated": 1676
    },
    "0.9+": {
      "truth": 11,
      "explains": 13,
      "none": 408,
      "none_undated": 180
    }
  }
}
```

`lei-reappearance`, the same command with `--step lei-reappearance --index
lei-reappearance-pairs-2026.11.27-000001`:

```json
{
  "half": "report",
  "pair_index": "lei-reappearance-pairs-2026.11.27-000001",
  "denominator": 25,
  "exclusions": {
    "target_missing_from_index": 0,
    "target_outside_window": 472,
    "target_undated": 53,
    "predecessor_undated": 1,
    "predecessor_not_searched": 0
  },
  "recall": 0.56,
  "recall_by_band": {
    "0.35": 0.56,
    "0.5": 0.52,
    "0.6": 0.4,
    "0.7": 0.24,
    "0.8": 0.16,
    "0.9": 0.04
  },
  "misses": {
    "not_retrieved": 6,
    "retrieved_not_emitted": 5
  },
  "explains_by_band": {
    "0.35": 4,
    "0.5": 4,
    "0.6": 2,
    "0.7": 1,
    "0.8": 1,
    "0.9": 0
  },
  "undated": {
    "target_links_measured": 0,
    "target_links_excluded": 53,
    "pairs_by_band": {
      "0.35": 0,
      "0.5": 0,
      "0.6": 0,
      "0.7": 0,
      "0.8": 0,
      "0.9": 0
    }
  },
  "pairs_in_band": {
    "0.35-0.5": {
      "truth": 1,
      "explains": 0,
      "none": 28725,
      "none_undated": 0
    },
    "0.5-0.6": {
      "truth": 3,
      "explains": 2,
      "none": 34396,
      "none_undated": 0
    },
    "0.6-0.7": {
      "truth": 4,
      "explains": 1,
      "none": 6235,
      "none_undated": 0
    },
    "0.7-0.8": {
      "truth": 2,
      "explains": 0,
      "none": 990,
      "none_undated": 0
    },
    "0.8-0.9": {
      "truth": 3,
      "explains": 1,
      "none": 420,
      "none_undated": 0
    },
    "0.9+": {
      "truth": 1,
      "explains": 0,
      "none": 34,
      "none_undated": 0
    }
  }
}
```

**Absorption: 63 of 521 links at any score (0.121), 31 of 521 at 0.70 and
above (0.0595).** The report half's predecessors name 551 successor links. The
denominator keeps 521, including 52 whose successor has no `CREATION_DATE`
(`undated.target_links_measured`), because the absorption sweep keeps undated
candidates. It excludes 29 whose successor the window refuses
(`target_outside_window`: registered fewer than 181 days before the shutdown,
or after it, or ended before it) and 1 whose predecessor has no
`SHUTDOWN_DATE` (`predecessor_undated`). Of the 458 misses, 378 were never
retrieved and 80 were retrieved but not emitted.

**Reappearance: 14 of 25 links at any score, 6 of 25 at 0.70 and above.** The
denominator keeps 25 of the same 551. It excludes 472 outside the window
(mostly the absorption-shaped links registered long before the shutdown), 53
whose successor has no `CREATION_DATE` (`target_undated`; this sweep excludes
undated candidates) and the same undated predecessor. Of the 11 misses, 6 were
never retrieved and 5 were retrieved but not emitted.

There is no precision figure in either output, because `complete_truth` is
false: an undeclared pair may be a succession GLEIF never recorded, so counting
it as a false match would understate precision. The bands below stand in for it.

**Before and after tuning, on both halves.** To see how much of the tuning
gain carried over, the starting runs' pair indexes (A0 and R0 of the tuning
log) were measured on the report half as well, read-only, on 2026-11-27. The
script re-runs the candidate search under the committed configuration, and
re-measuring the tune half that way reproduces A0's and R0's recall and truth
share exactly, so the committed retrieval does not move these baselines. The
tune-half figures are runs A0, A5, R0 and R4 of the tuning log.

| Step               | Half   | Links | Recall at 0.70, before | after       | Gain | Recall, any score | Truth share at 0.70+     |
| ------------------ | ------ | ----- | ---------------------- | ----------- | ---- | ----------------- | ------------------------ |
| `lei-absorption`   | tune   | 533   | 25 (0.0469)            | 35 (0.0657) | +10  | 68 to 67          | 25 / 6,723 to 35 / 5,961 |
| `lei-absorption`   | report | 521   | 24 (0.0461)            | 31 (0.0595) | +7   | 65 to 63          | 24 / 6,630 to 31 / 5,750 |
| `lei-reappearance` | tune   | 28    | 3                      | 7           | +4   | 11 to 13          | 3 / 2,959 to 7 / 1,326   |
| `lei-reappearance` | report | 25    | 6                      | 6           | 0    | 9 to 14           | 6 / 3,080 to 6 / 1,451   |

**Absorption kept 7 of its 10 links**, and the truth share at 0.70 and above
rose on the report half as on the tune half. **Reappearance kept none of its 4
links at 0.70**: at these counts one link is 4% of the denominator, so the
tune gain is within what one half can differ from the other. What carried over
is below the 0.70 line and in the share's denominator: report recall at any
score rose from 9 to 14 links, and the pairs at 0.70 and above that are not
truth fell by more than half (3,074 to 1,445).

## Undeclared successions by band

Without precision, each score interval is reported with its count of
undeclared (`none`) pairs, its share of truth, and a hand-read sample. The
samples were drawn on 2026-11-27 from the report half of each final pair index
and read locally:

```bash
.venv/bin/python scripts/sample_declared_bands.py --project GLEIF-Entities \
  --step lei-absorption --index lei-absorption-pairs-2026.11.27-000003 \
  --per-band 15 --seed 42 --declared none --half report \
  --out GLEIF-Entities/data/review/lei-absorption-report.jsonl
.venv/bin/python scripts/sample_declared_bands.py \
  --count GLEIF-Entities/data/review/lei-absorption-report.jsonl
```

and the same for `lei-reappearance`. The review files carry the paired
entities' real names, so they stay under `data/review/`, which git ignores.
Each row was given one verdict:

- `real`: the candidate carries on the same business. The signs are the same
  or a clearly renamed name, the same headquarters town, and dates consistent
  with a takeover.
- `explained-missed`: a parent, sibling or affiliate the `explains` rules did
  not catch, because GLEIF records no relationship between the two.
- `look-alike`: anything else.

In the tables, **undeclared pairs** is an interval's `none` less its
`none_undated`, the dated pairs its sample is drawn from; the undated row is
the sum of `none_undated` over every interval. **Truth share** is the
interval's `truth` over its `truth`, `explains` and `none` pairs, undated
candidates included, as `pairs_in_band` counts them. The undated row's share
is its truth pairs over every undated pair at 0.35 and above
(`undated.pairs_by_band`); its 6 truth pairs were counted from the pair index
with the sampler's own half split, since the measurement does not split
undated pairs by tag. Its whole-index count, of which the 6 are the report
half, is a `_count` on `lei-absorption-pairs-2026.11.27-000003` filtered on
`declared: truth` with no `successor.add_date` (12).

**`lei-absorption`**, report half:

| Interval | Undeclared pairs | Truth share  | Sample | `real` | `explained-missed` | `look-alike` |
| -------- | ---------------- | ------------ | ------ | ------ | ------------------ | ------------ |
| 0.35-0.5 | 24,906           | 6 of 31,790  | 15     | 0      | 0                  | 15           |
| 0.5-0.6  | 16,210           | 14 of 21,273 | 15     | 0      | 2                  | 13           |
| 0.6-0.7  | 5,539            | 12 of 8,095  | 15     | 0      | 3                  | 12           |
| 0.7-0.8  | 1,694            | 15 of 2,807  | 15     | 0      | 8                  | 7            |
| 0.8-0.9  | 762              | 5 of 2,511   | 15     | 0      | 15                 | 0            |
| 0.9+     | 228              | 11 of 432    | 15     | 2      | 12                 | 1            |
| undated  | 17,240           | 6 of 17,403  | 15     | 0      | 8                  | 7            |

The 0.9+ row's 15-row verdicts are superseded by the 60-row sample under "How
many undeclared successions, and at what reading cost".

**`lei-reappearance`**, report half. The sweep excludes undated candidates, so
it has no undated band:

| Interval | Undeclared pairs | Truth share | Sample | `real` | `explained-missed` | `look-alike` |
| -------- | ---------------- | ----------- | ------ | ------ | ------------------ | ------------ |
| 0.35-0.5 | 28,725           | 1 of 28,726 | 15     | 0      | 0                  | 15           |
| 0.5-0.6  | 34,396           | 3 of 34,401 | 15     | 0      | 0                  | 15           |
| 0.6-0.7  | 6,235            | 4 of 6,240  | 15     | 0      | 0                  | 15           |
| 0.7-0.8  | 990              | 2 of 992    | 15     | 0      | 5                  | 10           |
| 0.8-0.9  | 420              | 3 of 424    | 15     | 0      | 14                 | 1            |
| 0.9+     | 34               | 1 of 35     | 15     | 5      | 9                  | 1            |

**Judgement calls.** 19 of the 195 rows (13 absorption, 6 reappearance) were not
clear from the record, and none of them went to `real`. In 9 it was unclear
whether the two entities were related at all (a shared sponsor-like word,
neighbouring street numbers, the same town), and each was marked `look-alike`.
The other 10 were plainly related and the doubt was only which kind, so each was
marked `explained-missed`, which says they are related without claiming a
succession: 4 pairs whose successor is another registration of the predecessor's
name (under "Patterns in the sample"), among them the one reappearance pair with
the same name stem under another legal form, registered the day the predecessor
closed, in another town; a company named after the predecessor in its town, the
same name registered abroad, and funds paired with a sibling fund of their
family. Read as `real` instead, those 10 would raise `real` by up to 7 in
absorption and 3 in reappearance.

### Where to start reviewing

**Reappearance: 0.9 and above.** It is the only interval with a `real` row: 5
of 15, against none in the 75 rows below it. The 0.8-0.9 interval is related
pairs GLEIF did not link (14 of 15), not successions, and below 0.70 every row
read is a look-alike (45 of 45, 42 of them a candidate registered outside the
US near the shutdown date). The report half holds **34 undeclared pairs at or
above 0.90**; the whole pair index holds 68 (a `_count` on
`lei-reappearance-pairs-2026.11.27-000001` filtered on `declared: none` and
`total_score` at least 0.9).

**Absorption: 0.95 and above, dated successors only,** in every country
(under "Three-country evaluation"). In the US sample no row below 0.90 is
`real`, and every row read in 0.8-0.9 is a relationship GLEIF does not record
(15 of 15): worth reading for Level 2 gaps, not for successions.

**The high-scoring undated pairs are unreviewed and kept out of that set.** The
report half holds 1,856 undeclared pairs at or above 0.80 with an undated
successor, 180 of them at 0.90 or above (whole index 3,719 and 352: the same
`_count` with no `successor.add_date`, at 0.8 and 0.9). The undated sample was
drawn across every score, and only 1 of its 15 rows scores 0.80 or more, so its
verdicts (none `real`) say nothing about these pairs.

These are pairs, not successions: a predecessor can contribute up to 10
(`max_pairs_per_predecessor`).

### Patterns in the sample

Placeholders stand for the entities, and the numbers inside them are invented.
Absorption's `real` rows are described from the larger samples under "How many
undeclared successions, and at what reading cost".

- **Legal-form change, reappearance (3 `real`).**
  `<ENTITY-A>, Inc. -> <ENTITY-A>, LLC` (or `Corp.` to `LLC`), same
  headquarters town, the successor registered 2 to 13 days before the
  shutdown.
- **Identical name, reappearance (2 `real`).** `<ENTITY-B> -> <ENTITY-B>`,
  same name, form and town, registered 7 and 9 days before the shutdown. These
  read as much like one entity registered twice, the older LEI lapsing, as like
  a succession.
- **Another registration of the same name (4 `explained-missed`, all judgement
  calls).** In reappearance, `<ENTITY-C> LLC -> <ENTITY-C> LP`: the same name
  stem under another legal form, registered the day the predecessor closed, in
  another town. In absorption, two pairs with the same name stem under another
  legal form in the same town, the successor registered 7 and 19 years before
  the shutdown, and `<TRUST> - <FUND-E> -> <FUND-E>`, a fund's series
  registration closing while the fund's own registration, in the same city,
  carries on. Each may be a succession, but an older or same-day registration
  under the same name reads as readily as an affiliate.
- **Numbered siblings (`explained-missed`).**
  `<SPONSOR> FUND 2-C -> <SPONSOR> FUND 2-A` and
  `<SPONSOR> TRUST 4 -> <SPONSOR> TRUST 7`: vehicles of one sponsor at one
  headquarters whose names differ only in a number or letter. 18 of the 27
  related absorption rows at 0.80 and above are this shape, 5 of them from one
  sponsor's series. In reappearance, 9 of the 14 related rows in 0.8-0.9 are
  one issuer's numbered trust series, all closed on one day and each paired
  with a series registered on one day 41 days before.
- **Companies named after the predecessor (`explained-missed`).**
  `<ENTITY-F> -> <ENTITY-F> GROUP`,
  `<ENTITY-G> FUND -> <ENTITY-G> FUND HOLDINGS`, or a property vehicle paired
  with its sponsor's company of the same name, in the same town: 5 of the
  related absorption rows at 0.80 and above. Of the other 4 of the 27, 2 are
  different products of one sponsor and 2 are the same-stem judgement calls
  above. GLEIF records no parent between any of them.
- **Look-alikes.** In absorption, a common word (`Bank`, `Capital`,
  `Financial`, `Villa`) shared with an entity in another town, 18 of the 40
  below 0.70 registered outside the US. In reappearance, a candidate registered
  anywhere in the world within days of the shutdown.

## German sweeps

The US population is 14,468 of the register's 212,502 inactive records left
after the same exclusions, and 1,120 of the 22,746 that name a successor. The
question was what widening the population beyond the US buys, measured on one
country before deciding on the rest. Successions naming a successor, by legal
country, on 2026-11-27:

| Country | Population | Naming a successor |
| ------- | ---------- | ------------------ |
| NL      | 23,336     | 1,533              |
| GB      | 20,131     | 68                 |
| IT      | 19,859     | 5,254              |
| US      | 14,468     | 1,120              |
| FR      | 14,177     | 172                |
| DE      | 13,184     | 2,905              |
| SE      | 12,646     | 1,174              |

**Germany was chosen** for its successions per predecessor (2,905 of 13,184,
2.6 times the US count from a smaller population), because its names and
streets differ from US ones in ways the analyzers could be checked against,
and because its population is close to the US one in size, so runtimes
compare directly. Italy, with more successions, followed ("Italian sweeps").

`lei-reappearance-de` and `lei-absorption-de` are the US sweeps with the
population's `LEGAL_COUNTRY` set to `DE`. Nothing was tuned for Germany:
`tests/test_gleif_configs.py`
(`test_country_sweep_is_the_us_sweep_with_another_country`) fails if anything
but the country differs, so the comparison below is between two countries, not
two configurations. Their pair indexes are `lei-*-de-pairs-*`.

### What the analyzers missed

**Legal forms and fillers.** German forms below 1% worldwide were not on the
stop list: 33 words, `mbh` (8.08% of the population) and `und` (5.29%) first.
They are listed, with the rule for adding them, under "German stop words".

**Street suffixes.** A German street name carries its suffix inside the word,
spelled `Straße`, `Strasse` or `Str.`. `icu_folding` turns `ß` into `ss`, so
`Hauptstraße` and `Hauptstrasse` already compared equal, but
`Hauptstr. 5` did not, and the US suffix rules only see a standalone `st` or
`str`. Of the 218,112 German records with an `HQ_LOCAL`, a wildcard count on
the keyword finds 76,358 containing `straße`, 50,299 `str.` and 8,395
`strasse`. Counted on the registered successions of the German population
(read-only, folding case and accents the way the `clean` subfield does):

| Population | Links with both streets | Identical street | Identical only after folding the suffix | Same city |
| ---------- | ----------------------- | ---------------- | --------------------------------------- | --------- |
| DE         | 2,527                   | 798              | 190                                     | 1,384     |
| US         | 1,086                   | 121              | none                                    | 284       |

`german_street_fold`, a `pattern_replace` of `strasse\b` with `str` placed
after `punct_white`, now folds all three spellings in `street_clean`,
`street_tokens` and `street_local_tokens`, so the address signal can match
those 190 links exactly. A standalone `Straße` becomes `str`, which the
existing synonym rule maps to `street`; US streets are unchanged.
`tests/test_gleif_analysis.py` pins both against the real analyzers.

**Shared addresses are not a German problem.** Counted on `HQ_LOCAL.keyword`
of German records, unfolded, as "Shared headquarters addresses" does for the
US: one headquarters value is on 300 records or more (686 records), against
42 values in the US. On legal addresses, 12 values reach 300 and the most
shared is on 816. No limit was set, for the same reason as in the US: none
would take effect.

### Before and after the additions

The baseline sweeps ran on `entities-2026.11.26-000001` with the US analyzers
(pair indexes `lei-*-de-pairs-2026.11.27-000001`). The stop words and street
fold need a reload, since analysis is one setting for the whole index: the
`entities` step then took `entities-2026.11.27-000001` (184 s, 3,508,047
documents) and moved `entities-000001` to it. `measure_declared_links.py`
refuses a pair index swept from a superseded source, so all four sweeps were
re-run on it (`-000002` for both German sweeps and US reappearance, `-000004` for US
absorption) and measured on both halves. The two changes went in together,
so their effects are not separated below.

| Run                           | Wall time   | Pairs   | `truth_links` | `truth_retrieved` | `truth_emitted` | Truncated candidate sets | Errors |
| ----------------------------- | ----------- | ------- | ------------- | ----------------- | --------------- | ------------------------ | ------ |
| `lei-absorption-de`, before   | 40 min 37 s | 109,971 | 2,895         | 1,472             | 783             | 12,742                   | 0      |
| `lei-absorption-de`, after    | 32 min 38 s | 105,937 | 2,895         | 1,422             | 856             | 12,307                   | 0      |
| `lei-reappearance-de`, before | 70 min 1 s  | 129,961 | 2,895         | 103               | 75              | 11,521                   | 0      |
| `lei-reappearance-de`, after  | 53 min 22 s | 127,893 | 2,895         | 103               | 81              | 10,854                   | 0      |
| `lei-absorption`, after       | 30 min 56 s | 134,918 | 1,119         | 289               | 130             | 13,891                   | 0      |
| `lei-reappearance`, after     | 63 min 3 s  | 141,942 | 1,119         | 36                | 27              | 13,475                   | 0      |

24 German predecessors have no `SHUTDOWN_DATE` and were skipped. The US runs'
times fell by 17% with the same candidates examined (7.1 and 14.0 million), so
the faster German re-runs are mostly the cluster, not the additions.

**Recall, links by lowest score** (the counts behind `recall_by_band`):

| Sweep, half                   | Links | Stage  | 0.35 | 0.50 | 0.60 | 0.70 | 0.80 | 0.90 | Not retrieved | Retrieved, not emitted | Truth at 0.70+ |
| ----------------------------- | ----- | ------ | ---- | ---- | ---- | ---- | ---- | ---- | ------------- | ---------------------- | -------------- |
| `lei-absorption-de`, tune     | 1,422 | before | 410  | 348  | 253  | 180  | 101  | 49   | 652           | 360                    | 180 / 6,196    |
|                               |       | after  | 446  | 375  | 279  | 206  | 128  | 67   | 676           | 300                    | 206 / 4,535    |
| `lei-absorption-de`, report   | 1,317 | before | 373  | 322  | 238  | 161  | 88   | 46   | 615           | 329                    | 161 / 6,335    |
|                               |       | after  | 410  | 349  | 269  | 193  | 108  | 58   | 641           | 266                    | 193 / 4,540    |
| `lei-reappearance-de`, tune   | 66    | before | 39   | 37   | 28   | 20   | 9    | 5    | 12            | 15                     | 20 / 1,944     |
|                               |       | after  | 42   | 40   | 33   | 21   | 11   | 5    | 11            | 13                     | 21 / 937       |
| `lei-reappearance-de`, report | 58    | before | 36   | 33   | 27   | 20   | 11   | 2    | 9             | 13                     | 20 / 2,119     |
|                               |       | after  | 39   | 35   | 26   | 21   | 14   | 5    | 10            | 9                      | 21 / 1,016     |
| `lei-absorption`, report      | 521   | before | 63   | 57   | 43   | 31   | 16   | 11   | 378           | 80                     | 31 / 5,750     |
|                               |       | after  | 63   | 57   | 43   | 31   | 16   | 11   | 378           | 80                     | 31 / 5,793     |
| `lei-reappearance`, report    | 25    | before | 14   | 13   | 10   | 6    | 4    | 1    | 6             | 5                      | 6 / 1,451      |
|                               |       | after  | 14   | 13   | 10   | 6    | 4    | 1    | 6             | 5                      | 6 / 1,515      |

"Truth at 0.70+" is truth pairs over all pairs at 0.70 and above, undated
candidates included. The German denominators keep 190 report-half absorption
links whose successor has no `CREATION_DATE`, as the US one keeps 52.

**The additions cost the US nothing.** Every US band, on both halves of both
sweeps, holds the same links as before, and the miss split is identical (the
tune half too: 67 / 62 / 47 / 35 / 16 / 6 of 533 in absorption, 13 / 11 / 10 /
7 / 5 / 0 of 28 in reappearance). The US pairs at 0.70 and above rose a little
(5,750 to 5,793 and 1,451 to 1,515 on the report half), most likely because
the 230 US names carrying a new stop word now compare on fewer words.

**They help Germany.** On the report half, absorption at 0.70 went from 161 to
193 links (12.2% to 14.7%) and at 0.90 from 46 to 58, while its pairs at 0.70
and above fell from 6,335 to 4,540, so the truth share there rose from 2.5% to
4.3%. Reappearance moved by one link at 0.70 (20 to 21 of 58) and three at
0.90 (2 to 5), and its pairs at 0.70 and above halved. The tune half moved the
same way. Not every link gained: 26 more report-half absorption links went
unretrieved (615 to 641), while 63 fewer were retrieved and dropped (329 to
266). The lost ones were not traced. A stopped word is also gone from the name
seed's query, so a successor that shared only a legal form and a few other
words with its predecessor can fall outside the candidate set.

**Germany against the US.** With nothing tuned for it, the German sweeps find
far more registered successions than the US ones: at 0.70, 193 of 1,317
report-half absorption links (14.7%, against 31 of 521, 6.0%) and 21 of 58 in
reappearance (36%, against 6 of 25). The street counts above suggest why: a
German successor shares its predecessor's headquarters street exactly in 32%
of links (798 of 2,527) and its city in 55%, against 11% and 26% in the US, so
more German successions look like the same business at the same address,
which is what the signals score.

### Worldwide: recommended country by country, not in one sweep

**The yield is there.** Germany alone gave six times the US sweeps' links at
0.70 (214 report-half links in the two German sweeps, against 37), and five
countries (IT, DE, ES, NL, SE) hold 12,761 of the register's 22,746
successions.

**One worldwide sweep is not worth its runtime.** Per predecessor, absorption
took 0.13 to 0.19 s and reappearance 0.24 to 0.32 s across these runs, so the
212,502-record worldwide population would take about 8 to 11 hours for
absorption and 14 to 19 for reappearance, a day of cluster time per pass. Every
analyzer change needs a reload and that pass again, and the 1% stop-list rule
cannot be applied to one worldwide population: a country's legal forms are
under 1% of it (that is how `mbh` was missed).

**Per-country steps compose.** The German additions left every US figure
unchanged, so a country's stop words and street rules can be added on their
own and checked against the countries already measured. The recommendation is
one `-xx` step per country, in order of successions, each with its stop-list
check from "German stop words" and its own street-spelling count before its
first sweep. Italy, the next by successions, is under "Italian sweeps".

## Italian sweeps

Italy has the most registered successions of any country: 5,254 among 19,859
predecessors, 26% of them against 22% in Germany and 8% in the US.
`lei-reappearance-it` and `lei-absorption-it` are the US sweeps with the
population's `LEGAL_COUNTRY` set to `IT`, pinned by the same test as the German
ones, so nothing was tuned for Italy.

### What the analyzers missed

**Legal forms and a status word.** 25 words, listed under "Italian stop
words". The one that mattered is `in liquidazione`, on 21% of the population's
names and not on their successors'.

**Streets need no rule.** Italian streets are written out: of the 246,306
Italian records with an `HQ_LOCAL`, 184,987 begin with `via`, and the
abbreviations an Italian fold would handle are rare (`v.le` 31, `p.zza` or
`p.za` 99, `c.so` 50, `loc.` 597). On the 5,216 registered successions with
both streets, 1,376 match exactly (26%) and a candidate fold of those
abbreviations, the house-number `n.` and the address `snc` (_senza numero
civico_) would add 4. 2,609 share a city (50%). No street rule was added.

**Shared addresses are not an Italian problem.** Two headquarters values are on
300 records or more (875 records, the most shared on 512), and three legal
addresses (1,195 records).

### Before and after the stop words

The baselines ran on `entities-2026.11.27-000001`, side by side, so their wall
times overlap. The stop words then needed a reload: `entities` took
`entities-2026.11.27-000002` (178 s, 3,508,047 documents). Every sweep was
re-run on it, the US and German ones included, to check that the Italian words
cost them nothing.

| Run                           | Wall time    | Pairs   | `truth_links` | `truth_retrieved` | `truth_emitted` | Truncated candidate sets | Errors |
| ----------------------------- | ------------ | ------- | ------------- | ----------------- | --------------- | ------------------------ | ------ |
| `lei-absorption-it`, before   | 48 min 33 s  | 183,922 | 5,254         | 1,759             | 922             | 19,172                   | 0      |
| `lei-absorption-it`, after    | 50 min 57 s  | 175,949 | 5,254         | 1,730             | 917             | 18,496                   | 0      |
| `lei-reappearance-it`, before | 93 min 40 s  | 196,963 | 5,254         | 45                | 27              | 19,201                   | 0      |
| `lei-reappearance-it`, after  | 103 min 17 s | 194,452 | 5,254         | 44                | 30              | 18,771                   | 0      |

Three Italian predecessors have no `SHUTDOWN_DATE` and were skipped. Each run
shared the cluster with another sweep. Per predecessor that is 0.15 s for
absorption and 0.28 to 0.31 s for reappearance, inside the German and US range.

**Recall, links by lowest score:**

| Sweep, half                   | Links | Stage  | 0.35 | 0.50 | 0.60 | 0.70 | 0.80 | 0.90 | Not retrieved | Retrieved, not emitted | Truth at 0.70+ |
| ----------------------------- | ----- | ------ | ---- | ---- | ---- | ---- | ---- | ---- | ------------- | ---------------------- | -------------- |
| `lei-absorption-it`, tune     | 2,588 | before | 448  | 394  | 274  | 159  | 78   | 39   | 1,717         | 423                    | 159 / 4,269    |
|                               |       | after  | 447  | 389  | 285  | 182  | 84   | 41   | 1,735         | 406                    | 182 / 4,380    |
| `lei-absorption-it`, report   | 2,598 | before | 474  | 418  | 297  | 188  | 94   | 45   | 1,710         | 414                    | 188 / 4,016    |
|                               |       | after  | 470  | 406  | 305  | 202  | 109  | 48   | 1,721         | 407                    | 202 / 4,186    |
| `lei-reappearance-it`, tune   | 36    | before | 17   | 13   | 10   | 4    | 2    | 1    | 10            | 9                      | 4 / 2,881      |
|                               |       | after  | 17   | 12   | 9    | 5    | 2    | 1    | 11            | 8                      | 5 / 1,567      |
| `lei-reappearance-it`, report | 23    | before | 10   | 10   | 7    | 4    | 2    | 0    | 4             | 9                      | 4 / 2,982      |
|                               |       | after  | 13   | 10   | 5    | 5    | 2    | 1    | 4             | 6                      | 5 / 1,545      |

**The stop words help a little.** Report-half absorption at 0.70 went from 188
to 202 links (7.2% to 7.8%) and at 0.80 from 94 to 109; the tune half moved the
same way. Reappearance's pairs at 0.70 and above halved, as Germany's did,
while its handful of links barely moved.

**They cost the US and Germany almost nothing.** Every US band holds the same
links on both halves of both sweeps; one US report-half absorption link moved
from retrieved-not-emitted to not retrieved. German reappearance is identical
on both halves. German absorption's bands moved by at most two links (report
half 410 / 349 / 269 / 193 / 108 / 58 became 411 / 349 / 269 / 193 / 108 / 58),
measured on `lei-absorption-de-pairs-2026.11.28-000002`.

**Reappearance cannot work in Italy.** Only 59 of Italy's 5,254 successors were
registered inside reappearance's window, after the shutdown; 4,709 were
registered more than 180 days before it, and 484 have no `CREATION_DATE`. The
same count is 53 of 1,120 in the US and 124 of 2,905 in Germany. In this
register a successor almost always exists before its predecessor closes.

**Most of Italy's links are never retrieved, and no retrieval change would
find them.** 1,721 of 2,598 report-half absorption links (66%) never reach the
candidate set, against 49% in Germany and 73% in the US. In a seeded sample
of 100 never-retrieved tune-half links per country (seed 42, read locally):

| Never-retrieved sample                                    | US  | IT  |
| --------------------------------------------------------- | --- | --- |
| Seed query never matches the successor                    | 91  | 90  |
| Seed query matches, but the 1,000-candidate cap cuts it   | 9   | 10  |
| No legal-name word in common, once stop words are removed | 93  | 99  |
| Different headquarters street                             | 98  | 93  |

Read row by row they are acquisitions: a closed company merged into an
unrelated, differently named buyer, often registered decades earlier. That is
a registered succession, but not the kind these sweeps look for, a business
continuing under a near-identical identity, so the recall figures understate
the sweeps on the cases they target. Raising `max_candidates` could recover
at most the tenth the cap cuts.

### Current pair indexes

The pair indexes the figures above are read from, all swept from
`entities-2026.11.27-000002`:
`lei-absorption-it-pairs-2026.11.28-000001`,
`lei-reappearance-it-pairs-2026.11.28-000001`,
`lei-absorption-de-pairs-2026.11.28-000002`,
`lei-reappearance-de-pairs-2026.11.28-000001`,
`lei-absorption-pairs-2026.11.28-000001` and
`lei-reappearance-pairs-2026.11.28-000001`.

Country pair indexes swept before 2026-11-28 were mapped dynamically (hazard
22); the correctly mapped re-runs match them key for key on both halves, so
the German figures under "German sweeps" stand.

Those figures predate the 2026-12-13 sweeps, run on
`entities-2026.12.13-000001` after legal forms stopped counting ("Legal forms
in both name signals"). Scores rose where two names differ only in their legal
form, so the top intervals hold more pairs than the figures above say; the
0.95 interval was read again ("Re-read after legal forms stopped counting").

The aliases point at the 2026-12-14 re-sweeps,
`lei-*-pairs-2026.12.14-000001`. They hold the same pairs as the 2026-12-13
sweeps, with the same tags and scores, and add labels ("Labels for related
names").

### Three countries: the truth share differs

A score does not mean the same thing in each country. Truth share is truth
pairs over all pairs in the interval, report half, absorption:

| Interval  | US    | DE     | IT     | Undeclared pairs (US / DE / IT) |
| --------- | ----- | ------ | ------ | ------------------------------- |
| 0.70–0.80 | 0.53% | 2.88%  | 2.47%  | 2,705 / 2,793 / 3,620           |
| 0.80–0.90 | 0.20% | 4.24%  | 20.96% | 2,446 / 1,098 / 216             |
| 0.90+     | 2.33% | 14.57% | 38.40% | 448 / 329 / 66                  |

At 0.90 an Italian pair is a registered succession 16 times as often as a US
one. Some of that is the denominator: Italy registers 26% of its closures with
a successor, the US 8%, so more real successions there are declared and fewer
are left among the undeclared pairs. Whether the undeclared pairs are real is
answered under "Three-country evaluation": at 0.95 and above, about half of
them are, in all three countries alike.

**The worldwide recommendation stands, country by country.** Italy needed 25
stop words and no street rule, the additions cost the other two countries
nothing, and its sweeps took about as long per predecessor. What Italy changes
is which sweep to run: absorption carries every country's yield, and
reappearance, the slower of the two, adds 5 report-half links at 0.70 in Italy
and 21 in Germany.

## Three-country evaluation

The question is whether these sweeps find **undeclared successions**, a closed
entity carried on by another that GLEIF never links to it, well enough to be
worth running, now that the US, Germany and Italy are measured. Measured
2026-11-28 on absorption's report half, from the pair indexes under "Current
pair indexes".

### Recall against registered successors understates the sweeps

Most registered successions are not what the sweeps look for. A link was
counted as **name-sharing** when the predecessor and successor have a
legal-name or other-name word in common once the index's stop words are
removed (read-only, from the measurement's own per-link outcomes):

| Report half, absorption              | US         | DE          | IT          |
| ------------------------------------ | ---------- | ----------- | ----------- |
| Links                                | 521        | 1,317       | 2,598       |
| Name-sharing                         | 203 (39%)  | 663 (50%)   | 694 (27%)   |
| Name-sharing, emitted at 0.70+       | 31 (15.3%) | 191 (28.8%) | 197 (28.4%) |
| Name-sharing, emitted at 0.90+       | 11 (5.4%)  | 57 (8.6%)   | 48 (6.9%)   |
| Name-sharing, never retrieved        | 66 (33%)   | 52 (8%)     | 74 (11%)    |
| Name-sharing, retrieved, not emitted | 74 (36%)   | 208 (31%)   | 176 (25%)   |
| No shared word, emitted at 0.70+     | 0          | 2           | 5           |

The links with no shared word are almost all acquisitions by an unrelated
buyer ("Italian sweeps" reads a sample of them), and the sweeps score 7 of
2,876 at 0.70. Measured on the links they could find, recall at 0.70 is about
29% in Germany and Italy and 15% in the US, double the headline figures. The
largest remaining loss among those is retrieved but not emitted, a quarter to
a third of them: candidates that scored below 0.35 or fell outside a
predecessor's 10 best pairs. Name-sharing recall is the figure the regression
tripwire watches, not a target (follow-up 8).

### Band samples for Germany and Italy

Drawn as the US samples were (`sample_declared_bands.py`, report half, 15 per
interval, seed 42, `--declared none`) from
`lei-absorption-de-pairs-2026.11.28-000002` and
`lei-absorption-it-pairs-2026.11.28-000001`, read locally, with the US rubric
unchanged ("Undeclared successions by band"). The US column is that section's
earlier sample.

| Interval | DE: `real` / `explained-missed` / `look-alike` | IT: `real` / `explained-missed` / `look-alike` | US: `real` / `explained-missed` / `look-alike` |
| -------- | ---------------------------------------------- | ---------------------------------------------- | ---------------------------------------------- |
| 0.35-0.5 | 0 / 0 / 15                                     | 0 / 0 / 15                                     | 0 / 0 / 15                                     |
| 0.5-0.6  | 0 / 4 / 11                                     | 0 / 2 / 13                                     | 0 / 2 / 13                                     |
| 0.6-0.7  | 0 / 3 / 12                                     | 0 / 0 / 15                                     | 0 / 3 / 12                                     |
| 0.7-0.8  | 0 / 12 / 3                                     | 0 / 6 / 9                                      | 0 / 8 / 7                                      |
| 0.8-0.9  | 0 / 15 / 0                                     | 1 / 10 / 4                                     | 0 / 15 / 0                                     |
| 0.9+     | 6 / 8 / 1                                      | 2 / 13 / 0                                     | 2 / 12 / 1                                     |
| undated  | 0 / 4 / 11                                     | 0 / 2 / 13                                     | 0 / 8 / 7                                      |

The 0.9+ row is superseded by the larger samples in the next section.

**The same shape in all three countries.** Below 0.70 nearly every row is a
look-alike; from 0.80 up nearly every row is related; `real` rows appear only
at 0.80 and above, and all but one at 0.90.

**What the rows are,** with invented placeholders:

- **`real`.** The one row below 0.90, Italian, is one name in one town under
  two LEIs, the shape most `real` rows at 0.90 and above take; those are
  described from the larger samples in the next section.
- **`explained-missed`, Germany: partnerships and their vehicles.** Of the 46,
  21 are numbered fund, ship and wind-farm vehicles of one sponsor at one
  address (`<SPONSOR> Fonds 10 -> <SPONSOR> Fonds 15`,
  `<OPERATOR> MS "<SHIP-A>" -> <OPERATOR> MS "<SHIP-B>"`), 4 a ship's KG
  paired with its operator, 3 a `GmbH & Co. KG` paired with its own general
  partner (`<ENTITY-C> GmbH & Co. KG -> <ENTITY-C> Verwaltungs-GmbH`), and 18
  a subsidiary or holding paired with its parent or a company of the same name.
- **`explained-missed`, Italy: holdings and their operating companies.** Of
  the 33, 17 are `<ENTITY-D> HOLDING S.R.L. -> <ENTITY-D> S.R.L.` or
  `<ENTITY-D> GROUP S.P.A. -> <ENTITY-D> S.P.A.` in one town, the operating
  company older; 9 are numbered securitisation and real-estate vehicles in
  Milan or Rome; 5 are one group's companies in different towns or countries;
  2 are partnerships of the same partners. An Italian holding merged into its
  operating company (_fusione inversa_) is a real corporate succession, but the
  rubric marks a company named after another as related rather than `real`;
  read as `real`, up to 13 Italian rows at 0.80 and above would move.
- **`look-alike`.** A common word (`Solar`, `Food`, `Trading`, `Real Estate`) shared with a company in another town, or the same name registered abroad.

**Judgement calls.** In Germany, 3 of the 105: a fund vehicle paired with its
sponsor's company in a neighbouring town (`explained-missed`), an
automotive-parts company paired with an unrelated name at one industrial
address (`look-alike`), and one group's two subsidiaries in different towns
(`explained-missed`). In Italy, 11, among them the holding rows above, two
common names in Milan (`look-alike`), and an identical name in Milan
(`real`).

### How many undeclared successions, and at what reading cost

The 15-row samples above give intervals too wide to set a threshold from. The
0.90+ interval was therefore read again on
2026-11-28 with larger samples: 60 pairs each for the US and Germany, and all
46 for Italy. Same report half, same rubric, `--declared none`, from the pair
indexes under "Current pair indexes":

```bash
.venv/bin/python scripts/sample_declared_bands.py --project GLEIF-Entities \
  --step lei-absorption-de --index lei-absorption-de-pairs-2026.11.28-000002 \
  --per-band 60 --seed 42 --declared none --half report \
  --out GLEIF-Entities/data/review/lei-absorption-de-report-60.jsonl
```

and the same for `lei-absorption` and `lei-absorption-it`. Only the `0.9+`
stratum was read, kept in `<step>-report-90.jsonl` beside each draw. Each
reading also had the two sides' headquarters street and other names, looked
up locally. The 15 Italian rows of the first sample are part of the census,
and all 15 kept their earlier verdicts.

Dated undeclared pairs at 0.90 and above, report half. The interval is a 95%
Wilson interval with a finite-population correction, since each sample is a
third or more of its pool. Italy's census has no sampling error:

| Country | Undeclared pairs (predecessors) | Sample | `real` | `explained-missed` | `look-alike` | `real` share (interval) | Estimated `real` pairs |
| ------- | ------------------------------- | ------ | ------ | ------------------ | ------------ | ----------------------- | ---------------------- |
| US      | 255 (184)                       | 60     | 10     | 50                 | 0            | 16.7% (10.0%–26.4%)     | about 42 (26–67)       |
| DE      | 173 (148)                       | 60     | 15     | 45                 | 0            | 25.0% (17.3%–34.8%)     | about 43 (30–60)       |
| IT      | 46 (44)                         | 46     | 14     | 32                 | 0            | 30.4%                   | 14                     |

Not one of the 166 rows is a look-alike.

**The real pairs sit at 0.95 and above.** Split at 0.95, the samples give:

| Country | 0.90–0.95: pairs | Sample | `real` | Estimated  | 0.95+: pairs | Sample | `real` | Estimated  |
| ------- | ---------------- | ------ | ------ | ---------- | ------------ | ------ | ------ | ---------- |
| US      | 206              | 50     | 5      | 21 (10–40) | 49           | 10     | 5      | 24 (13–36) |
| DE      | 91               | 29     | 0      | 0 (0–8)    | 82           | 31     | 15     | 40 (29–51) |
| IT      | 20               | 20     | 2      | 2          | 26           | 26     | 12     | 12         |

About half of the rows at 0.95 and above are real in every country (50%, 48%,
46%). Between 0.90 and 0.95 the share is one in ten in the US and Italy, and
none of the 29 German rows. A reviewer reading from 0.95 down reads 49, 82
and 26 rows and finds most of the real pairs. Only the US gives as many again
from 0.90 to 0.95, at one row in ten.

**What the `real` rows are,** with invented placeholders:

- **The same name in one town under two LEIs** (`<ENTITY-A> GmbH ->
<ENTITY-A> GmbH`, sometimes differing only in case, spacing or a dropped
  `in liquidazione`): 13 of the 15 German rows, 5 of the 10 US rows and 10 of
  the 14 Italian rows.
- **A legal-form change at one address:** `Inc.` to `LLC` (3 US rows), an
  unregistered name to `LLC` (1 US row), `AG` to `GmbH` and an unregistered
  name to `GmbH` (2 German rows), and a sole trader or a cooperative
  re-registered as a company (3 Italian rows).
- **A merger-transition company** whose other name is the successor's legal
  name (1 US row), and a name that gains `& CO.` (1 Italian row).

**Judgement calls**, which the estimates above follow as marked:

- **Germany.** 8 rows pair a `<ENTITY-B> GmbH & Co. KG` with a
  `<ENTITY-B> GmbH` of the same name at one address. They are marked
  `explained-missed` to match the first sample (a partnership paired with its
  general partner). But a partnership whose limited partners leave passes its
  business to that GmbH by law (_Anwachsung_), which is a succession. Read that
  way, German `real` rises to 23 of 60, 21 of them at 0.95 and above.
- **US.** A numbered fund vehicle converted from `Inc.` to `LLC` under one
  number, and the merger-transition company, are marked `real`. A holding
  paired with its broker-dealer subsidiary, and a US feeder paired with a
  Luxembourg vehicle of the same name, are marked `explained-missed`.
- **Italy.** Two rows pair a sole trader with a partnership or company of the
  same person that has existed alongside it for decades. They are marked
  `explained-missed`. A name that gains `& CO.` at one address is marked
  `real`.

These are pairs, and one predecessor can give several (the predecessor counts
are in brackets). Doubling for the tune half gives the whole population.

### Re-read after legal forms stopped counting

On 2026-12-13 the name signals stopped counting legal forms ("Legal forms in
both name signals"). Names that differ only in their form now score as a full
name match, and the 0.95+ interval grew. Its dated undeclared pairs in the
report half went from 49 to 85 in the US, 82 to 99 in Germany and 26 to 30 in
Italy. The interval was read again the same day, from that day's full sweeps
(`lei-absorption*-pairs-2026.12.13-000001`), with the rubric and the
conventions above: report half, `--declared none`, seed 42, 40 pairs per
country and all 30 Italian ones.

`sample_declared_bands.py` draws on fixed intervals that end at `0.9+`. A
60-pair draw from that interval would have held about 20 US pairs at 0.95 and
above. So the draw called the script's own functions (`read_pair_sources`,
`select_half`, `sample_bands`) with the intervals `(0.9, 0.95)` and set the
undated stratum aside (follow-up 9). Rows an earlier sample had judged kept
their verdicts: 8 US, 16 German and 23 Italian. The draws and verdicts are in
`data/review/*-2026.12.13.jsonl`, which git ignores.

| Country | Undeclared pairs, Nov → Dec | Sample | `real` | `explained-missed` | `look-alike` | `real` share (interval) | Estimated `real` pairs | Before     |
| ------- | --------------------------- | ------ | ------ | ------------------ | ------------ | ----------------------- | ---------------------- | ---------- |
| US      | 49 → 85                     | 40     | 16     | 24                 | 0            | 40.0% (29.6%–51.3%)     | 34 (25–44)             | 24 (13–36) |
| DE      | 82 → 99                     | 40     | 18     | 21                 | 1            | 45.0% (33.6%–56.9%)     | 45 (33–56)             | 40 (29–51) |
| IT      | 26 → 30                     | 30     | 16     | 14                 | 0            | 53.3%                   | 16                     | 12         |

The interval is computed as in the table above, and "Before" is that table's
estimate for 0.95 and above.

**The threshold holds.** The `real` share at 0.95 and above is 40% to 53%,
against 46% to 50% before. The list is longer and yields about as well per
row, so it holds more real successions: about 10 more in the US, 5 in Germany
and 4 in Italy.

**What the rows are,** with invented placeholders:

- **`real`, a legal-form difference.** 13 of the 50 are names that differ only
  in their legal form, the pairs the change exists to lift: `<ENTITY-A> Inc.`
  to `<ENTITY-A> LLC` or `Co.`, an `L.P.` to an `LLC`, `<ENTITY-A>, LLP` to
  `<ENTITY-A>`, a sole trader re-registered as an `S.R.L.`, a spelled-out
  `società a responsabilità limitata` against `S.R.L.`, and a consortium
  company against an `S.R.L.` or `S.p.A.` of its name. Six are American, seven
  Italian, none German.
- **`real`, the same name.** Most of the rest are again one name in one town
  under two LEIs: all 18 German rows, 9 US and 7 Italian.
- **`explained-missed`, US.** 18 of the 24 are numbered or parallel fund
  vehicles of one sponsor, and 5 a holding against its subsidiary or parent.
- **`explained-missed`, Germany.** 12 of the 21 are a `GmbH & Co. KG` paired
  with its own `GmbH` or general partner, 5 a cooperative bank or company
  paired with its own foundation (`<ENTITY-B> eG -> Stiftung der <ENTITY-B>`),
  and the rest numbered vehicles and group companies.

**Judgement calls**, which the estimates above follow as marked:

- **German partnerships.** 11 rows pair a `GmbH & Co. KG` with a company of
  its name at one address. They are `explained-missed`, as before. Read as
  successions (_Anwachsung_), German `real` is 29 of 40 (72.5%, 60.8%–81.8%).
- **A successor recorded elsewhere.** In 15 rows GLEIF records the
  predecessor's successor as another entity, usually a parent or a merging
  bank, never the candidate. Where a company of the same name carries on in
  the same town, the row is `real`, as the earlier samples ruled; there are 5.
- **Italy.** Two consortium companies paired with a company of their name, and
  an `S.R.L.` paired with an older `S.P.A.` of its name, are `real`. Read as
  related, Italian `real` is 13 of 30.

**Not read:** the 0.90–0.95 interval drawn beside it (40, 40 and 22 pairs, in
the same files), and the 15-per-interval draws of every sweep, which include
the first samples of the German and Italian reappearance sweeps.

### Verdict

**It works as a ranked review list, not as a detector.** In every country the
undeclared pairs worth reading are at 0.95 and above, where about one row in
two is a real succession and almost all the rest are relationships GLEIF does
not record. From 0.90 to 0.95 the yield drops to one row in ten or less, and
below 0.80 the rows are look-alikes.

- **One reading threshold, 0.95, fits all three countries.** The truth share
  at 0.90 differs sixteen-fold between the US and Italy, but the undeclared
  `real` share at 0.95 and above is within four points in all three. The
  stopping point for a review list does not need tuning per country. Going on
  to 0.90 pays only in the US. It still held after legal forms stopped
  counting ("Re-read after legal forms stopped counting").
- **The US and Germany yield alike; Italy yields less but reads best.** About
  42 likely real successions per half in the US, 43 in Germany and 14 in
  Italy. Italy has the fewest undeclared pairs to read because it already
  records more of its successions (38% of its 0.90+ pairs are declared), but
  the highest share of the rest are real.
- **What it finds is re-registration and legal-form change.** 28 of the 39
  `real` rows are one name in one town under two LEIs, and most of the rest
  are a legal-form change at one address. That is a genuine gap in GLEIF's succession
  records, but not evasion. Nothing in the samples looks like a business
  re-registering under a disguised name.
- **The related rows are the larger product.** 127 of the 166 rows at 0.90 and
  above are companies that plainly belong together but that GLEIF's
  relationship records leave unlinked: a partnership and its general partner,
  a sponsor's numbered funds, a company and its holding company. That shows
  where GLEIF's relationship records are incomplete, not where a succession
  went unrecorded. Two rules now label the commonest shapes (see "Labels for
  related names").
- **More countries only for absorption.** Each adds a
  reload and a sweep of about 0.15 s per predecessor; on these figures a
  country is worth it in proportion to how few of its successions GLEIF
  already records.

## Labels for related names

Most of the undeclared pairs at the top of the list are two companies that
plainly belong together, though GLEIF records no relationship between them
(see "The related rows are the larger product" under "Verdict"). Two rules
now **label** the commonest shapes of these pairs, so a reader can count them,
read only them or leave them out.

### Tags and labels

- A **tag** is the pair's `declared` value: `truth` (GLEIF records the
  candidate as the predecessor's successor), `explains` (GLEIF records another
  relationship between the two, such as a parent or a fund manager) or `none`
  (GLEIF records nothing linking them). Only `none` pairs are read by hand.
- A **label** is a note in the pair's `labels` list. It changes neither the tag
  nor the score, and it is written on every pair it fits, whatever the tag.

Both rules compare the two companies' names, and fire only when the two have
the same headquarters (`HQ_LOCAL`: street and town, ignoring case and
accents) and names that differ, but match once the rule's own words are
removed:

| Label                  | The names differ only by                                                                                                             | Invented example                                             |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------ |
| `gleif-name-series`    | a number, a Roman numeral, a single letter, or a number or compass word in English, German or Italian (`two`, `drei`, `nord`)        | `<FUND-A> II GmbH & Co. KG` and `<FUND-A> III GmbH & Co. KG` |
| `gleif-name-role-word` | a word naming a company's role in a group: `Holding`, `Verwaltungs`, `Beteiligungs`, `Management`, `Group`, `Immobiliare` and others | `<NAME-A> GmbH` and `<NAME-A> Holding GmbH`                  |

A legal form is never a difference. Two names that differ only by `GmbH` and
`AG`, or `Inc.` and `LLC`, count as the same name, and the rules do not fire
on a pair whose names are the same. That is where the real undeclared
successions are: 37 of the 39 `real` rows under "How many undeclared
successions" are one name, or one name under a new legal form, and so are 47
of the 50 in the re-read. The word lists and the legal forms are in each
absorption and reappearance step's `entity-match.json`, under
`declared_links`. The legal forms there include every form the `name-token`
signal ignores, and `tests/test_gleif_configs.py` fails if one is missing: a
form the score ignores but the rules counted would make `<NAME-A> Stiftung`
and `<NAME-A> GmbH` read as two different names.

A spelled-out Italian form is listed whole (`societa consortile a
responsabilita limitata`, `societa cooperativa per azioni`). Removing it in
pieces would leave the preposition `a`, which the series rule reads as a fund
letter, and two `real` Italian rows were labelled that way until the whole
phrases were added. One case remains: in three Italian `none` pairs, scoring
0.82 to 0.84, a name continues `... o in breve ...` ("or, for short") and the
series rule reads that `o` as a fund letter. `O` is a real fund letter, so the
rule keeps it.

The town alone (`HQ_CITY`) would label 83 of the 127 related rows read by hand
at 0.90 and above, against 76 for the street and town. On the tune half of the
three absorption sweeps it would also label 4,705 undeclared pairs against
3,929, and 112 registered successions against 69. Each registered succession
labelled stands for unregistered ones of the same shape, which a reader
skipping labels would miss, so the rules use `HQ_LOCAL`.

### What the labels change

**No pair, and no figure in this README.** All six sweeps were re-run on
2026-12-14 from `entities-2026.12.13-000001`, the index the 2026-12-13 sweeps
read. Each new pair index (`lei-absorption-pairs-2026.12.14-000001`, and so on
for each step) holds exactly the pairs of that step's
`*-pairs-2026.12.13-000001`, 853,603 in all, with the same tag, rule and score,
and `measure_declared_links.py --half tune` gives identical output on both.

**The hand-read rows.** Labels fall on related rows and on no `real` one, in
both readings. The 2026-12-13 re-read of the 0.95 interval:

| Country | `real` labelled | `explained-missed` labelled | `look-alike` labelled |
| ------- | --------------- | --------------------------- | --------------------- |
| US      | 0 of 16         | 16 of 24                    | none read             |
| DE      | 0 of 18         | 5 of 21                     | 0 of 1                |
| IT      | 0 of 16         | 10 of 14                    | none read             |

Of the 166 rows at 0.90 and above read under "How many undeclared
successions", the labels fall on 76 of the 127 related rows and on none of the
39 `real` ones. Of the 51 related rows left unlabelled, 30 share an address but
their names differ by more than a listed word, 9 are one name under two legal
forms (which the rules leave alone on purpose, since that is also the shape of
a real succession), and 12 are on another street or in another town. The
German rows are the ones the rules reach least, for the same reason: in the
re-read, 13 of the 16 German related rows left unlabelled are one name under
two legal forms, such as a `GmbH & Co. KG` and a `GmbH` of its name.

**The reading list.** Dated undeclared pairs, report half, absorption:

| Country | 0.95+: all | 0.95+: unlabelled | 0.90+: all | 0.90+: unlabelled |
| ------- | ---------- | ----------------- | ---------- | ----------------- |
| US      | 85         | 52                | 249        | 139               |
| DE      | 99         | 77                | 163        | 105               |
| IT      | 30         | 20                | 52         | 33                |

In the re-read, leaving out the labelled rows takes the sample from 110 rows
to 79 and every `real` row stays. The `real` share goes from 40% to 67% in the
US, 45% to 51% in Germany and 53% to 80% in Italy.

**What a reader who skips labels misses.** The same name shapes mark mergers
inside one group: a fund folded into its sibling fund, a company into its own
holding company. GLEIF records many of these as successions, and they carry a
label like any other pair. Registered successions (`truth` pairs) at 0.90 and
above that carry a label:

| Sweep                      | Tune half | Report half |
| -------------------------- | --------- | ----------- |
| US absorption              | 2 of 9    | 4 of 10     |
| German absorption          | 17 of 64  | 17 of 63    |
| Italian absorption         | 8 of 48   | 26 of 62    |
| Reappearance, three sweeps | 1 of 9    | 3 of 10     |

So a reader who skips labelled pairs also skips any unregistered merger of
this kind: about a quarter of the German successions at the top of the list,
and up to two in five of the Italian ones, judging by the registered ones. No
`real` row read by hand was of this kind, but every row was read before the
labels existed, with no reason to look for one. Skip labels to read the
likeliest successions first; read the labelled pairs too before concluding a
country has none left.

**Labelled pairs per label,** tune half, by tag, counted as all pairs / 0.90
and above / 0.95 and above. No pair carries both labels.

| Sweep                | Label     | `truth`    | `explains`   | `none`           |
| -------------------- | --------- | ---------- | ------------ | ---------------- |
| US absorption        | series    | 1 / 0 / 0  | 44 / 1 / 0   | 2,366 / 207 / 65 |
| US absorption        | role word | 2 / 2 / 2  | 1 / 0 / 0    | 52 / 35 / 19     |
| German absorption    | series    | 29 / 9 / 2 | 114 / 10 / 0 | 945 / 103 / 25   |
| German absorption    | role word | 18 / 8 / 3 | 5 / 5 / 0    | 89 / 56 / 24     |
| Italian absorption   | series    | 4 / 1 / 1  | 47 / 0 / 0   | 452 / 15 / 4     |
| Italian absorption   | role word | 15 / 7 / 2 | 7 / 4 / 2    | 25 / 20 / 5      |
| US reappearance      | series    | 0 / 0 / 0  | 0 / 0 / 0    | 269 / 19 / 0     |
| US reappearance      | role word | 0 / 0 / 0  | 0 / 0 / 0    | 3 / 1 / 1        |
| German reappearance  | series    | 0 / 0 / 0  | 0 / 0 / 0    | 82 / 0 / 0       |
| German reappearance  | role word | 1 / 1 / 1  | 1 / 0 / 0    | 4 / 2 / 0        |
| Italian reappearance | series    | 0 / 0 / 0  | 0 / 0 / 0    | 74 / 3 / 1       |
| Italian reappearance | role word | 0 / 0 / 0  | 0 / 0 / 0    | 2 / 2 / 0        |

### Reading with and without labels

`sample_declared_bands.py` draws as before unless told otherwise, so earlier
samples can be drawn again exactly. Two options filter the draw, and each row
written carries the pair's `labels`:

```bash
.venv/bin/python scripts/sample_declared_bands.py --project GLEIF-Entities \
  --step lei-absorption-de --index lei-absorption-de-pairs-2026.12.14-000001 \
  --per-band 60 --seed 42 --declared none --half report --skip-labeled \
  --out GLEIF-Entities/data/review/lei-absorption-de-report-unlabelled.jsonl
```

`--skip-labeled` draws only pairs with no label, the likeliest successions
first. `--label gleif-name-role-word` in its place draws only pairs carrying
that label. The two options cannot be combined. In Elasticsearch, `labels` is a keyword
field: `{"term": {"labels": "gleif-name-series"}}` finds the pairs carrying a
label, and a `must_not` on `{"exists": {"field": "labels"}}` the pairs with
none.

### Rejected

- **Tagging these pairs `explains`.** This was the first design. A tag takes a
  pair off the reading list, and before re-sweeping, the rules were run over
  the tune half to count the registered successions they would also fire on:
  the figures in the table above, 17 of 64 in Germany against a limit of 2%.
  A registered merger is safe, because `truth` outranks `explains`, but an
  unregistered one would be hidden while every phase logged success. A
  `name-variant` rule with any role but `label` is refused when the config
  loads (hazard 23).
- **A derived "name stem plus town" column, matched as a shared value.** A
  value on one record cannot tell two identical names from two names that
  differ by a role word, since both give the same stem, so it would label the
  real successions. Fixing that needs the comparison of two names anyway,
  plus a reload of 3.5 million entities.
- **Writing labels into the existing pair indexes in place.** The indexes
  would then disagree with what their configs produce, and the next re-sweep
  would drop the labels without a word.

## Follow-ups

1. **Related companies GLEIF does not link. Done.** Two companies at one
   headquarters whose names differ only by a series number or a word such as
   `Holding` now carry a label, which a reader can filter on; their tag is
   unchanged, because the same name shapes mark registered mergers inside one
   group. Results under "Labels for related names". The 51 related rows read by
   hand that no label covers are left: 30 share an address under names that
   differ by more than one listed word, and 9 are one name under two legal
   forms, which the rules leave alone on purpose.
2. **Foreign candidates in reappearance.** 42 of 45 look-alikes below 0.70 are
   registered outside the US. A country filter on candidates would remove them.
   The profile already counts the cost: 1,395 of 1,401 distinct successors are
   US, so the filter could lose the links naming at most 6 successors. Measure
   it on the tune half before adopting it, and check the tripwire (follow-up
   8), since it can drop registered links.
3. **A score-stratified sample of undated pairs.** Absorption's undated
   sample is one stratum across every score, so the 1,856 undated undeclared
   pairs at 0.80 and above are unreviewed. Drawing the undated pairs per
   interval, as the dated ones are, would let them join the recommended set
   or be ruled out.
4. **Absorption retrieval: not worth widening.** Most registered links absorption
   never retrieves are acquisitions by a differently named buyer: in 100
   never-retrieved links per country, 93 (US) and 99 (Italy) share no
   legal-name word with their successor, and the candidate cap cuts at most a
   tenth ("Italian sweeps"). A seeding or cap change cannot reach them.
5. **More countries, one step each.** Germany needed 33 stop words and a
   street fold, Italy 25 stop words and no street rule ("German sweeps",
   "Italian sweeps"); a single worldwide sweep would take about a day per
   pass. Spain (1,895 successions), the Netherlands (1,533) and Sweden
   (1,174) are next, absorption only. The German and Italian band samples
   ("Three-country evaluation") say a country pays in proportion to how few
   of its successions GLEIF already records.
6. **Joining GLEIF to FDIC** through `FED_RSSD` or a name match, a non-goal of
   the spec.
7. **Per-name scoring of `OTHER_NAMES`.** The name signals score the field's
   merged token set, so a pair can reach containment with tokens from two
   different names. Scoring each name separately and taking the best would
   remove it; measure on the tune half first, since it can only lower scores.
8. **Name-sharing recall as a reported tripwire.** Report recall at 0.70 on
   the name-sharing registered links ("Recall against registered successors
   understates the sweeps") with each sweep's measurement, so a change that
   lowers it is seen and stopped. It is a figure to watch, not a target.
9. **Any intervals in `sample_declared_bands.py`.** The script draws on
   `DEFAULT_BANDS` only, so the 0.95 reading list cannot be sampled on its own
   without calling its functions by hand ("Re-read after legal forms stopped
   counting"). A `--bands` option would make that draw one command.
