import io
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

from modules import candidate_excel_module as excel
from schemas.auth_schema import CurrentUser
from services import org_service
from services.errors import ServiceError


def workbook_bytes(rows, other_sheet=False):
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    if other_sheet:
        workbook.create_sheet("Ignored").append(["not an email"])
        workbook.active = 1
    stream = io.BytesIO()
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


class CandidateExcelTests(unittest.TestCase):
    def test_only_first_column_of_first_sheet_is_imported(self):
        content = workbook_bytes([
            ["email", "name", "mobile"],
            [" PERSON@EXAMPLE.COM ", "Ignored name", "123"],
            [None, "Ignored row"],
            ["second@example.com", "invalid@email"],
        ], other_sheet=True)
        rows, errors = excel.parse_candidates_workbook(content)
        self.assertEqual(errors, [])
        self.assertEqual(rows, [
            {"name": "person", "email": "person@example.com"},
            {"name": "second", "email": "second@example.com"},
        ])

    def test_invalid_and_duplicate_emails_have_row_errors(self):
        rows, errors = excel.parse_candidates_workbook(workbook_bytes([
            ["email"], ["person@example.com"], ["PERSON@example.com"], ["invalid"], [0], ['="formula@example.com"'],
        ]))
        self.assertEqual(len(rows), 1)
        for row_number in (3, 4, 5, 6):
            self.assertTrue(any(f"Row {row_number}:" in error for error in errors))

    def test_missing_header_and_empty_email_column_are_rejected(self):
        for rows in [[["name", "email"], ["Name", "person@example.com"]], [["email"]]]:
            with self.subTest(rows=rows):
                parsed, errors = excel.parse_candidates_workbook(workbook_bytes(rows))
                self.assertEqual(parsed, [])
                self.assertTrue(errors)

    def test_non_excel_extensions_and_renamed_files_are_rejected(self):
        valid = excel.build_sample_workbook()
        for filename in ["people.csv", "people.xls", "people.pdf", "people.txt", "people.xlsm"]:
            with self.subTest(filename=filename):
                self.assertIsNotNone(excel.validate_xlsx_upload(filename, valid))
        archive = io.BytesIO()
        with ZipFile(archive, "w") as zip_file:
            zip_file.writestr("word/document.xml", "<document/>")
        for content in [b"plain text", b"PK\x03\x04broken", archive.getvalue()]:
            with self.subTest(content=content[:20]):
                self.assertIsNotNone(excel.validate_xlsx_upload("people.xlsx", content))

    def test_sample_round_trips_as_three_email_only_candidates(self):
        content = excel.build_sample_workbook()
        self.assertIsNone(excel.validate_xlsx_upload("sample.XLSX", content))
        workbook = load_workbook(io.BytesIO(content))
        self.assertEqual(workbook.worksheets[0].max_column, 1)
        self.assertEqual(workbook.worksheets[0]["A1"].value, "email")
        workbook.close()
        rows, errors = excel.parse_candidates_workbook(content)
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 3)

    def test_invalid_upload_does_not_create_a_batch(self):
        with patch.object(org_service, "create_batch") as create, self.assertRaises(ServiceError):
            org_service.create_batch_from_excel(
                MagicMock(), CurrentUser(id="admin", role="ORG_ADMIN", org_id="org"),
                name="Batch", filename="people.xlsx",
                content=workbook_bytes([["email"], ["invalid"]]),
            )
        create.assert_not_called()

    def test_email_only_upload_preserves_existing_candidate_profile(self):
        actor = CurrentUser(id="admin", role="ORG_ADMIN", org_id="org")
        candidate = SimpleNamespace(id="candidate", name="Existing Name", mobile="1234567890")
        with (
            patch.object(org_service.db_ops, "get_candidate_by_email", return_value=candidate),
            patch.object(org_service.db_ops, "create"),
            patch.object(org_service, "_audit"),
            patch.object(org_service, "_batch_response", return_value=None),
        ):
            org_service.create_batch_from_excel(
                MagicMock(), actor, name="Batch", filename="people.xlsx",
                content=workbook_bytes([["email"], ["person@example.com"]]),
            )
        self.assertEqual(candidate.name, "Existing Name")
        self.assertEqual(candidate.mobile, "1234567890")
