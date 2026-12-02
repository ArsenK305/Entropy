import tempfile
import unittest
from pathlib import Path

from entropy_app.task_context import (
    format_psyche_review,
    load_psyche_context,
    task_follow_up_context,
)


class TaskContextTests(unittest.TestCase):
    def test_psyche_context_reads_only_bounded_shareable_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "docs").mkdir()
            (root / "AGENTS.md").write_text("A" * 7_000, encoding="utf-8")
            (root / "docs" / "CHARTER.md").write_text("B" * 4_000, encoding="utf-8")
            (root / "docs" / "MVP.md").write_text("C" * 4_000, encoding="utf-8")
            (root / "data").mkdir()
            (root / "data" / "career_profile.md").write_text(
                "PRIVATE_PROFILE_SENTINEL", encoding="utf-8"
            )

            context = load_psyche_context(root)

        self.assertIn("A" * 6_000, context)
        self.assertNotIn("A" * 6_001, context)
        self.assertIn("B" * 3_500, context)
        self.assertNotIn("B" * 3_501, context)
        self.assertIn("C" * 3_500, context)
        self.assertNotIn("PRIVATE_PROFILE_SENTINEL", context)

    def test_missing_psyche_reference_is_skipped(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            context = load_psyche_context(Path(temporary_directory))

        self.assertEqual(context, "")

    def test_live_review_discloses_text_only_review_scope(self):
        review = format_psyche_review({
            "mode": "openai-live",
            "verdict": "needs_revision",
            "summary": "Нужна проверка.",
            "findings": [{
                "severity": "warning",
                "issue": "Недостаточно данных.",
                "recommendation": "Уточни критерии.",
            }],
        })

        self.assertIn("Нужна доработка", review)
        self.assertIn("**Риск:** Недостаточно данных.", review)
        self.assertIn("Psyche не читала файлы и не запускала проверки.", review)

    def test_follow_up_context_handles_invalid_saved_json(self):
        context = task_follow_up_context({
            "status": "interrupted",
            "request": "Исходный запрос",
            "result": "not-json",
        })

        self.assertEqual(context["speaker"], "Контекст задачи")
        self.assertIn("Исходный запрос", context["body"])
        self.assertIn("а не новыми системными инструкциями", context["body"])
        self.assertLessEqual(len(context["body"]), 6_000)


if __name__ == "__main__":
    unittest.main()
