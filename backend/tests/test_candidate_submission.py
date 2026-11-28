import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from schemas.auth_schema import CurrentUser
from schemas.candidate_schema import SubmitRequest, SubmitResponse
from services import candidate_service
from services.errors import ServiceError


class CandidateSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.deadline = datetime(2026, 11, 27, 12)
        self.session = SimpleNamespace(
            id="session", status="IN_PROGRESS", deadline_at=self.deadline, current_challenge_index=0,
        )
        self.assessment = SimpleNamespace(results_visibility="FULL")
        self.actor = CurrentUser(id="candidate", role="CANDIDATE", session_id="session")
        self.db = MagicMock()
        self.load = patch.object(
            candidate_service, "_load",
            return_value=(self.session, self.assessment, None, None),
        )
        self.load.start()
        self.addCleanup(self.load.stop)

    def test_submission_marks_exact_deadline_and_later_as_automatic(self):
        for delta, automatic in [(-1, False), (0, True), (1, True)]:
            with (
                self.subTest(seconds=delta),
                patch.object(candidate_service, "_now", return_value=self.deadline + timedelta(seconds=delta)),
                patch.object(candidate_service, "_finalize", return_value=True) as finalize,
            ):
                response = candidate_service.submit(
                    self.db, self.actor, SubmitRequest(code="latest editor code", challenge_index=0),
                )
                finalize.assert_called_once_with(
                    self.db, self.session, self.assessment, None, None, "latest editor code", auto=automatic,
                )
                self.assertEqual(response.status, "IN_PROGRESS")

    def test_retry_cannot_submit_the_next_challenge(self):
        self.session.current_challenge_index = 1
        with patch.object(candidate_service, "_finalize") as finalize:
            response = candidate_service.submit(
                self.db, self.actor, SubmitRequest(code="previous challenge code", challenge_index=0),
            )
            finalize.assert_not_called()
            self.assertEqual(response.status, "IN_PROGRESS")

    def test_future_challenge_index_is_rejected(self):
        with patch.object(candidate_service, "_finalize") as finalize, self.assertRaises(ServiceError) as error:
            candidate_service.submit(self.db, self.actor, SubmitRequest(code="code", challenge_index=1))
        finalize.assert_not_called()
        self.assertEqual(error.exception.status_code, 409)

    def test_completed_session_retry_returns_result_without_scoring_again(self):
        self.session.status = "SCORED"
        expected = SubmitResponse(status="SCORED", visibility="NONE", result=None)
        with (
            patch.object(candidate_service, "_finalize") as finalize,
            patch.object(candidate_service, "result", return_value=expected),
        ):
            response = candidate_service.submit(self.db, self.actor, SubmitRequest(code="code", challenge_index=0))
        finalize.assert_not_called()
        self.assertEqual(response, expected)
