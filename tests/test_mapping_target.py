"""A step's mapping must go on the index that step creates, not a neighbour's.

The GLEIF country steps (`lei-*-de`, `lei-*-it`) were made by copying the US
sweep directories and renaming the index in `index-config.json`. The copy left
`index-mappings.json` naming the US pair index, so each country step's
`index-map` phase put its mapping on the US sweep's same-day index (where it
changed nothing) and left the country's own index to dynamic mapping:
`declared`, `run_id` and `source_index` became `text`, `gap_days` became
`long`. Every phase logged success and the measurements still came out,
because a term query for a lowercase word on a `text` field happens to match.
The defect surfaced only after midnight, when a German sweep ran before the US
one had created that day's index and `index-map` found nothing to write to.

The phase now refuses a mapping file whose index is not the one the step's
`index-config.json` creates, and the shipped configs are checked here so a
copied directory fails before it is run.

The same dynamic mapping would type a pair's `labels` as `text`. The sampler
filters labels in Python, so it would still work, but the README's
`{"term": {"labels": ...}}` query would match nothing and every label count
read from the cluster would be zero, the failure `tow_away` once had. Every
step that declares a label rule must therefore pin `labels` as `keyword`.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from matching.declared import LABEL_ROLE
from phase_providers import phase_index_mappings
from phase_providers.phase_index_mappings import PhaseIndexMappings
from utils import file_utils

_ROOT = Path(__file__).parent.parent


def _steps_with_both_files():
    for config in sorted(_ROOT.glob("*/configuration/*/index-config.json")):
        mappings = config.with_name("index-mappings.json")
        if mappings.exists():
            yield pytest.param(config, mappings, id=f"{config.parts[-4]}/{config.parts[-2]}")


def _steps_with_label_rules():
    for match in sorted(_ROOT.glob("*/configuration/*/entity-match.json")):
        block = getattr(file_utils.load_from_file(str(match)), "declared_links", None)
        if block is not None and any(r.role == LABEL_ROLE for r in block.rules):
            yield pytest.param(match, id=f"{match.parts[-4]}/{match.parts[-2]}")


_LABEL_STEPS = list(_steps_with_label_rules())


def test_some_step_declares_a_label_rule():
    # Without this the pin below would pass vacuously if the configs were
    # moved or the role renamed.
    assert _LABEL_STEPS


@pytest.mark.parametrize("entity_match", _LABEL_STEPS)
def test_a_step_with_label_rules_maps_labels_as_keyword(entity_match):
    mappings = entity_match.with_name("index-mappings.json")
    assert mappings.exists(), "a step writing labels needs a pair mapping"
    properties = file_utils.load_from_file(str(mappings)).mappings.properties
    labels = getattr(properties, "labels", None)
    assert labels is not None and labels.type == "keyword"


@pytest.mark.parametrize("index_config, index_mappings", list(_steps_with_both_files()))
def test_shipped_mappings_name_the_index_the_step_creates(index_config, index_mappings):
    created = file_utils.load_from_file(str(index_config)).index
    mapped = file_utils.load_from_file(str(index_mappings)).index
    assert mapped == created


def test_a_mapping_naming_another_steps_index_is_refused(monkeypatch):
    files = {
        "index-config.json": SimpleNamespace(
            index="lei-absorption-de-pairs-{now/d}-000001",
            alias="lei-absorption-de-pairs-000001",
        ),
        "index-mappings.json": SimpleNamespace(
            index="lei-absorption-pairs-{now/d}-000001",
            mappings=SimpleNamespace(properties=SimpleNamespace()),
        ),
    }
    monkeypatch.setattr(
        phase_index_mappings.file_utils,
        "load_from_project_file",
        lambda *a, **k: files[a[-1]],
    )
    calls = []
    # Today's US pair index exists, as it did when the stale copy pointed at
    # it, so without the refusal the mapping would land there and not raise.
    indices = SimpleNamespace(
        get=lambda **kwargs: {"lei-absorption-pairs-2026.11.27-000001": {}},
        put_mapping=lambda **kwargs: calls.append(kwargs),
    )
    monkeypatch.setattr(phase_index_mappings.client, "IndicesClient", lambda es: indices)
    phase = PhaseIndexMappings(
        object(),
        "GLEIF-Entities",
        "lei-absorption-de",
        SimpleNamespace(configurationDir="configuration"),
    )
    with pytest.raises(RuntimeError) as raised:
        phase.handle()
    assert "lei-absorption-de-pairs-{now/d}-000001" in str(raised.value)
    assert calls == []
