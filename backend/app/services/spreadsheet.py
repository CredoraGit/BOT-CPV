"""Excel files. Texts can never become formulas, whatever somebody typed into a form."""

from collections.abc import Iterable, Sequence
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PERCENT = "0%"
_HEADING = Font(bold=True, color="FFFFFF")
_BRAND = PatternFill("solid", fgColor="6E236A")


class Percent(float):
    """Shown as a percentage."""


class Spreadsheet:
    def __init__(self) -> None:
        # Writes row by row, so a large export does not fill the memory.
        self._book = Workbook(write_only=True)

    def add_sheet(self, title: str, columns: Sequence[tuple[str, int]], rows: Iterable) -> None:
        """`columns` are the headings with their widths."""
        sheet = self._book.create_sheet(title)
        sheet.freeze_panes = "A2"
        for number, (_, width) in enumerate(columns, 1):
            sheet.column_dimensions[get_column_letter(number)].width = width
        headings = []
        for heading, _ in columns:
            cell = self._cell(sheet, heading)
            cell.font, cell.fill = _HEADING, _BRAND
            headings.append(cell)
        sheet.append(headings)
        for row in rows:
            sheet.append([self._cell(sheet, value) for value in row])

    @staticmethod
    def _cell(sheet, value) -> WriteOnlyCell:
        if isinstance(value, str):
            cell = WriteOnlyCell(sheet, ILLEGAL_CHARACTERS_RE.sub("", value))
            # Otherwise a text that starts with "=" would be a formula.
            cell.data_type = "s"
            # And it stays a text when somebody edits the cell in Excel.
            cell.quotePrefix = True
            return cell
        cell = WriteOnlyCell(sheet, value)
        if isinstance(value, Percent):
            cell.number_format = PERCENT
        return cell

    def content(self) -> bytes:
        file = BytesIO()
        self._book.save(file)
        return file.getvalue()
