import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sqlalchemy.orm import Session

from schemas.auth_schema import CurrentUser
from schemas.candidate_schema import CustomRunRequest
from services import candidate_service
from services.errors import ServiceError
from tests.test_sandbox_isolation import SandboxTestCase


class CustomInputTests(SandboxTestCase):
    def run_custom(self, code, args, language="python"):
        db = MagicMock(spec=Session)
        session = SimpleNamespace(current_code=code, selected_language=language)
        challenge = SimpleNamespace(language=language, entrypoint="f")
        org = SimpleNamespace(entitlement=None)
        actor = CurrentUser(id="candidate", role="CANDIDATE", session_id="session")
        with (
            patch.object(candidate_service, "_load", return_value=(session, None, challenge, org)),
            patch.object(candidate_service, "_ensure_active") as active,
            patch.object(candidate_service.db_ops, "save") as save,
        ):
            result = candidate_service.run_custom(db, actor, CustomRunRequest(code=code, args=args))
            active.assert_called_once()
            save.assert_not_called()
            db.add.assert_not_called()
            db.commit.assert_not_called()
            return result

    def test_custom_list_arguments_return_output_without_scored_run(self):
        result = self.run_custom("def f(values):\n    return sum(values)", [[1, 2, 3]])

        self.assertEqual(result.actual, 6)
        self.assertIsNone(result.error)

    def test_null_return_is_successful_output(self):
        result = self.run_custom("def f():\n    return None", [])

        self.assertIsNone(result.actual)
        self.assertIsNone(result.error)

    def test_custom_input_runtime_failure_is_reported(self):
        result = self.run_custom("def f(value):\n    return 1 / value", [0])

        self.assertIsNone(result.actual)
        self.assertIn("ZeroDivisionError", result.error)

    def test_non_python_custom_execution_is_rejected(self):
        with self.assertRaises(ServiceError) as error:
            self.run_custom("function f() {}", [], language="javascript")

        self.assertEqual(error.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
