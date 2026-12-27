"""Small immutable source contracts; analytical outputs are separate objects."""
from dataclasses import dataclass
from datetime import datetime
from typing import Any


class IngestionError(ValueError):
    """A file cannot be ingested reliably. Messages contain no record values."""


@dataclass(frozen=True)
class SourceColumn:
    position: int
    name: Any
    field: str | None
    role: str


@dataclass(frozen=True)
class SourceCell:
    column_position: int
    original_value: Any
    value: Any  # Cached value for an Excel formula; literal value otherwise.
    formula: str | None = None
    cell_reference: str | None = None
    number_format: str | None = None
    storage_type: str | None = None
    cached_type: str | None = None
    raw_xml_value: str | None = None
    raw_formula_text: str | None = None
    raw_formula_attributes: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class SourceRecord:
    record_id: str
    row_number: int | None
    source_record_position: int | None
    line_start: int | None
    line_end: int | None
    cells: tuple[SourceCell, ...]


@dataclass(frozen=True)
class SourceData:
    filename: str
    file_type: str
    sha256: str
    worksheet: str | None
    worksheet_names: tuple[str, ...]
    epoch: datetime | None
    encoding: str | None
    header_row: int
    columns: tuple[SourceColumn, ...]
    records: tuple[SourceRecord, ...]
    excluded_empty_rows: int
    formula_only_rows: int
    rows_after_header: int
    warnings: tuple[str, ...]


@dataclass
class ProcessingResult:
    source_metadata: dict
    original_records: tuple[SourceRecord, ...]
    processed_records: tuple[dict, ...]
    validation_exceptions: tuple[dict, ...]
    correction_history: tuple[dict, ...]
    counts: dict
    warnings: tuple[str, ...]
    data_quality: dict
