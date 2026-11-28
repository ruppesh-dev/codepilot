"""Excel sample + import for candidate onboarding batches."""
from __future__ import annotations

import io
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import EmailStr, TypeAdapter, ValidationError

_EMAIL_ADAPTER = TypeAdapter(EmailStr)
_XLSX_ZIP_MAGIC = b"PK\x03\x04"
_ONLY_XLSX_MSG = (
    "Only Excel files (.xlsx) are accepted. "
    "CSV, PDF, images and older .xls files are not supported."
)


def validate_xlsx_upload(filename: str | None, content: bytes) -> str | None:
    """Return an error message if the upload is not a .xlsx workbook; else None."""
    name = (filename or "").strip().lower()
    if not name.endswith(".xlsx"):
        return _ONLY_XLSX_MSG
    if not content:
        return "The uploaded file is empty."
    if not content.startswith(_XLSX_ZIP_MAGIC):
        return "That file is not a valid .xlsx Excel workbook. Export or save as Excel Workbook (.xlsx) and try again."
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(archive.namelist()):
                return "That file is not a valid .xlsx Excel workbook."
            if "xl/vbaProject.bin" in archive.namelist():
                return "Macro-enabled workbooks are not supported. Save as Excel Workbook (.xlsx)."
    except BadZipFile:
        return "That file is not a valid .xlsx Excel workbook."
    return None


def build_sample_workbook() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Candidates"
    ws.append(["email"])
    ws.append(["candidate.one@example.com"])
    ws.append(["candidate.two@example.com"])
    ws.append(["candidate.three@example.com"])
    ws.column_dimensions["A"].width = 36
    note = wb.create_sheet("Instructions")
    note["A1"] = "Use the Candidates sheet."
    note["A2"] = "Cell A1 must be email. Enter one email ID per row below it."
    note["A3"] = "Only column A on the first sheet is read; other columns and sheets are ignored."
    note["A4"] = "Upload this file (or a copy) from Candidates → New batch from Excel."
    note["A5"] = "Existing candidate names and mobile numbers are preserved. New candidates use their email username as their display name."
    note.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_candidates_workbook(content: bytes) -> tuple[list[dict[str, str]], list[str]]:
    """Read only email IDs in column A of the first worksheet."""
    wb = None
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
        if not wb.worksheets:
            return [], ["The workbook must contain a worksheet with email IDs."]
        ws = wb.worksheets[0]
        rows_iter = ws.iter_rows(min_col=1, max_col=1, values_only=True)
        header = next(rows_iter, (None,))[0]
        if str(header or "").strip().lower() not in ("email", "email address", "e-mail"):
            return [], ["Cell A1 must contain the header email. Put one email ID per row in column A."]

        out: list[dict[str, str]] = []
        errors: list[str] = []
        seen_emails: set[str] = set()
        for row_num, row in enumerate(rows_iter, start=2):
            email = "" if row[0] is None else str(row[0]).strip().lower()
            if not email:
                continue
            try:
                email = str(_EMAIL_ADAPTER.validate_python(email)).lower()
            except ValidationError:
                errors.append(f"Row {row_num}: valid email is required in column A.")
                continue
            if email in seen_emails:
                errors.append(f"Row {row_num}: duplicate email {email} in this file.")
                continue
            seen_emails.add(email)
            out.append({"name": email.partition("@")[0], "email": email})
        if not out and not errors:
            errors.append("No email IDs found under the header in column A.")
        return out, errors
    except (BadZipFile, InvalidFileException, OSError, ValueError, KeyError, ParseError):
        return [], ["That file is not a valid .xlsx Excel workbook."]
    finally:
        if wb is not None:
            wb.close()
