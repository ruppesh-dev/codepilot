import unittest
from unittest.mock import MagicMock

from sqlalchemy.orm import Session

from db_operations.models import AssessmentSession, Prompt
from services.candidate_service import _meter


class PromptHistoryTests(unittest.TestCase):
    def test_history_reports_sizes_and_usage_without_message_content(self):
        session = AssessmentSession(id="test", tokens_used=45, token_budget=1000, tokens_saved=0)
        prompts = [
            Prompt(seq=1, phase="BUILD", text="Private prompt\nwith details",
                   response_text="Private answer", input_tokens=20, output_tokens=10, cached_tokens=0),
            Prompt(seq=2, phase="DEBUG", text="  Another   prompt  ",
                   response_text="Another private answer", input_tokens=10, output_tokens=5, cached_tokens=0),
        ]

        meter = _meter(MagicMock(spec=Session), session, prompts)

        self.assertEqual(meter.series, [
            {"seq": 1, "phase": "BUILD", "characters": 27, "words": 4,
             "input_tokens": 20, "output_tokens": 10, "tokens": 30, "cumulative": 30},
            {"seq": 2, "phase": "DEBUG", "characters": 20, "words": 2,
             "input_tokens": 10, "output_tokens": 5, "tokens": 15, "cumulative": 45},
        ])
        serialized = meter.model_dump_json()
        self.assertNotIn("Private", serialized)
        self.assertNotIn("Another", serialized)

    def test_history_is_empty_before_first_prompt(self):
        session = AssessmentSession(id="test", tokens_used=0, token_budget=1000, tokens_saved=0)

        meter = _meter(MagicMock(spec=Session), session, [])

        self.assertEqual(meter.series, [])


if __name__ == "__main__":
    unittest.main()
