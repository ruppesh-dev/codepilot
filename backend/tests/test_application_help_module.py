import unittest

from modules.application_help_module import SCOPE_REFUSAL, is_application_question, offline_answer


class ApplicationHelpModuleTests(unittest.TestCase):
    def test_application_usage_question_gets_scoped_answer(self):
        question = "How do I log in?"

        self.assertTrue(is_application_question(question))
        self.assertIn("invitation link", offline_answer(question))

    def test_candidate_access_code_questions_are_not_mistaken_for_coding_help(self):
        question = "How do I fix my access code?"

        self.assertTrue(is_application_question(question))
        self.assertIn("access code", offline_answer(question))

    def test_preflight_and_proctor_questions_are_answered(self):
        self.assertIn("Preflight", offline_answer("What is preflight?"))
        self.assertIn("warning", offline_answer("What happens after three warnings?").casefold())
        self.assertIn("debug", offline_answer("How does the debug round work?").casefold())

    def test_unrelated_question_is_refused(self):
        question = "What is the capital of France?"

        self.assertFalse(is_application_question(question))
        self.assertEqual(SCOPE_REFUSAL, offline_answer(question))

    def test_coding_help_is_refused_even_when_framed_as_assessment_question(self):
        question = "How do I solve the coding challenge in this assessment?"

        self.assertFalse(is_application_question(question))
        self.assertEqual(SCOPE_REFUSAL, offline_answer(question))

    def test_code_help_is_refused_even_when_about_running_tests(self):
        question = "How do I run tests on my function?"

        self.assertFalse(is_application_question(question))
        self.assertEqual(SCOPE_REFUSAL, offline_answer(question))

    def test_programming_topic_is_refused_when_mentioned_with_assessment(self):
        question = "Explain recursion for this assessment."

        self.assertFalse(is_application_question(question))
        self.assertEqual(SCOPE_REFUSAL, offline_answer(question))


if __name__ == "__main__":
    unittest.main()
