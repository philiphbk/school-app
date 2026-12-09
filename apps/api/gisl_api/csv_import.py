"""CSV parsing shared by roster and score imports.

Uses the standard csv parser so quoted fields with commas survive. Headers
are matched case-insensitively with spaces and dashes treated as _.
"""
from __future__ import annotations

import csv
import io
import re

from gisl_api.common import invalid

MAX_CSV_BYTES = 1_000_000
MAX_CSV_ROWS = 2_000


def header_key(value: str) -> str:
    return re.sub(r"[\s\-]+", "_", value.strip().lower().lstrip("﻿"))


def parse_csv(text: str, required: list[str]) -> list[tuple[int, dict[str, str]]]:
    """Return (line number, row) pairs. Raises 422 for unusable files."""
    if len(text.encode()) > MAX_CSV_BYTES:
        raise invalid("The file is larger than 1 MB. Split it and import each part.")
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    try:
        header = next(reader)
    except StopIteration:
        raise invalid("The file is empty.") from None
    except csv.Error as error:
        raise invalid(f"The file could not be read as CSV: {error}.") from None
    keys = [header_key(h) for h in header]
    missing = [r for r in required if r not in keys]
    if missing:
        raise invalid(
            "The file is missing required columns: " + ", ".join(missing) + ".",
            required_columns=required,
        )
    if len(set(k for k in keys if k)) != len([k for k in keys if k]):
        raise invalid("The file has duplicate column names.")

    rows = []
    try:
        for record in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in record):
                continue
            if len(rows) >= MAX_CSV_ROWS:
                raise invalid(f"The file has more than {MAX_CSV_ROWS} rows. Split it and import each part.")
            values = {keys[i]: record[i].strip() for i in range(min(len(keys), len(record))) if keys[i]}
            if len(record) > len(keys) and any(c.strip() for c in record[len(keys):]):
                values["__extra__"] = "1"
            rows.append((line, values))
    except csv.Error as error:
        raise invalid(f"The file could not be read as CSV: {error}.") from None
    return rows
