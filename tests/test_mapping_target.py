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
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from phase_providers import phase_index_mappings
from phase_providers.phase_index_mappings import PhaseIndexMappings
from utils import file_utils

_ROOT = Path(__file__).parent.parent


def _steps_with_both_files():
    for config in sorted(_ROOT.glob("*/configuration/*/index-config.json")):
        mappings = config.with_name("index-mappings.json")
        if mappings.exists():
            yield pytest.param(config, mappings, id=f"{config.parts[-4]}/{config.parts[-2]}")


@pytest.mark.parametrize("index_config, index_mappings", list(_steps_with_both_files()))
def test_shipped_mappings_name_the_index_the_step_creates(index_config, index_mappings):
    created = file_utils.load_from_file(str(index_config)).index
    mapped = file_utils.load_from_file(str(index_mappings)).index
    assert mapped == created


class _Indices:
    """Holds today's US pair index, the one the stale copy pointed at."""

    def __init__(self):
        self.calls = []

    def get(self, **kwargs):
        return {"lei-absorption-pairs-2026.11.27-000001": {}}

    def put_mapping(self, index, properties):
        self.calls.append(index)
        return {"acknowledged": True}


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
    indices = _Indices()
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
    assert indices.calls == []
