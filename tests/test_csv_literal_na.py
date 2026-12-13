"""A cell reading `NA`, `N/A` or `NULL` is a value unless a step says otherwise.

The incident: the shared CSV loader read with pandas' default `na_values`, so
any whole cell equal to `NA`, `N/A`, `n/a`, `NULL`, `null`, `None` (and a dozen
rarer spellings) loaded as no value, in every project. GLEIF-Entities lost
`ENTITY_STATUS` `NULL` on 9,133 records and Namibia's ISO country code `NA` on
109 legal and 103 headquarters addresses. Nothing errored and the document
count matched the file, because a missing field is not a failed document.

The fix stops pandas guessing: only a blank cell is missing, and a step that
really does carry placeholders names them per column in `index-config.json`
under `na_values`. Placeholders were not all harmless to keep: DOT-Commercial
carries `NA` as a DBA name on hundreds of carriers and GLEIF carries `N/A` as
a street on thousands of entities, and the name and address signals do not
read `ignore_values`, so loading those as text would make unrelated records
agree. Declaring them keeps them missing and says so where the next reader
looks.

What would bring the incident back without a test failing:

- dropping `keep_default_na=False`, which restores pandas' list;
- dropping `na_values=[""]` alongside it, which turns every blank into `''`
  and lets two records with nothing in a field appear to agree;
- a declared column that is misspelled and therefore silently does nothing;
- index-populate no longer passing the step's declaration to the loader.
"""

import io
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pandas._libs.parsers import STR_NA_VALUES

from phase_providers import phase_index_populate
from phase_providers.phase_index_populate import PhaseIndexingPopulate
from utils.csv_load_utils import CsvLoadUtils


def loader_for(tmp_path, text, na_values=None):
    """Build the project/data_dir/step/filename layout load_csv expects."""
    directory = tmp_path / "data" / "widgets"
    directory.mkdir(parents=True)
    (directory / "widgets.csv").write_text(text)
    return CsvLoadUtils(str(tmp_path), "data", "widgets", "widgets.csv", None, 0, na_values)


def as_records(frame):
    """The shape index-populate ships: NaN replaced by None, so missing is null."""
    return frame.replace({np.nan: None}).to_dict("records")


def test_na_and_null_load_as_the_strings_the_source_wrote(tmp_path):
    """The incident itself: GLEIF's `NULL` status and Namibia's `NA` code."""
    loader = loader_for(tmp_path, "status,country\nNULL,NA\nACTIVE,N/A\n")
    assert as_records(loader.load_csv()) == [
        {"status": "NULL", "country": "NA"},
        {"status": "ACTIVE", "country": "N/A"},
    ]


def test_every_pandas_default_literal_loads_as_written(tmp_path):
    """Not just the three that were noticed: every spelling pandas treated as missing."""
    literals = sorted(set(STR_NA_VALUES) - {""})
    text = "value\n" + "\n".join('"{}"'.format(v) for v in literals) + "\n"
    loader = loader_for(tmp_path, text)
    assert list(loader.load_csv()["value"]) == literals


def test_a_blank_cell_still_loads_as_missing(tmp_path):
    """Blank must stay missing, or every "not evaluable" test sees a present value.

    Covers the unquoted blank and the quoted empty string, which pandas parses
    the same way.
    """
    loader = loader_for(tmp_path, 'name,phone\nACME,\n"",5551234\n')
    assert as_records(loader.load_csv()) == [
        {"name": "ACME", "phone": None},
        {"name": None, "phone": "5551234"},
    ]


def test_whitespace_is_not_blank_here(tmp_path):
    """Unchanged by the fix: pandas never treated `" "` as missing, and the loader
    still passes it through. id_utils judges a whitespace key blank on its own."""
    loader = loader_for(tmp_path, "a,b\n1, \n")
    assert as_records(loader.load_csv()) == [{"a": "1", "b": " "}]


