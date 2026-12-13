import logging

import pandas as pd

# The key in a step's `na_values` that applies to every column, matching the
# shape of entity-match.json's `ignore_values` so one convention serves both.
ALL_COLUMNS = "*"


class CsvLoadUtils:
    def __init__(
        self, project, data_dir, step, filename, num_rows, skip_rows, na_values=None
    ):
        # project is the root of the data
        # one_step is a directory inside project/data and project/configuration
        self.project = project
        self.data_dir = data_dir
        self.one_step = step
        self.filename = filename
        self.num_rows = num_rows
        self.skip_rows = skip_rows
        # The step's index-config `na_values`: column -> strings that are
        # placeholders in that column. Kept as given (SimpleNamespace or dict)
        # and checked against the header at load, since only then are the
        # columns known.
        self.na_values = na_values
        self.logger = logging.getLogger(__name__)

    def load_csv(self):
        file_path = "{}/{}/{}/{}".format(
            self.project,
            self.data_dir,
            self.one_step,
            self.filename,
        )
        skip_rows = self.skip_rows
        # TODO: handle None
        if skip_rows != 0:
            skip_rows = range(1, skip_rows)
        # dtype=str, so the index mapping decides every field's type and this
        # loader cannot decide one for it. Inference here is not a convenience
        # but a corruption: a column that happens to be uniformly numeric
        # becomes int64 and its leading zeros are gone before Elasticsearch is
        # reached, which a `keyword` mapping is powerless to undo -- CMS
        # `Facility ID` loaded `010001` as `10001` in both `_source` and, being
        # the id_field, `_id`. Elasticsearch coerces strings into numeric
        # fields, so nothing is lost by deferring the decision.
        #
        # keep_default_na=False for the same reason: pandas' default list
        # turns a whole cell `NA`, `N/A` or `NULL` into no value, and real data
        # means those as values -- GLEIF's `ENTITY_STATUS` `NULL`, Namibia's
        # ISO code `NA`. A step whose placeholders should stay missing names
        # them in `na_values`.
        #
        # na_values=[""] because keep_default_na=False alone turns blanks into
        # ''. Blank cells must arrive as NaN, which phase_index_populate turns
        # into JSON null; a literal '' or 'nan' would make every "not
        # evaluable" signal test see a present value and let two empty records
        # appear to agree.
        results = pd.read_csv(
            file_path,
            encoding="utf-8",
            nrows=self.num_rows,
            header=0,
            skiprows=skip_rows,
            dtype=str,
            keep_default_na=False,
            na_values=[""],
        )
        self._apply_declared_na_values(results, file_path)
        number_of_docs = len(results)

        self.logger.info(
            "Read {} records from data file {}".format(number_of_docs, file_path)
        )

        return results

    def _apply_declared_na_values(self, frame, file_path):
        """Read the step's declared placeholders as missing, column by column.

        Exists because the loader no longer guesses which strings mean
        "nothing here", and some projects' placeholders must stay missing: the
        name and address signals do not read `ignore_values`, so `NA` as a DBA
        name on hundreds of DOT carriers, or `N/A` as a street on thousands of
        GLEIF entities, would make unrelated records agree.

        Per column because one string can be a placeholder in one column and
        a value in the next -- GLEIF's `N/A` street versus Namibia's `NA`.

        Refuses a column the file does not have, and a value list that is not
        a list of strings: either would declare nothing while reporting
        nothing, and load the very placeholders it was written to drop.
        """
        if not self.na_values:
            return
        declared = (
            self.na_values if isinstance(self.na_values, dict) else vars(self.na_values)
        )
        for column, values in declared.items():
            if column != ALL_COLUMNS and column not in frame.columns:
                raise ValueError(
                    "na_values names column '{}', which {} does not have".format(
                        column, file_path
                    )
                )
            if not isinstance(values, list) or not all(
                isinstance(v, str) for v in values
            ):
                raise ValueError(
                    "na_values for '{}' must be a list of strings, got {!r}".format(
                        column, values
                    )
                )
        everywhere = declared.get(ALL_COLUMNS, [])
        for column in frame.columns:
            values = set(everywhere) | set(declared.get(column, []))
            if not values:
                continue
            hits = frame[column].isin(values)
            if hits.any():
                frame[column] = frame[column].mask(hits)
        self.logger.info(
            "Declared na_values applied to {}: {}".format(
                file_path, ", ".join(sorted(declared))
            )
        )
