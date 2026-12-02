import json
import unittest
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from entropy_app.database import create_database_engine
from entropy_app.store import CONVERSATION_CONTEXT_MESSAGE_LIMIT, IdempotencyConflict, Store, now
from tests.database_support import copy_migrated_database, temporary_test_directory


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = temporary_test_directory("store-")
        self.addCleanup(self.temp_dir.cleanup)
        self.database_path = copy_migrated_database(self.temp_dir.name, "entropy.db")
        database_url = f"sqlite:///{self.database_path.as_posix()}"
        self.engine = create_database_engine(database_url)
        self.addCleanup(self.engine.dispose)
        self.store = Store(self.engine)

    def test_store_timestamps_preserve_subsecond_ordering(self):
        self.assertRegex(
            now(),
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$",
        )

        self.store.ensure_conversation("timestamp-order", "Timestamp ordering")
        with patch(
            "entropy_app.store.now",
            side_effect=(
                "2026-11-15T10:00:00.000001+00:00",
                "2026-11-15T10:00:00.000002+00:00",
            ),
        ):
            self.store.create_turn("older-turn", "timestamp-order", "Earlier request")
            self.store.create_turn("newer-turn", "timestamp-order", "Later request")

        turns = self.store.list_recent_turns()
        self.assertEqual(turns[0]["id"], "newer-turn")

    def test_chat_submission_persists_message_and_turn_atomically(self):
        self.store.create_chat_turn(
            "first-turn",
            "atomic-chat",
            "First request",
            "Atomic chat",
        )

        with self.engine.connect() as connection:
            message_count_before = connection.execute(
                text("SELECT COUNT(*) FROM messages WHERE conversation_id=:id"),
                {"id": "atomic-chat"},
            ).scalar_one()

        with self.assertRaises(IntegrityError):
            self.store.create_chat_turn(
                "first-turn",
                "atomic-chat",
                "This message must roll back",
                "Changed title must roll back",
            )

        messages = self.store.list_conversation_messages("atomic-chat")
        turns = [
            turn
            for turn in self.store.list_recent_turns()
            if turn["conversation_id"] == "atomic-chat"
        ]
        conversation = self.store.get_conversation("atomic-chat")
        self.assertEqual(len(messages), message_count_before)
        self.assertEqual([message["body"] for message in messages], ["First request"])
        self.assertEqual([turn["id"] for turn in turns], ["first-turn"])
        self.assertEqual(conversation["title"], "Atomic chat")

    def test_chat_turn_result_returns_status_and_reply_without_request_text(self):
        self.store.create_chat_turn(
            "turn-result-0001",
            "turn-result-chat",
            "Sensitive vacancy text",
            "Turn result",
        )
        pending = self.store.get_chat_turn_result("turn-result-0001")
        self.assertEqual(pending["status"], "thinking")
        self.assertIsNone(pending["reply"])
        self.assertNotIn("request", pending)

        self.store.complete_chat_turn(
            "turn-result-0001",
            "turn-result-chat",
            "Career analysis is ready.",
        )
        complete = self.store.get_chat_turn_result("turn-result-0001")
        self.assertEqual(complete["status"], "completed")
        self.assertEqual(complete["reply"], "Career analysis is ready.")
        self.assertNotIn("request", complete)

    def test_oversized_chat_job_payload_rolls_back_submission_and_leaves_request_id_available(self):
        job_payload = {
            "workspace": "general",
            "output_token_limits": {},
            "follow_up_task_id": None,
            "runtime": {},
        }

        with self.assertRaisesRegex(ValueError, "payload exceeds the configured limit"):
            self.store.create_chat_turn(
                "oversized-turn",
                "oversized-conversation",
                "Request whose job cannot be queued",
                "Oversized chat",
                client_request_id="oversized-request",
                job_payload={**job_payload, "extra": "x" * 8_192},
            )

        self.assertIsNone(self.store.get_conversation("oversized-conversation"))
        self.assertEqual(self.store.list_conversation_messages("oversized-conversation"), [])
        self.assertIsNone(self.store.get_chat_turn_by_request_id("oversized-request"))
        with self.engine.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM assistant_turns WHERE id='oversized-turn'")
                ).scalar_one(),
                0,
            )
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM chat_turn_jobs WHERE turn_id='oversized-turn'")
                ).scalar_one(),
                0,
            )

        turn_id = self.store.create_chat_turn(
            "oversized-turn",
            "oversized-conversation",
            "Request whose job can be queued",
            "Oversized chat",
            client_request_id="oversized-request",
            job_payload=job_payload,
        )

        self.assertEqual(turn_id, "oversized-turn")
        self.assertEqual(
            self.store.get_chat_turn_by_request_id("oversized-request")["job_payload"],
            job_payload,
        )

    def test_chat_submission_persists_and_claims_its_background_job_once(self):
        job_payload = {
            "version": 1,
            "workspace": "career",
            "output_token_limits": {"entropy": 900, "veltrics": 700, "psyche": 500},
            "follow_up_task_id": None,
            "runtime": {"mode": "live", "entropy_model": "model-a", "veltrics_model": "model-b"},
        }
        self.store.create_chat_turn(
            "queued-turn",
            "queued-conversation",
            "Prepare a response",
            "Queued conversation",
            job_payload=job_payload,
        )

        queued_jobs = self.store.list_queued_chat_turn_jobs()
        self.assertEqual(len(queued_jobs), 1)
        self.assertEqual(queued_jobs[0]["turn_id"], "queued-turn")
        self.assertEqual(json.loads(queued_jobs[0]["payload"]), job_payload)
        self.assertTrue(self.store.claim_chat_turn_job("queued-turn"))
        self.assertFalse(self.store.claim_chat_turn_job("queued-turn"))

        self.store.set_turn_status("queued-turn", "completed")
        self.assertTrue(self.store.finish_chat_turn_job("queued-turn", "completed"))
        self.assertFalse(self.store.finish_chat_turn_job("queued-turn", "completed"))
        with self.engine.connect() as connection:
            status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id='queued-turn'")
            ).scalar_one()
        self.assertEqual(status, "completed")

    def test_recent_turns_include_queue_status_and_position(self):
        queued_payload = {"version": 1}
        timestamps = (
            "2026-11-23T10:00:00.000001+00:00",
            "2026-11-23T10:00:00.000001+00:00",
            "2026-11-23T10:00:00.000003+00:00",
        )
        with patch("entropy_app.chat_turn_store.now", side_effect=timestamps):
            self.store.create_chat_turn(
                "queue-first-turn",
                "queue-first-conversation",
                "First queued request",
                "First queue entry",
                job_payload=queued_payload,
            )
            self.store.create_chat_turn(
                "queue-second-turn",
                "queue-second-conversation",
                "Second queued request",
                "Second queue entry",
                job_payload=queued_payload,
            )
            self.store.create_chat_turn(
                "queue-running-turn",
                "queue-running-conversation",
                "Running request",
                "Running entry",
                job_payload=queued_payload,
            )
        self.assertTrue(self.store.claim_chat_turn_job("queue-running-turn"))
        self.store.ensure_conversation("legacy-conversation", "Legacy conversation")
        self.store.create_turn("legacy-turn", "legacy-conversation", "Legacy request")

        turns = {turn["id"]: turn for turn in self.store.list_recent_turns()}

        self.assertEqual(turns["queue-first-turn"]["job_status"], "queued")
        self.assertEqual(turns["queue-first-turn"]["queue_position"], 1)
        self.assertEqual(turns["queue-second-turn"]["job_status"], "queued")
        self.assertEqual(turns["queue-second-turn"]["queue_position"], 2)
        self.assertEqual(turns["queue-running-turn"]["job_status"], "running")
        self.assertIsNone(turns["queue-running-turn"]["queue_position"])
        self.assertIsNone(turns["legacy-turn"]["job_status"])
        self.assertIsNone(turns["legacy-turn"]["queue_position"])

    def test_simple_chat_completion_atomically_finishes_reply_turn_and_job(self):
        turn_id = "simple-completion-turn"
        conversation_id = "simple-completion-conversation"
        self.store.create_chat_turn(
            turn_id,
            conversation_id,
            "Find useful information",
            "New conversation",
            job_payload={"version": 1},
        )
        self.assertTrue(self.store.claim_chat_turn_job(turn_id))

        self.store.complete_chat_turn(
            turn_id,
            conversation_id,
            "Here is the answer.",
            title="  Useful   conversation  ",
        )

        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        messages = self.store.list_conversation_messages(conversation_id)
        conversation = self.store.get_conversation(conversation_id)
        with self.engine.connect() as connection:
            job_status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id=:turn_id"),
                {"turn_id": turn_id},
            ).scalar_one()
        self.assertEqual(turn["status"], "completed")
        self.assertEqual(messages[-1]["body"], "Here is the answer.")
        self.assertEqual(conversation["title"], "Useful conversation")
        self.assertEqual(job_status, "completed")

    def test_simple_chat_completion_rolls_back_turn_when_reply_cannot_be_inserted(self):
        turn_id = "simple-completion-rollback-turn"
        conversation_id = "simple-completion-rollback-conversation"
        self.store.create_chat_turn(
            turn_id,
            conversation_id,
            "Find useful information",
            "New conversation",
            job_payload={"version": 1},
        )
        self.assertTrue(self.store.claim_chat_turn_job(turn_id))
        with self.engine.begin() as connection:
            connection.execute(text("""
                CREATE TRIGGER reject_chat_reply
                BEFORE INSERT ON messages
                WHEN NEW.speaker = 'Entropy'
                BEGIN SELECT RAISE(ABORT, 'simulated reply storage failure'); END
            """))

        with self.assertRaises(IntegrityError):
            self.store.complete_chat_turn(
                turn_id,
                conversation_id,
                "This reply must roll back.",
                title="This title must roll back",
            )

        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        messages = self.store.list_conversation_messages(conversation_id)
        conversation = self.store.get_conversation(conversation_id)
        with self.engine.connect() as connection:
            job_status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id=:turn_id"),
                {"turn_id": turn_id},
            ).scalar_one()
        self.assertEqual(turn["status"], "thinking")
        self.assertEqual([message["speaker"] for message in messages], ["Kars"])
        self.assertEqual(conversation["title"], "New conversation")
        self.assertEqual(job_status, "running")

    def test_chat_job_insert_failure_rolls_back_user_message_and_turn(self):
        with self.engine.begin() as connection:
            connection.execute(text("""
                CREATE TRIGGER reject_chat_turn_job
                BEFORE INSERT ON chat_turn_jobs
                BEGIN SELECT RAISE(ABORT, 'simulated queue storage failure'); END
            """))

        with self.assertRaises(IntegrityError):
            self.store.create_chat_turn(
                "queue-rollback-turn",
                "queue-rollback-conversation",
                "This request must not be accepted",
                "Queue rollback",
                job_payload={"version": 1},
            )

        self.assertIsNone(self.store.get_conversation("queue-rollback-conversation"))
        self.assertEqual(
            self.store.list_conversation_messages("queue-rollback-conversation"),
            [],
        )
        self.assertFalse(
            any(turn["id"] == "queue-rollback-turn" for turn in self.store.list_recent_turns())
        )

    def test_startup_interrupts_running_jobs_but_preserves_unstarted_jobs(self):
        self.store.create_chat_turn(
            "queued-recovery-turn",
            "queued-recovery-conversation",
            "Not started",
            "Recovery",
            job_payload={"version": 1},
        )
        self.store.create_chat_turn(
            "running-recovery-turn",
            "running-recovery-conversation",
            "Already started",
            "Recovery",
            job_payload={"version": 1},
        )
        self.assertTrue(self.store.claim_chat_turn_job("running-recovery-turn"))
        self.store.create_chat_turn(
            "completed-recovery-turn",
            "completed-recovery-conversation",
            "Finished before process exit",
            "Recovery",
            job_payload={"version": 1},
        )
        self.assertTrue(self.store.claim_chat_turn_job("completed-recovery-turn"))
        self.store.set_turn_status("completed-recovery-turn", "completed")
        self.store.create_chat_turn(
            "legacy-recovery-turn",
            "legacy-recovery-conversation",
            "Created before durable jobs",
            "Recovery",
        )

        interrupted = self.store.interrupt_incomplete_work()

        self.assertEqual(set(interrupted["turns"]), {
            "running-recovery-turn",
            "legacy-recovery-turn",
        })
        statuses = {
            turn["id"]: turn["status"]
            for turn in self.store.list_recent_turns()
            if turn["id"] in {
                "queued-recovery-turn",
                "running-recovery-turn",
                "completed-recovery-turn",
                "legacy-recovery-turn",
            }
        }
        self.assertEqual(statuses, {
            "queued-recovery-turn": "thinking",
            "running-recovery-turn": "interrupted",
            "completed-recovery-turn": "completed",
            "legacy-recovery-turn": "interrupted",
        })
        with self.engine.connect() as connection:
            jobs = dict(connection.execute(text(
                "SELECT turn_id, status FROM chat_turn_jobs"
            )).all())
        self.assertEqual(jobs, {
            "queued-recovery-turn": "queued",
            "running-recovery-turn": "interrupted",
            "completed-recovery-turn": "completed",
        })

    def test_runtime_mismatch_interrupts_a_queued_job_with_an_explanation(self):
        self.store.create_chat_turn(
            "runtime-change-turn",
            "runtime-change-conversation",
            "Do not run under a different model configuration",
            "Runtime change",
            job_payload={"version": 1},
        )

        self.assertTrue(
            self.store.interrupt_queued_chat_turn_job(
                "runtime-change-turn",
                "RuntimeConfigurationChanged",
            )
        )
        turn = next(
            item for item in self.store.list_recent_turns()
            if item["id"] == "runtime-change-turn"
        )
        messages = self.store.list_conversation_messages("runtime-change-conversation")
        with self.engine.connect() as connection:
            status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id='runtime-change-turn'")
            ).scalar_one()
        self.assertEqual(status, "interrupted")
        self.assertEqual(turn["status"], "interrupted")
        self.assertIn("Настройки модели изменились", messages[-1]["body"])

    def test_chat_submission_reuses_a_turn_for_the_same_client_request_id(self):
        original_job_payload = {
            "version": 1,
            "workspace": "general",
            "output_token_limits": {"entropy": 1200, "veltrics": 800, "psyche": 600},
            "follow_up_task_id": None,
            "runtime": {"model": "model-before-restart"},
        }
        first_turn_id = self.store.create_chat_turn(
            "client-turn-1",
            "retry-chat",
            "Same user request",
            "Retry chat",
            client_request_id="client-request-1",
            job_payload=original_job_payload,
        )
        replayed_turn_id = self.store.create_chat_turn(
            "client-turn-2",
            "retry-chat",
            "Same user request",
            "Retry chat",
            client_request_id="client-request-1",
            job_payload={
                **original_job_payload,
                "version": 2,
                "timezone_offset_minutes": None,
                "runtime": {"model": "model-after-restart"},
            },
        )

        messages = self.store.list_conversation_messages("retry-chat")
        turns = [
            turn
            for turn in self.store.list_recent_turns()
            if turn["conversation_id"] == "retry-chat"
        ]
        self.assertEqual(first_turn_id, "client-turn-1")
        self.assertEqual(replayed_turn_id, first_turn_id)
        self.assertEqual([message["speaker"] for message in messages], ["Kars"])
        self.assertEqual([turn["id"] for turn in turns], [first_turn_id])
        self.assertEqual(messages[0]["client_request_id"], "client-request-1")
        self.assertEqual(len(self.store.list_queued_chat_turn_jobs()), 1)
        self.assertEqual(
            self.store.get_chat_turn_by_request_id("client-request-1")["job_payload"],
            original_job_payload,
        )

    def test_chat_request_id_cannot_be_reused_with_different_job_settings(self):
        base_payload = {
            "version": 1,
            "workspace": "general",
            "output_token_limits": {"entropy": 1200, "veltrics": 800, "psyche": 600},
            "follow_up_task_id": None,
            "runtime": {"model": "test-model"},
        }
        changed_payloads = [
            {
                **base_payload,
                "workspace": "career",
            },
            {
                **base_payload,
                "output_token_limits": {"entropy": 900, "veltrics": 800, "psyche": 600},
            },
            {
                **base_payload,
                "follow_up_task_id": "follow-up-task",
            },
            {
                **base_payload,
                "version": 2,
                "timezone_offset_minutes": -300,
            },
        ]

        for index, changed_payload in enumerate(changed_payloads, start=1):
            request_id = f"settings-request-{index}"
            conversation_id = f"settings-chat-{index}"
            self.store.create_chat_turn(
                f"settings-turn-{index}",
                conversation_id,
                "Same user request",
                "Settings chat",
                client_request_id=request_id,
                job_payload=base_payload,
            )

            with self.subTest(changed_payload=changed_payload):
                with self.assertRaises(IdempotencyConflict):
                    self.store.create_chat_turn(
                        f"changed-settings-turn-{index}",
                        conversation_id,
                        "Same user request",
                        "Settings chat",
                        client_request_id=request_id,
                        job_payload=changed_payload,
                    )

            messages = self.store.list_conversation_messages(conversation_id)
            self.assertEqual([message["body"] for message in messages], ["Same user request"])

    def test_timezone_retry_reuses_v2_job_and_conflicts_when_offset_changes(self):
        payload = {
            "version": 2,
            "workspace": "career",
            "output_token_limits": {"entropy": 1200, "veltrics": 800, "psyche": 600},
            "follow_up_task_id": None,
            "runtime": {"model": "test-model"},
            "timezone_offset_minutes": -300,
        }
        self.store.create_chat_turn(
            "timezone-turn", "timezone-chat", "Next action", "Plan",
            client_request_id="timezone-request", job_payload=payload,
        )
        repeated = self.store.create_chat_turn(
            "repeated-turn", "timezone-chat", "Next action", "Plan",
            client_request_id="timezone-request", job_payload=payload,
        )
        self.assertEqual(repeated, "timezone-turn")
        with self.assertRaises(IdempotencyConflict):
            self.store.create_chat_turn(
                "changed-turn", "timezone-chat", "Next action", "Plan",
                client_request_id="timezone-request",
                job_payload={**payload, "timezone_offset_minutes": 480},
            )
        self.assertEqual(len(self.store.list_conversation_messages("timezone-chat")), 1)
        self.assertEqual(
            self.store.get_chat_turn_by_request_id("timezone-request")["job_payload"], payload,
        )

    def test_chat_request_id_cannot_be_reused_for_different_content(self):
        self.store.create_chat_turn(
            "original-turn",
            "request-chat",
            "Original request",
            "Request chat",
            client_request_id="client-request-2",
        )

        with self.assertRaises(IdempotencyConflict):
            self.store.create_chat_turn(
                "different-turn",
                "request-chat",
                "Different request",
                "Request chat",
                client_request_id="client-request-2",
            )

        self.assertEqual(
            [message["body"] for message in self.store.list_conversation_messages("request-chat")],
            ["Original request"],
        )

    def test_chat_request_id_cannot_be_reused_for_another_conversation(self):
        self.store.create_chat_turn(
            "original-turn",
            "first-request-chat",
            "Same request",
            "First chat",
            client_request_id="client-request-3",
        )

        with self.assertRaises(IdempotencyConflict):
            self.store.create_chat_turn(
                "different-turn",
                "other-request-chat",
                "Same request",
                "Other chat",
                client_request_id="client-request-3",
            )

        self.assertIsNone(self.store.get_conversation("other-request-chat"))

    def test_failed_chat_worker_start_closes_turn_and_records_message_atomically(self):
        self.store.create_chat_turn(
            "worker-failed-turn",
            "worker-failed-conversation",
            "Retry this request",
            "Worker failure",
            job_payload={"version": 1},
        )

        recorded = self.store.fail_chat_turn_before_start(
            "worker-failed-turn",
            "worker-failed-conversation",
            "RuntimeError",
        )
        turn = next(
            item
            for item in self.store.list_recent_turns()
            if item["id"] == "worker-failed-turn"
        )
        messages = self.store.list_conversation_messages("worker-failed-conversation")

        self.assertTrue(recorded)
        self.assertEqual(turn["status"], "failed")
        self.assertEqual(turn["error"], "RuntimeError")
        with self.engine.connect() as connection:
            job_status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id='worker-failed-turn'")
            ).scalar_one()
        self.assertEqual(job_status, "failed")
        self.assertEqual([message["speaker"] for message in messages], ["Kars", "Entropy"])
        self.assertIn("не удалось запустить", messages[-1]["body"].lower())
        self.assertFalse(self.store.fail_chat_turn_before_start(
            "worker-failed-turn",
            "worker-failed-conversation",
            "RuntimeError",
        ))

        self.store.create_chat_turn(
            "completed-turn",
            "worker-failed-conversation",
            "Already finished",
            "Worker failure",
        )
        self.store.set_turn_status("completed-turn", "completed")
        self.assertFalse(self.store.fail_chat_turn_before_start(
            "completed-turn",
            "worker-failed-conversation",
            "RuntimeError",
        ))

    def test_failed_chat_turn_closes_turn_job_and_active_task_atomically(self):
        conversation_id = "failed-chat-conversation"
        turn_id = "failed-chat-turn"
        task_id = "failed-chat-task"
        self.store.create_chat_turn(
            turn_id,
            conversation_id,
            "Run a task",
            "Failure test",
            job_payload={"version": 1},
        )
        self.assertTrue(self.store.claim_chat_turn_job(turn_id))
        self.store.create_task(task_id, conversation_id, "Run a task")
        self.store.set_task_status(task_id, "planning")
        self.store.set_turn_status(turn_id, "delegating", task_id=task_id)

        recorded = self.store.fail_chat_turn(
            turn_id,
            conversation_id,
            "RuntimeError",
            "The task could not be completed.",
            task_id=task_id,
        )

        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        messages = self.store.list_conversation_messages(conversation_id)
        task = self.store.get_task(task_id)
        events = self.store.list_events(task_id)
        with self.engine.connect() as connection:
            job_status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id=:turn_id"),
                {"turn_id": turn_id},
            ).scalar_one()

        self.assertTrue(recorded)
        self.assertEqual(
            (turn["status"], turn["error"], turn["task_id"]),
            ("failed", "RuntimeError", task_id),
        )
        self.assertEqual(job_status, "failed")
        self.assertEqual(task["status"], "failed")
        self.assertEqual([message["speaker"] for message in messages], ["Kars", "Entropy"])
        self.assertEqual(messages[-1]["body"], "The task could not be completed.")
        self.assertIn(
            "Задача остановлена из-за ошибки типа RuntimeError",
            events[-1]["detail"],
        )
        self.assertFalse(
            self.store.fail_chat_turn(
                turn_id,
                conversation_id,
                "RuntimeError",
                "A duplicate error must not be recorded.",
                task_id=task_id,
            )
        )
        self.assertEqual(len(self.store.list_conversation_messages(conversation_id)), 2)

    def test_failed_chat_turn_rolls_back_if_error_reply_cannot_be_inserted(self):
        conversation_id = "failed-chat-rollback-conversation"
        turn_id = "failed-chat-rollback-turn"
        self.store.create_chat_turn(
            turn_id,
            conversation_id,
            "Run a task",
            "Failure rollback",
            job_payload={"version": 1},
        )
        with self.engine.begin() as db:
            db.execute(text("""
                CREATE TRIGGER reject_failed_chat_reply
                BEFORE INSERT ON messages
                WHEN NEW.turn_id = 'failed-chat-rollback-turn' AND NEW.speaker = 'Entropy'
                BEGIN SELECT RAISE(ABORT, 'simulated error-reply failure'); END
            """))

        with self.assertRaises(IntegrityError):
            self.store.fail_chat_turn(
                turn_id,
                conversation_id,
                "RuntimeError",
                "This failure reply must roll back.",
            )

        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        messages = self.store.list_conversation_messages(conversation_id)
        with self.engine.connect() as connection:
            job_status = connection.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id=:turn_id"),
                {"turn_id": turn_id},
            ).scalar_one()

        self.assertEqual(turn["status"], "thinking")
        self.assertIsNone(turn["error"])
        self.assertEqual(job_status, "queued")
        self.assertEqual([message["speaker"] for message in messages], ["Kars"])

    def test_failed_follow_up_does_not_reopen_a_completed_task(self):
        conversation_id = "failed-follow-up-conversation"
        turn_id = "failed-follow-up-turn"
        task_id = "completed-follow-up-task"
        self.store.ensure_conversation(conversation_id, "Completed follow-up")
        self.store.create_task(task_id, conversation_id, "Earlier work")
        self.store.set_task_status(task_id, "planning")
        self.store.set_task_status(task_id, "running")
        self.store.set_task_status(task_id, "completed")
        self.store.create_chat_turn(
            turn_id,
            conversation_id,
            "Review the completed work",
            "Follow-up",
            task_id=task_id,
        )

        recorded = self.store.fail_chat_turn(
            turn_id,
            conversation_id,
            "RuntimeError",
            "The follow-up could not be processed.",
            task_id=task_id,
        )

        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        task = self.store.get_task(task_id)
        messages = self.store.list_conversation_messages(conversation_id)
        self.assertTrue(recorded)
        self.assertEqual((turn["status"], turn["task_id"]), ("failed", task_id))
        self.assertEqual(task["status"], "completed")
        self.assertEqual(messages[-1]["body"], "The follow-up could not be processed.")
        self.assertEqual(self.store.list_events(task_id), [])

    def test_memory_source_preferences_are_scoped_and_upserted(self):
        self.assertEqual(self.store.list_memory_source_preferences("general"), {})
        self.assertEqual(self.store.list_memory_source_preferences("career"), {})

        self.store.set_memory_source_preference("career", "career-profile", True)
        self.store.set_memory_source_preference("general", "continuity-memory", False)
        self.store.set_memory_source_preference("career", "career-profile", False)

        self.assertEqual(self.store.list_memory_source_preferences("career"), {"career-profile": False})
        self.assertEqual(self.store.list_memory_source_preferences("general"), {"continuity-memory": False})

    def test_conversation_context_keeps_prior_agent_messages_and_excludes_current_turn(self):
        conversation_id = "conversation"
        self.store.ensure_conversation(conversation_id, "Context test")
        self.store.add_message(conversation_id, "Kars", "Earlier request", turn_id="previous")
        self.store.add_message(conversation_id, "Entropy", "Earlier answer", turn_id="previous")
        self.store.add_message(conversation_id, "Veltrics", "Earlier proposal", turn_id="previous")
        self.store.add_message(conversation_id, "Kars", "Current request", turn_id="current")

        context = self.store.list_conversation_context(conversation_id, "current")

        self.assertEqual([message["speaker"] for message in context], ["Kars", "Entropy", "Veltrics"])
        self.assertEqual(context[-1]["body"], "Earlier proposal")

    def test_conversation_context_uses_shared_default_message_limit(self):
        conversation_id = "bounded-context"
        self.store.ensure_conversation(conversation_id, "Bounded context")
        for index in range(CONVERSATION_CONTEXT_MESSAGE_LIMIT + 2):
            self.store.add_message(conversation_id, "Kars", f"Prior message {index}", turn_id=f"prior-{index}")
        self.store.add_message(conversation_id, "Kars", "Current request", turn_id="current")

        context = self.store.list_conversation_context(conversation_id, "current")

        self.assertEqual(len(context), CONVERSATION_CONTEXT_MESSAGE_LIMIT)
        self.assertEqual(context[0]["body"], "Prior message 2")
        self.assertEqual(context[-1]["body"], f"Prior message {CONVERSATION_CONTEXT_MESSAGE_LIMIT + 1}")

    def test_task_and_event_lifecycle_is_persisted(self):
        self.store.ensure_conversation("conversation", "Task test")
        self.store.create_task("task", "conversation", "Do work")
        self.store.add_event("task", "Entropy", "Plan prepared", event_type="task.plan.ready")
        self.store.add_event("task", "Kars", "Legacy event without a type")
        self.store.set_task_result("task", "Done")
        self.store.set_task_status("task", "planning")
        self.store.set_task_status("task", "running")
        self.store.set_task_status("task", "completed")

        task = self.store.get_task("task")

        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"], "Done")
        task_events = self.store.list_events("task")
        self.assertEqual(task_events[0]["detail"], "Plan prepared")
        self.assertEqual(task_events[0]["event_type"], "task.plan.ready")
        self.assertIsNone(task_events[1]["event_type"])

    def test_chat_task_completion_persists_final_state_and_reply_atomically(self):
        conversation_id = "atomic-task-completion"
        turn_id = "atomic-task-turn"
        task_id = "atomic-task"
        self.store.create_chat_turn(turn_id, conversation_id, "Do work", "Task completion")
        self.store.create_task(task_id, conversation_id, "Do work")
        self.store.set_task_status(task_id, "planning")
        self.store.set_task_status(task_id, "running")
        self.store.set_turn_status(turn_id, "delegating", task_id=task_id)

        self.store.complete_chat_task(
            task_id,
            turn_id,
            conversation_id,
            '{"developer_result":"ready","psyche_review":{"verdict":"ok"}}',
            "Entropy prepared the final reply.",
        )

        task = self.store.get_task(task_id)
        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        messages = self.store.list_conversation_messages(conversation_id)
        events = self.store.list_events(task_id)
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"], '{"developer_result":"ready","psyche_review":{"verdict":"ok"}}')
        self.assertEqual((turn["status"], turn["task_id"]), ("completed", task_id))
        self.assertEqual(messages[-1]["body"], "Entropy prepared the final reply.")
        self.assertEqual(events[-1]["detail"], "Задача завершена; можно продолжить диалог.")

    def test_chat_task_completion_rolls_back_if_turn_cannot_be_completed(self):
        conversation_id = "atomic-task-rollback"
        turn_id = "atomic-task-rollback-turn"
        task_id = "atomic-task-rollback-task"
        self.store.create_chat_turn(turn_id, conversation_id, "Do work", "Rollback test")
        self.store.create_task(task_id, conversation_id, "Do work")
        self.store.set_task_status(task_id, "planning")
        self.store.set_task_status(task_id, "running")
        self.store.set_task_result(task_id, "Previously saved proposal")
        self.store.set_turn_status(turn_id, "delegating", task_id=task_id)
        with self.engine.begin() as db:
            db.execute(text("""
                CREATE TRIGGER reject_chat_turn_completion
                BEFORE UPDATE OF status ON assistant_turns
                WHEN NEW.status = 'completed'
                BEGIN SELECT RAISE(ABORT, 'simulated finalization failure'); END
            """))

        with self.assertRaises(IntegrityError):
            self.store.complete_chat_task(
                task_id,
                turn_id,
                conversation_id,
                "This final result must roll back",
                "This reply must roll back",
            )

        task = self.store.get_task(task_id)
        turn = next(turn for turn in self.store.list_recent_turns() if turn["id"] == turn_id)
        messages = self.store.list_conversation_messages(conversation_id)
        self.assertEqual((task["status"], task["result"]), ("running", "Previously saved proposal"))
        self.assertEqual((turn["status"], turn["task_id"]), ("delegating", task_id))
        self.assertEqual([message["speaker"] for message in messages], ["Kars"])
        self.assertEqual(self.store.list_events(task_id), [])

    def test_task_list_is_lightweight_and_contains_navigation_fields(self):
        self.store.ensure_conversation("conversation", "Task list test")
        self.store.create_task("task", "conversation", "List this task")
        self.store.set_task_result(
            "task",
            json.dumps(
                {
                    "developer_result": "A potentially large result",
                    "psyche_review": {
                        "status": "completed",
                        "verdict": "needs_revision",
                        "findings": [{"issue": "private detail"}],
                    },
                }
            ),
        )

        task = self.store.list_tasks()[0]

        self.assertEqual(task["conversation_id"], "conversation")
        self.assertIn("updated_at", task)
        self.assertNotIn("result", task)
        self.assertEqual(task["review_status"], "completed")
        self.assertEqual(task["review_verdict"], "needs_revision")

    def test_task_lifecycle_rejects_skipped_and_terminal_transitions(self):
        self.store.ensure_conversation("conversation", "Task test")
        self.store.create_task("task", "conversation", "Do work")

        with self.assertRaises(ValueError):
            self.store.set_task_status("task", "completed")

        self.store.set_task_status("task", "planning")
        self.store.set_task_status("task", "running")
        self.store.set_task_status("task", "completed")

        with self.assertRaises(ValueError):
            self.store.set_task_status("task", "failed")

    def test_observability_summary_separates_event_rows_from_order_count(self):
        order_id = "order-with-four-events"
        self.store.create_order(order_id, "entropy-box", "Entropy Box", "miniapp_preview")
        self.store.add_observability_event(
            order_id, "n8n", "workflow.dispatched", "accepted", "Webhook accepted."
        )
        self.store.add_observability_event(
            order_id, "n8n", "workflow.started", "running", "Workflow started.", order_status="running"
        )
        self.store.add_observability_event(
            order_id, "n8n", "workflow.completed", "completed", "Workflow completed.", order_status="completed"
        )

        summary = self.store.observability_summary("2000-01-01T00:00:00+00:00")

        self.assertEqual(summary["events_today"], 4)
        self.assertEqual(summary["orders_today"], 1)
        self.assertEqual(summary["completed_workflows_today"], 1)
        self.assertEqual(
            [event["event_type"] for event in summary["latest_order_events"]],
            ["workflow.completed", "workflow.started", "workflow.dispatched", "order.created"],
        )

    def test_latest_order_trace_is_not_limited_by_the_recent_event_page(self):
        order_id = "order-outside-recent-events"
        self.store.create_order(order_id, "entropy-box", "Entropy Box", "miniapp_preview")
        for index in range(60):
            self.store.add_observability_event(
                f"unrelated-{index}", "entropy", "chat.turn.completed", "completed", "Unrelated event."
            )

        recent_ids = {event["id"] for event in self.store.list_observability_events(limit=50)}
        summary = self.store.observability_summary("2000-01-01T00:00:00+00:00")

        self.assertNotIn(summary["latest_order_events"][0]["id"], recent_ids)
        self.assertEqual(len(summary["latest_order_events"]), 1)
        self.assertEqual(summary["latest_order_events"][0]["correlation_id"], order_id)
        self.assertEqual(summary["latest_order_events"][0]["event_type"], "order.created")
        self.assertFalse(summary["latest_order_events_truncated"])

    def test_latest_order_trace_is_bounded_and_reports_truncation(self):
        order_id = "order-with-many-events"
        self.store.create_order(order_id, "entropy-box", "Entropy Box", "miniapp_preview")
        for index in range(105):
            self.store.add_observability_event(
                order_id,
                "n8n",
                f"workflow.step.{index}",
                "completed",
                f"Step {index}.",
            )

        summary = self.store.observability_summary("2000-01-01T00:00:00+00:00")

        self.assertEqual(len(summary["latest_order_events"]), 100)
        self.assertTrue(summary["latest_order_events_truncated"])
        self.assertEqual(summary["latest_order_events"][0]["event_type"], "workflow.step.104")
        self.assertEqual(summary["latest_order_events"][-1]["event_type"], "workflow.step.5")

    def test_order_status_event_rolls_back_when_transition_is_invalid(self):
        order_id = "order-invalid-observability-transition"
        self.store.create_order(order_id, "entropy-box", "Entropy Box", "miniapp_preview")
        self.store.set_order_status(order_id, "completed")

        with self.assertRaises(ValueError):
            self.store.add_observability_event(
                order_id,
                "n8n",
                "workflow.started",
                "running",
                "Invalid attempt to move a completed order back to running.",
                order_status="running",
            )

        self.assertEqual(self.store.get_order(order_id)["status"], "completed")
        events = [
            event
            for event in self.store.list_observability_events(limit=10)
            if event["correlation_id"] == order_id
        ]
        self.assertEqual([event["event_type"] for event in events], ["order.created"])

    def test_order_status_event_rolls_back_when_order_does_not_exist(self):
        with self.assertRaises(KeyError):
            self.store.add_observability_event(
                "missing-order",
                "n8n",
                "workflow.started",
                "running",
                "An event cannot transition a missing order.",
                order_status="running",
            )

        self.assertEqual(self.store.list_observability_events(limit=10), [])

    def test_observability_summary_exposes_active_agent_status_outside_recent_journal(self):
        active_branch = "older-active-branch"
        self.store.add_observability_event(
            active_branch,
            "veltrics",
            "task.started",
            "running",
            "A task is running.",
        )
        self.store.add_observability_event(
            "c" * 32,
            "workspace_agent",
            "workspace_agent.task.started",
            "running",
            "A local coding task is running.",
        )
        self.store.add_observability_event(
            "finished-branch",
            "psyche",
            "review.started",
            "running",
            "A review started.",
        )
        self.store.add_observability_event(
            "finished-branch",
            "psyche",
            "review.completed",
            "completed",
            "A review finished.",
        )
        for index in range(60):
            self.store.add_observability_event(
                f"newer-event-{index}",
                "telegram_miniapp",
                "order.created",
                "accepted",
                "A demo order was recorded.",
            )

        summary = self.store.observability_summary("2000-01-01T00:00:00+00:00")
        recent_event_ids = {
            event["id"] for event in self.store.list_observability_events(limit=50)
        }

        self.assertEqual(summary["active_agents"], 2)
        self.assertEqual(
            [(event["source"], event["status"]) for event in summary["active_agent_events"]],
            [("workspace_agent", "running"), ("veltrics", "running")],
        )
        self.assertEqual(
            {event["source"]: event["status"] for event in summary["latest_component_events"]},
            {"workspace_agent": "running", "veltrics": "running", "psyche": "completed"},
        )
        self.assertNotIn(summary["active_agent_events"][0]["id"], recent_event_ids)

    def test_observability_summary_keeps_old_active_branch_after_500_workflow_events(self):
        self.store.add_observability_event(
            "older-active-branch",
            "veltrics",
            "task.started",
            "running",
            "A task is still running.",
        )
        with self.engine.begin() as db:
            db.execute(
                text("""
                    INSERT INTO observability_events (
                        correlation_id, source, event_type, status, detail, created_at
                    ) VALUES (
                        :correlation_id, 'n8n', 'workflow.completed', 'completed',
                        'A completed workflow.', '2026-11-23T00:00:00+00:00'
                    )
                """),
                [
                    {"correlation_id": f"workflow-{index}"}
                    for index in range(510)
                ],
            )

        summary = self.store.observability_summary("2000-01-01T00:00:00+00:00")

        self.assertEqual(summary["active_agents"], 1)
        self.assertEqual(
            [event["correlation_id"] for event in summary["active_agent_events"]],
            ["older-active-branch"],
        )
        self.assertEqual(summary["active_workflows"], 0)

    def test_miniapp_order_request_id_returns_the_original_order_without_duplicate_event(self):
        request_id = "11111111-1111-4111-8111-111111111111"
        original, created = self.store.create_order(
            "original-order",
            "entropy-box",
            "Entropy Box",
            "miniapp_preview",
            request_id=request_id,
        )

        replay, replay_created = self.store.create_order(
            "retry-order",
            "entropy-box",
            "Entropy Box",
            "miniapp_preview",
            request_id=request_id,
        )

        self.assertTrue(created)
        self.assertFalse(replay_created)
        self.assertEqual(replay["id"], original["id"])
        self.assertEqual(len(self.store.list_observability_events(limit=10)), 1)

    def test_miniapp_order_request_id_cannot_be_reused_for_another_product(self):
        request_id = "22222222-2222-4222-8222-222222222222"
        self.store.create_order(
            "original-order",
            "entropy-box",
            "Entropy Box",
            "miniapp_preview",
            request_id=request_id,
        )

        with self.assertRaises(IdempotencyConflict):
            self.store.create_order(
                "different-order",
                "career-module-candidate",
                "Career module",
                "miniapp_preview",
                request_id=request_id,
            )

    def test_n8n_event_id_makes_callback_retries_idempotent_after_later_transitions(self):
        order_id = "order-idempotent-callback"
        self.store.create_order(order_id, "entropy-box", "Entropy Box", "miniapp_preview")

        self.assertTrue(self.store.add_observability_event(
            order_id,
            "n8n",
            "workflow.started",
            "running",
            "Workflow started.",
            order_status="running",
            idempotency_key="n8n:exec-42:workflow.started",
        ))
        self.assertTrue(self.store.add_observability_event(
            order_id,
            "n8n",
            "workflow.completed",
            "completed",
            "Workflow completed.",
            order_status="completed",
            idempotency_key="n8n:exec-42:workflow.completed",
        ))

        self.assertFalse(self.store.add_observability_event(
            order_id,
            "n8n",
            "workflow.started",
            "running",
            "Retry of the original callback.",
            order_status="running",
            idempotency_key="n8n:exec-42:workflow.started",
        ))
        self.assertFalse(self.store.add_observability_event(
            order_id,
            "n8n",
            "workflow.completed",
            "completed",
            "Retry of the completion callback.",
            order_status="completed",
            idempotency_key="n8n:exec-42:workflow.completed",
        ))

        self.assertEqual(self.store.get_order(order_id)["status"], "completed")
        events = self.store.list_observability_events(limit=10)
        self.assertEqual(sum(event["correlation_id"] == order_id for event in events), 3)

    def test_restart_marks_incomplete_tasks_and_turns_interrupted_once(self):
        self.store.ensure_conversation("conversation", "Restart test")
        self.store.create_turn("queued-turn", "conversation", "Queued work")
        self.store.create_task("queued-task", "conversation", "Queued work")
        self.store.set_turn_status("queued-turn", "delegating", task_id="queued-task")

        self.store.create_turn("running-turn", "conversation", "Running work")
        self.store.create_task("running-task", "conversation", "Running work")
        self.store.set_turn_status("running-turn", "delegating", task_id="running-task")
        self.store.set_task_status("running-task", "planning")
        self.store.set_task_status("running-task", "running")

        self.store.create_turn("orphan-turn", "conversation", "Simple chat turn")

        self.store.create_task("completed-task", "conversation", "Finished work")
        self.store.create_turn("stale-completed-turn", "conversation", "Finished work")
        self.store.set_turn_status("stale-completed-turn", "delegating", task_id="completed-task")
        self.store.set_task_status("completed-task", "planning")
        self.store.set_task_status("completed-task", "running")
        self.store.set_task_status("completed-task", "completed")
        self.store.create_task("failed-task", "conversation", "Failed work")
        self.store.create_turn("stale-failed-turn", "conversation", "Failed work")
        self.store.set_turn_status("stale-failed-turn", "delegating", task_id="failed-task")
        self.store.set_task_status("failed-task", "failed")
        self.store.create_turn("finished-turn", "conversation", "Finished chat")
        self.store.set_turn_status("finished-turn", "completed")

        interrupted = self.store.interrupt_incomplete_work()

        self.assertCountEqual(interrupted["tasks"], ["queued-task", "running-task"])
        self.assertEqual(self.store.get_task("queued-task")["status"], "interrupted")
        self.assertEqual(self.store.get_task("running-task")["status"], "interrupted")
        self.assertEqual(self.store.get_task("completed-task")["status"], "completed")
        self.assertEqual(self.store.get_task("failed-task")["status"], "failed")
        self.assertEqual(self.store.list_events("running-task")[0]["actor"], "Argus")
        self.assertIn("автоматический повтор не выполнялся", self.store.list_events("running-task")[0]["detail"])

        turns = {turn["id"]: turn for turn in self.store.list_recent_turns()}
        self.assertEqual(turns["queued-turn"]["status"], "interrupted")
        self.assertEqual(turns["running-turn"]["status"], "interrupted")
        self.assertEqual(turns["orphan-turn"]["status"], "interrupted")
        self.assertEqual(turns["stale-completed-turn"]["status"], "interrupted")
        self.assertEqual(turns["stale-failed-turn"]["status"], "interrupted")
        self.assertEqual(turns["finished-turn"]["status"], "completed")
        self.assertCountEqual(
            interrupted["turns"],
            ["queued-turn", "running-turn", "orphan-turn", "stale-completed-turn", "stale-failed-turn"],
        )
        repeated = self.store.interrupt_incomplete_work()
        self.assertEqual(repeated, {"tasks": [], "turns": []})
        self.assertEqual(len(self.store.list_events("running-task")), 1)

    def test_conversation_transcript_is_scoped_and_excludes_veltrics(self):
        self.store.ensure_conversation("first", "First")
        self.store.ensure_conversation("second", "Second")
        self.store.add_message("first", "Kars", "Question")
        self.store.add_message("first", "Entropy", "Answer")
        self.store.add_message("first", "Veltrics", "Task detail")
        self.store.add_message("second", "Kars", "Other conversation")

        messages = self.store.list_conversation_messages("first")

        self.assertEqual([message["body"] for message in messages], ["Question", "Answer"])

    def test_conversation_exists_checks_an_id_outside_the_recent_list(self):
        self.store.ensure_conversation("older-conversation", "Older")
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE conversations SET created_at=:stamp, updated_at=:stamp WHERE id=:id"),
                {"stamp": "2000-01-01T00:00:00+00:00", "id": "older-conversation"},
            )
        for index in range(30):
            self.store.ensure_conversation(f"recent-{index}", f"Recent {index}")

        self.assertEqual(len(self.store.list_conversations()), 30)
        self.assertNotIn(
            "older-conversation",
            {conversation["id"] for conversation in self.store.list_conversations()},
        )
        self.assertTrue(self.store.conversation_exists("older-conversation"))
        self.assertFalse(self.store.conversation_exists("missing-conversation"))
        self.assertEqual(
            self.store.get_conversation("older-conversation"),
            {
                "id": "older-conversation",
                "title": "Older",
                "created_at": "2000-01-01T00:00:00+00:00",
                "updated_at": "2000-01-01T00:00:00+00:00",
            },
        )
        self.assertIsNone(self.store.get_conversation("missing-conversation"))

    def test_conversation_history_pages_are_stable_and_scoped_by_workspace(self):
        for index in range(35):
            conversation_id = f"general-{index:02d}"
            self.store.ensure_conversation(conversation_id, conversation_id)
            with self.engine.begin() as db:
                db.execute(
                    text("UPDATE conversations SET updated_at=:stamp WHERE id=:id"),
                    {"stamp": f"2026-11-01T00:00:{index:02d}+00:00", "id": conversation_id},
                )
        self.store.ensure_conversation("entropy-career-old", "Career")
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE conversations SET updated_at=:stamp WHERE id=:id"),
                {"stamp": "2026-11-02T00:00:00+00:00", "id": "entropy-career-old"},
            )

        first_page, has_more = self.store.list_conversation_page("general", limit=30)
        self.assertTrue(has_more)
        self.assertEqual(len(first_page), 30)
        self.assertEqual(first_page[0]["id"], "general-34")
        self.assertEqual(first_page[-1]["id"], "general-05")

        next_page, has_more = self.store.list_conversation_page(
            "general",
            {"updated_at": first_page[-1]["updated_at"], "id": first_page[-1]["id"]},
            limit=30,
        )
        self.assertFalse(has_more)
        self.assertEqual([item["id"] for item in next_page], [f"general-{index:02d}" for index in range(4, -1, -1)])

        career_page, has_more = self.store.list_conversation_page("career", limit=30)
        self.assertFalse(has_more)
        self.assertEqual([item["id"] for item in career_page], ["entropy-career-old"])

    def test_foreign_key_rejects_message_for_unknown_conversation(self):
        with self.assertRaises(IntegrityError):
            self.store.add_message("missing", "Kars", "Must fail")


if __name__ == "__main__":
    unittest.main()
