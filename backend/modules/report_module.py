"""Excel scorecard export (openpyxl)."""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="3C2CDA")
HEADER_FONT = Font(color="FFFFFF", bold=False)


def _write_sheet(ws, headers: list[str], rows: list[list]) -> None:
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center")
    for row in rows:
        ws.append(row)
    for idx, header in enumerate(headers, start=1):
        width = max(len(str(header)), *(len(str(r[idx - 1])) if idx - 1 < len(r) and r[idx - 1] is not None else 0 for r in rows)) if rows else len(header)
        ws.column_dimensions[get_column_letter(idx)].width = min(max(12, width + 2), 60)
    ws.freeze_panes = "A2"


def build_assessment_workbook(
    *,
    scorecards: list[list],
    explanations: list[list],
    prompt_log: list[list],
    token_analytics: list[list],
    integrity: list[list],
    summary: list[list],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Scorecards"
    _write_sheet(ws, ["Candidate", "Email", "Status", "Total /100", "Prompt Quality /40", "Prompt Improvement /10",
                      "Test Cases /30", "Debug Tests /20", "Tokens Used", "Token Budget", "Budget Used %",
                      "Tokens Saved %", "Prompts", "Time Taken (min)", "Reviewed By", "Decision", "Reviewer Notes"], scorecards)
    _write_sheet(wb.create_sheet("Score Explanations"), ["Candidate", "Component", "Criterion", "Earned", "Max", "Evidence"], explanations)
    _write_sheet(wb.create_sheet("Prompt Log"), ["Candidate", "#", "Phase", "Prompt", "Input Tokens", "Output Tokens", "Cached", "Reasoning",
                                                  "Naive Tokens", "Similarity to Prev", "Hints", "Provider", "Time"], prompt_log)
    _write_sheet(wb.create_sheet("Token Analytics"), ["Candidate", "Tokens Used", "Budget", "Used %", "Naive Tokens", "Saved %",
                                                      "Cost USD", "Total Score", "Efficiency (score per 1k tokens)"], token_analytics)
    _write_sheet(wb.create_sheet("Integrity"), ["Candidate", "Event", "Details", "Time"], integrity)
    _write_sheet(wb.create_sheet("Summary"), ["Metric", "Value"], summary)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