def test_declared_values_are_missing_only_in_their_column(tmp_path):
    """GLEIF's shape: `N/A` is a placeholder street, `NA` is a real country code."""
    loader = loader_for(
        tmp_path,
        "street,country\nN/A,NA\n<STREET-A>,N/A\n",
        SimpleNamespace(street=["N/A", "NA"]),
    )
    assert as_records(loader.load_csv()) == [
        {"street": None, "country": "NA"},
        {"street": "<STREET-A>", "country": "N/A"},
    ]


def test_star_declares_values_for_every_column(tmp_path):
    """DOT-Commercial's shape: every literal it carries is a placeholder."""
    loader = loader_for(
        tmp_path,
        "legal_name,dba_name\nNA,NULL\nACME,N/A\n",
        {"*": ["NA", "N/A", "NULL"], "dba_name": ["ZZZ"]},
    )
    assert as_records(loader.load_csv()) == [
        {"legal_name": None, "dba_name": None},
        {"legal_name": "ACME", "dba_name": None},
    ]


def test_declared_values_match_exactly(tmp_path):
    """Case-sensitive, like pandas' own list: declaring `N/A` leaves `n/a` alone,
    so a step that needs both says both."""
    loader = loader_for(tmp_path, "city\nN/A\nn/a\n", {"city": ["N/A"]})
    assert as_records(loader.load_csv()) == [{"city": None}, {"city": "n/a"}]


def test_a_declared_column_missing_from_the_file_is_refused(tmp_path):
    """A misspelled column would otherwise declare nothing and report nothing,
    loading the placeholders it was meant to drop."""
    loader = loader_for(tmp_path, "street\nN/A\n", {"stret": ["N/A"]})
    with pytest.raises(ValueError, match="stret"):
        loader.load_csv()


def test_a_declaration_that_is_not_a_list_of_strings_is_refused(tmp_path):
    """`"street": "N/A"` would otherwise be read as the characters N, / and A."""
    loader = loader_for(tmp_path, "street\nN/A\n", {"street": "N/A"})
    with pytest.raises(ValueError, match="street"):
        loader.load_csv()


def test_keep_default_na_alone_would_blank_every_blank_into_empty_string():
    """Pins why the loader passes `na_values=[""]` too.

    Asserted on pandas itself, so if a future pandas changes this the test says
    the hazard moved rather than leaving the argument in for a reason that no
    longer holds.
    """
    frame = pd.read_csv(io.StringIO("a,b\nx,\n"), dtype=str, keep_default_na=False)
    assert frame["b"][0] == ""


def test_pandas_default_reads_the_literals_as_missing():
    """Pins the mechanism of the incident against the pinned pandas."""
    frame = pd.read_csv(io.StringIO("a,b\nNA,NULL\n"), dtype=str)
    assert frame["a"].isna()[0] and frame["b"].isna()[0]


def test_index_populate_hands_the_step_declaration_to_the_loader(monkeypatch):
    """The declaration lives in index-config.json; losing it on the way to the
    loader would silently load every placeholder a project declared."""
    declared = SimpleNamespace(street=["N/A"])
    config = SimpleNamespace(
        index="widgets-2026.12.13-000001",
        alias="widgets",
        source="widgets.csv",
        num_rows=None,
        skip_rows=0,
        na_values=declared,
    )
    monkeypatch.setattr(
        phase_index_populate.file_utils,
        "load_from_project_file",
        lambda project, d, step, name: config if name == "index-config.json" else None,
    )
    monkeypatch.setattr(
        phase_index_populate.elasticsearch_utils,
        "resolve_existing_index",
        lambda indices, index: index,
    )
    captured = {}

    class Stop(Exception):
        pass

    class CapturingLoader:
        def __init__(self, *args):
            captured["args"] = args

        def load_csv(self):
            raise Stop

    monkeypatch.setattr(phase_index_populate, "CsvLoadUtils", CapturingLoader)
    project = SimpleNamespace(configurationDir="configuration", dataDir="data")
    with pytest.raises(Stop):
        PhaseIndexingPopulate(SimpleNamespace(indices=None), "P", "widgets", project).handle()
    assert captured["args"][-1] is declared
