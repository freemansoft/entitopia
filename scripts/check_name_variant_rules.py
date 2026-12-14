"""Show what the name-variant rules would label, without a re-sweep.

    .venv/bin/python scripts/check_name_variant_rules.py \\
        --project GLEIF-Entities --step lei-absorption \\
        --index lei-absorption-pairs-000001 --half tune

A name-variant rule labels two differently named records as related, and a
reader who skips labelled pairs never sees them. Re-sweeping to find out what a
rule does costs hours; this counts it against pairs already in an index, per
rule, by the pair's current declared tag and score band.

The `truth` column is the point. It counts registered successions the rule
fires on. Those are never hidden, since truth outranks every other tag, but
they stand in for the unregistered successions with the same name shape, which
nothing can count directly. An `explains` rule would hide those, which is why
the rules label instead, and a reader skipping labels would still miss them.

With --review the rows come from a local hand-review file and are counted by
verdict instead, which shows how many pairs a reviewer judged real the rule
would label, and so how many a reader skipping labels would miss. Output is
counts only: the rows name the entities the matcher paired, and nothing printed
here may identify one.
"""

import argparse
import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from elasticsearch import Elasticsearch
from elasticsearch.helpers import scan

from matching.declared import DeclaredLinks, rule_fires
from matching.documents import EntityDoc, ScoringContext
from scripts.sample_declared_bands import (
    CONFIGURATION_DIR,
    REPO_ROOT,
    SCAN_SIZE,
    select_half,
)
from utils import file_utils

BANDS = ("<0.70", "0.70-0.80", "0.80-0.90", "0.90-0.95", "0.95+")
_EDGES = (0.70, 0.80, 0.90, 0.95)
MGET_CHUNK = 500


def band_of(score):
    """The coarse interval a pair's score falls in.

    Coarser than the measurement's bands on purpose: the question here is only
    whether a rule's hits sit among the high-scoring pairs a person reads or
    the low ones nobody does.
    """
    return BANDS[sum(1 for edge in _EDGES if score >= edge)]


def count_hits(pairs, rules, ctx, half, same_field=None, tag_field="declared"):
    """rule name -> tag -> band -> count of pairs the rule fires on.

    Every rule is listed even at zero, because an absent rule reads as one that
    was never run. `same_field` overrides every rule's so town and street can
    be compared on the same pairs. `tag_field` is `verdict` for review rows.
    An unjudged review row counts as "unreviewed" rather than being dropped,
    since a shrinking denominator would flatter the rule.
    """
    if same_field is not None:
        rules = [dataclasses.replace(rule, same_field=same_field) for rule in rules]
    counts = {rule.name: {} for rule in rules}
    for pair in select_half(list(pairs), "predecessor", half):
        pred = EntityDoc(str(pair["predecessor"]["entity_key"]), pair["predecessor"])
        cand = EntityDoc(str(pair["successor"]["entity_key"]), pair["successor"])
        tag = pair.get(tag_field) or ("unreviewed" if tag_field == "verdict" else "none")
        if pair.get("total_score") is None:
            # Named without the row's contents: a review row holds real names.
            raise SystemExit("a pair row has no total_score; refusing to band it")
        band = band_of(pair["total_score"])
        for rule in rules:
            if rule_fires(rule, pred, cand, ctx):
                by_band = counts[rule.name].setdefault(tag, {})
                by_band[band] = by_band.get(band, 0) + 1
    return counts


def read_pairs(es, index):
    """Pair sources from an index; only the fields the rules and bands read."""
    return [
        hit["_source"]
        for hit in scan(
            es,
            index=index,
            query={"query": {"match_all": {}}},
            _source_includes=[
                "predecessor",
                "successor",
                "declared",
                "total_score",
                "source_index",
            ],
            size=SCAN_SIZE,
        )
    ]


def read_review(path):
    """Rows of a local review file, which holds real names and must stay local."""
    with Path(path).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def attach_field(es, pairs, field, default_index):
    """Add `field` to each side, which pairs and review rows do not carry.

    HQ_LOCAL is not a pair summary field, so `--same-field HQ_LOCAL` would find
    it missing on every side and fire nothing, which reads as "the street rule
    is stricter" rather than "no data". It is fetched from the pair's own
    source_index, or for a review row, which has none, from the step's.

    Returns how many sides could not be filled (document or field absent). The
    caller prints it: without it a wrong or aliased index leaves the field
    missing on those sides, and the override fires nothing, which is
    indistinguishable from "the streets differ".
    """
    wanted = {}
    for pair in pairs:
        index = pair.get("source_index") or default_index
        for side in ("predecessor", "successor"):
            wanted.setdefault(index, set()).add(str(pair[side]["entity_key"]))
    found = {}
    for index, keys in wanted.items():
        ordered = sorted(keys)
        for start in range(0, len(ordered), MGET_CHUNK):
            chunk = ordered[start : start + MGET_CHUNK]
            response = es.mget(index=index, ids=chunk, source_includes=[field])
            for doc in response["docs"]:
                if doc.get("found"):
                    found[(index, doc["_id"])] = doc["_source"].get(field)
    missing = 0
    for pair in pairs:
        index = pair.get("source_index") or default_index
        for side in ("predecessor", "successor"):
            value = found.get((index, str(pair[side]["entity_key"])))
            if value is None:
                missing += 1
            else:
                pair[side][field] = value
    return missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--step", required=True)
    parser.add_argument("--index", help="The sweep's pair index")
    parser.add_argument("--half", required=True, choices=("tune", "report"))
    parser.add_argument("--same-field", help="Override every rule's same_field")
    parser.add_argument("--review", help="A local review .jsonl, read instead of --index")
    parser.add_argument("--host", default="http://localhost:9200")
    args = parser.parse_args()
    if not args.index and not args.review:
        parser.error("one of --index or --review is required")

    path = Path(REPO_ROOT, args.project, CONFIGURATION_DIR, args.step, "entity-match.json")
    config = file_utils.load_from_file(str(path))
    if config is None:
        raise SystemExit("No entity-match.json for {}/{}".format(args.project, args.step))
    mode = getattr(config.population, "mode", "lifecycle")
    if mode != "lifecycle":
        # Pairs of other modes name their sides left/right; this script reads
        # predecessor/successor, so it would find no key and fire on nothing.
        raise SystemExit(
            "{}/{} has population mode {!r}; only lifecycle pairs are supported".format(
                args.project, args.step, mode
            )
        )
    rules = [
        rule
        for rule in DeclaredLinks.from_config(config).rules
        if rule.kind == "name-variant"
    ]
    if not rules:
        # Silence here would read as "the rules fired on nothing".
        print(
            "{}/{} declares no name-variant rule; nothing was counted.".format(
                args.project, args.step
            ),
            file=sys.stderr,
        )
        return 1

    es = Elasticsearch(args.host)
    pairs = read_review(args.review) if args.review else read_pairs(es, args.index)
    field = args.same_field or None
    unfilled = {}
    if field == "HQ_LOCAL" or any(r.same_field == "HQ_LOCAL" for r in rules):
        unfilled["sides_missing_HQ_LOCAL"] = attach_field(
            es, pairs, "HQ_LOCAL", config.source_index
        )
    # GLEIF configs declare ignore_values: {}, so an empty context matches what
    # a sweep would apply; a dataset that ignores values would need them loaded.
    counts = count_hits(
        pairs,
        rules,
        ScoringContext(),
        args.half,
        same_field=field,
        tag_field="verdict" if args.review else "declared",
    )
    report = {"pairs_read": len(pairs), "half": args.half, **unfilled, "counts": counts}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
