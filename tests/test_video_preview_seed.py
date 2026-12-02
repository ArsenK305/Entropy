import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

from entropy_app.database import create_database_engine
from entropy_app.store import Store
from scripts.seed_video_preview import (
    DEMO_ACTION_ITEM_ID,
    DEMO_ACTION_ITEM_TITLE,
    DEMO_APPLICATIONS,
    DEMO_WORKFLOW_CONVERSATION_ID,
    preview_database_path,
    seed_preview_database,
    seed_preview_workflow,
)
from tests.database_support import copy_migrated_database


class VideoPreviewSeedTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.project_root = Path(self.temp_dir.name)
        preview_dir = self.project_root / "tmp"
        preview_dir.mkdir()
        self.database_path = copy_migrated_database(preview_dir, "video_preview_synthetic_test.db")

    def test_seed_is_idempotent_and_records_only_synthetic_applications(self):
        created_count = seed_preview_database(self.database_path, self.project_root)
        repeated_created_count = seed_preview_database(self.database_path, self.project_root)
        engine = create_database_engine(f"sqlite:///{self.database_path.as_posix()}")
        self.addCleanup(engine.dispose)
        store = Store(engine)

        applications = store.list_career_applications(limit=200)
        self.assertEqual(created_count, 3)
        self.assertEqual(repeated_created_count, 0)
        self.assertEqual(len(applications), 3)
        self.assertEqual(
            {application["status"] for application in applications},
            {"interview", "applied", "preparing"},
        )
        self.assertTrue(all("вымышлены" in application["notes"] for application in applications))
        northstar = next(
            application for application in applications
            if application["company"] == "Northstar Demo"
        )
        self.assertEqual(northstar["contact_name"], "Демо-рекрутер")
        self.assertEqual(northstar["contact_email"], "recruiter@example.com")
        action_items = store.list_career_application_action_items(northstar["id"])
        self.assertEqual(len(action_items), 1)
        self.assertEqual(action_items[0]["id"], DEMO_ACTION_ITEM_ID)
        self.assertEqual(action_items[0]["title"], DEMO_ACTION_ITEM_TITLE)
        self.assertEqual(action_items[0]["status"], "planned")
        self.assertEqual(action_items[0]["due_date"], (date.today() + timedelta(days=1)).isoformat())
        self.assertEqual(
            {application["company"]: application["interest_rating"] for application in applications},
            {"Northstar Demo": 5, "Orbit Demo": 4, "Fieldnote Demo": 3},
        )
        expected_status_history = {
            "Northstar Demo": ["preparing", "applied", "interview"],
            "Orbit Demo": ["preparing", "applied"],
            "Fieldnote Demo": ["preparing"],
        }
        for application in applications:
            self.assertEqual(str(UUID(application["id"])), application["id"])
            activity = list(reversed(store.list_career_application_activity(application["id"])))
            self.assertEqual(activity[0]["event_type"], "created")
            self.assertEqual(
                [event["to_value"] for event in activity if event["event_type"] == "status_changed"],
                expected_status_history[application["company"]],
            )

    def test_preview_path_guard_rejects_primary_and_rehearsal_databases(self):
        primary_path = self.project_root / "entropy.db"
        primary_path.write_text("preserve", encoding="utf-8")
        rehearsal_path = self.project_root / "tmp" / "video_rehearsal.db"
        rehearsal_path.touch()
        legacy_preview_path = self.project_root / "tmp" / "video_preview_legacy.db"
        legacy_preview_path.touch()

        with self.assertRaisesRegex(ValueError, "outside"):
            preview_database_path(str(primary_path), self.project_root)
        with self.assertRaisesRegex(ValueError, "video_preview_"):
            preview_database_path(str(rehearsal_path), self.project_root)
        with self.assertRaisesRegex(ValueError, "video_preview_synthetic_"):
            preview_database_path(str(legacy_preview_path), self.project_root)
        self.assertEqual(primary_path.read_text(encoding="utf-8"), "preserve")

    def test_reseeding_does_not_overwrite_a_users_changed_demo_stage(self):
        seed_preview_database(self.database_path, self.project_root)
        engine = create_database_engine(f"sqlite:///{self.database_path.as_posix()}")
        self.addCleanup(engine.dispose)
        store = Store(engine)
        application_id = DEMO_APPLICATIONS[0]["id"]

        store.update_career_application(application_id, {"status": "saved"})
        event_count_before_reseed = len(store.list_career_application_activity(application_id))
        self.assertEqual(seed_preview_database(self.database_path, self.project_root), 0)

        application = next(
            item for item in store.list_career_applications(limit=200)
            if item["id"] == application_id
        )
        self.assertEqual(application["status"], "saved")
        self.assertEqual(
            len(store.list_career_application_activity(application_id)),
            event_count_before_reseed,
        )

    def test_reseeding_does_not_restore_or_overwrite_a_changed_next_step(self):
        seed_preview_database(self.database_path, self.project_root)
        engine = create_database_engine(f"sqlite:///{self.database_path.as_posix()}")
        self.addCleanup(engine.dispose)
        store = Store(engine)
        application_id = DEMO_APPLICATIONS[0]["id"]

        store.update_career_application_action_item(
            application_id,
            DEMO_ACTION_ITEM_ID,
            {"title": "Пользовательский шаг", "due_date": "2026-12-03"},
        )
        store.update_career_application_action_item_status(
            application_id,
            DEMO_ACTION_ITEM_ID,
            "completed",
        )
        self.assertEqual(seed_preview_database(self.database_path, self.project_root), 0)

        action_items = store.list_career_application_action_items(application_id)
        self.assertEqual(len(action_items), 1)
        self.assertEqual(action_items[0]["title"], "Пользовательский шаг")
        self.assertEqual(action_items[0]["due_date"], "2026-12-03")
        self.assertEqual(action_items[0]["status"], "completed")

    def test_seeded_workflow_is_completed_synthetic_and_idempotent(self):
        self.assertTrue(seed_preview_workflow(self.database_path, self.project_root))
        self.assertFalse(seed_preview_workflow(self.database_path, self.project_root))

        engine = create_database_engine(f"sqlite:///{self.database_path.as_posix()}")
        self.addCleanup(engine.dispose)
        store = Store(engine)
        conversation = store.get_conversation(DEMO_WORKFLOW_CONVERSATION_ID)
        self.assertIsNotNone(conversation)
        self.assertEqual(conversation["title"], "Демо: путь задачи через агентов")

        tasks = [
            task for task in store.list_tasks()
            if task["conversation_id"] == DEMO_WORKFLOW_CONVERSATION_ID
        ]
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "completed")
        self.assertEqual(tasks[0]["review_status"], "completed")

        result = json.loads(store.get_task(tasks[0]["id"])["result"])
        self.assertEqual(result["psyche_review"]["mode"], "local-demo")
        self.assertNotIn("файлы проекта не читались", result["psyche_review"]["summary"])
        self.assertIn("файлы проекта этим шагом не менялись", result["developer_result"])

        task_actors = {event["actor"] for event in store.list_events(tasks[0]["id"])}
        self.assertTrue({"Entropy", "Veltrics", "Psyche"}.issubset(task_actors))
        transcript_speakers = {
            message["speaker"]
            for message in store.list_conversation_messages(DEMO_WORKFLOW_CONVERSATION_ID)
        }
        self.assertTrue({"Kars", "Entropy", "Psyche"}.issubset(transcript_speakers))

        observability_events = store.list_observability_events()
        self.assertTrue(any(event["event_type"] == "agent.review.started" for event in observability_events))
        self.assertTrue(any(event["event_type"] == "agent.review.completed" for event in observability_events))

    def test_demo_check_restart_hint_reuses_the_selected_preview_database(self):
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "check_demo.ps1"
        script = script_path.read_text(encoding="utf-8")

        self.assertIn("$backendUri.Port -ge 8800", script)
        self.assertIn("$frontendUri = [uri]$FrontendBaseUrl", script)
        self.assertIn(
            "-Port $($backendUri.Port) -FrontendPort $($frontendUri.Port) -ReuseLatest",
            script,
        )

    def test_preview_launcher_uses_documented_ports_and_preflights_both(self):
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "start_video_preview.ps1"
        script = script_path.read_text(encoding="utf-8-sig")

        self.assertIn("[int]$Port = 8810", script)
        self.assertIn("[int]$FrontendPort = 5210", script)
        self.assertIn("foreach ($checkedPort in @($Port, $FrontendPort | Select-Object -Unique))", script)
        self.assertIn("Get-NetTCPConnection -State Listen -LocalPort $checkedPort", script)
        preflight_position = script.index("Get-NetTCPConnection -State Listen -LocalPort $checkedPort")
        migration_position = script.index("& $pythonPath -m alembic upgrade head")
        self.assertLess(preflight_position, migration_position)

    def test_preview_launcher_uses_unique_synthetic_private_context_files(self):
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "start_video_preview.ps1"
        script = script_path.read_text(encoding="utf-8-sig")

        self.assertIn("$previewContextDirectory", script)
        self.assertIn("$previewContextDirectory = Join-Path $rehearsalDir", script)
        self.assertIn('"{0}_context_{1}" -f', script)
        self.assertIn("[guid]::NewGuid()", script)
        self.assertIn("if (Test-Path -LiteralPath $previewContextDirectory)", script)
        self.assertIn("ENTROPY_CONTEXT_DATA_DIR = $previewContextDirectory", script)
        self.assertIn("'entropy_memory.md' = 'Синтетическая память", script)
        self.assertIn("'career_profile.md' = 'Синтетический профиль", script)
        self.assertIn("[System.IO.File]::WriteAllText($contextFilePath", script)
        self.assertNotIn("if (-not (Test-Path -LiteralPath $contextFilePath", script)
        self.assertNotIn("Copy-Item", script)

    def test_synthetic_preview_does_not_inherit_the_personal_auth_gate(self):
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "start_video_preview.ps1"
        script = script_path.read_text(encoding="utf-8-sig")

        self.assertIn("ENTROPY_AUTH_ENABLED = '0'", script)
        self.assertIn("ENTROPY_AUTH_COOKIE_SECURE = '0'", script)
        self.assertIn("ENTROPY_HOST = '127.0.0.1'", script)


if __name__ == "__main__":
    unittest.main()
