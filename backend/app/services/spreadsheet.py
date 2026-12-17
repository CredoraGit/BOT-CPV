"""Excel and CSV files. Texts can never become formulas, whatever was typed into a form."""

import csv
import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from io import BytesIO, StringIO

from xlsxwriter import Workbook

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_TYPE = "text/csv; charset=utf-8"
PERCENT = "0%"
DATE = "yyyy-mm-dd"
DATE_TIME = "yyyy-mm-dd hh:mm:ss"
# Excel and similar programs may read a text that starts like this as a formula.
DANGEROUS = ("=", "+", "-", "@", "\t", "\r", "\n")
# Control characters, which Excel files cannot contain.
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class Percent(float):
    """Shown as a percentage."""


class Spreadsheet:
    def __init__(self) -> None:
        self._file = BytesIO()
        # Writes row by row, so a large export does not fill the memory.
        self._book = Workbook(self._file, {"constant_memory": True})
        # The text stays a text when somebody edits the cell in Excel.
        self._text = self._book.add_format({"quote_prefix": True})
        self._percent = self._book.add_format({"num_format": PERCENT})
        self._date = self._book.add_format({"num_format": DATE})
        self._time = self._book.add_format({"num_format": DATE_TIME})
        self._heading = self._book.add_format(
            {"bold": True, "font_color": "#FFFFFF", "bg_color": "#6E236A", "quote_prefix": True}
        )

    def add_sheet(self, title: str, columns: Sequence[tuple[str, int]], rows: Iterable) -> None:
        """`columns` are the headings with their widths."""
        sheet = self._book.add_worksheet(title)
        sheet.freeze_panes(1, 0)
        for number, (heading, width) in enumerate(columns):
            sheet.set_column(number, number, width)
            sheet.write_string(0, number, _ILLEGAL.sub("", heading), self._heading)
        for row_number, row in enumerate(rows, 1):
            for number, value in enumerate(row):
                self._write(sheet, row_number, number, value)

    def _write(self, sheet, row: int, column: int, value) -> None:
        if isinstance(value, str):
            # Never "write", which makes a formula of a text that starts with "=".
            sheet.write_string(row, column, _ILLEGAL.sub("", value), self._text)
        elif isinstance(value, date):
            style = self._time if isinstance(value, datetime) else self._date
            sheet.write_datetime(row, column, value, style)
        elif value is not None:
            style = self._percent if isinstance(value, Percent) else None
            sheet.write_number(row, column, value, style)

    def content(self) -> bytes:
        self._book.close()
        return self._file.getvalue()


def csv_file(headings: Sequence[str], rows: Iterable[Sequence]) -> bytes:
    """The mark at the start tells Excel that names may be in Arabic."""
    file = StringIO()
    writer = csv.writer(file)
    writer.writerow([_csv_text(heading) for heading in headings])
    for row in rows:
        writer.writerow([_csv_text(value) for value in row])
    return file.getvalue().encode("utf-8-sig")


def _csv_text(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        return str(value)
    # A CSV file cannot say "this is text", so an apostrophe has to do that.
    return f"'{value}" if value.lstrip(" ").startswith(DANGEROUS) else value
