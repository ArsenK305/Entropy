import os
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from entropy_app import career
from entropy_app.database import create_database_engine
from entropy_app.idempotency import IdempotencyConflict
from entropy_app.store import Store
from tests.database_support import copy_migrated_database, temporary_test_directory


class CareerApplicationMigrationRevisionTests(unittest.TestCase):
    def test_revision_ids_fit_default_alembic_version_column(self):
        config_path = Path(__file__).resolve().parents[1] / "alembic.ini"
        revisions = ScriptDirectory.from_config(Config(str(config_path)))
        oversized = [revision.revision for revision in revisions.walk_revisions() if len(revision.revision) > 32]

        self.assertEqual(oversized, [])


class CareerApplicationValidationTests(unittest.TestCase):
    def test_create_payload_normalizes_optional_fields_and_defaults_status(self):
        payload = {"company": " Example ", "job_title": " Backend engineer "}
        result = career.validate_application_payload(payload)

        self.assertEqual(result["company"], "Example")
        self.assertEqual(result["job_title"], "Backend engineer")
        self.assertEqual(result["status"], "saved")
        self.assertEqual(result["job_description"], "")
        self.assertEqual(result["source_url"], "")
        self.assertEqual(result["contact_name"], "")
        self.assertEqual(result["contact_email"], "")
        self.assertEqual(result["contact_url"], "")
        self.assertIsNone(result["conversation_id"])
        self.assertIsNone(result["interest_rating"])

    def test_interest_rating_accepts_only_an_optional_integer_from_one_to_five(self):
        self.assertEqual(
            career.validate_application_payload({
                "company": "Example", "job_title": "Backend", "interest_rating": 4
            })["interest_rating"],
            4,
        )
        self.assertIsNone(
            career.validate_application_payload({"interest_rating": None}, partial=True)["interest_rating"]
        )
        for value in (0, 6, True, 3.5, "4"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                career.validate_application_payload({"interest_rating": value}, partial=True)

    def test_patch_accepts_a_single_status_field(self):
        result = career.validate_application_payload({"status": "interview"}, partial=True)
        self.assertEqual(result, {"status": "interview"})

    def test_patch_accepts_distinct_closed_application_outcomes(self):
        for status in ("no_response", "withdrawn"):
            with self.subTest(status=status):
                self.assertEqual(
                    career.validate_application_payload({"status": status}, partial=True),
                    {"status": status},
                )

    def test_follow_up_date_accepts_iso_date_and_empty_value_clears(self):
        self.assertEqual(
            career.validate_application_payload(
                {"company": "Example", "job_title": "Backend", "follow_up_date": "2026-11-20"}
            )["follow_up_date"],
            "2026-11-20",
        )
        self.assertIsNone(
            career.validate_application_payload({"follow_up_date": ""}, partial=True)["follow_up_date"]
        )
        self.assertIsNone(
            career.validate_application_payload({"follow_up_date": None}, partial=True)["follow_up_date"]
        )

    def test_follow_up_date_rejects_invalid_or_noncanonical_dates(self):
        for value in ("2026-02-30", "20261120", 20261120):
            with self.subTest(value=value), self.assertRaises(ValueError):
                career.validate_application_payload({"follow_up_date": value}, partial=True)

    def test_rejects_unknown_fields_and_invalid_status(self):
        with self.assertRaises(ValueError):
            career.validate_application_payload(
                {"company": "X", "job_title": "Y", "private": "unexpected"}
            )
        with self.assertRaises(ValueError):
            career.validate_application_payload({"status": "sent"}, partial=True)

    def test_job_description_has_a_bounded_text_contract(self):
        accepted = career.validate_application_payload({
            "company": "Example",
            "job_title": "Backend",
            "job_description": "x" * 12_000,
        })
        self.assertEqual(len(accepted["job_description"]), 12_000)
        with self.assertRaisesRegex(ValueError, "описание вакансии.*12000"):
            career.validate_application_payload({
                "company": "Example",
                "job_title": "Backend",
                "job_description": "x" * 12_001,
            })

    def test_only_accepts_https_job_urls(self):
        urls = (
            "http://jobs.example/1",
            "javascript:alert(1)",
            "https://user:pass@jobs.example/1",
            "https://localhost/1",
            "https://router.local/1",
            "https://192.168.1.10/1",
            "https://[::1]/1",
            "https://127.1/1",
            "https://0x7f.1/1",
            "https://jobs.test/1",
            "https://jobs.example.com:8443/1",
            "https://jobs.example.com/with\\backslash",
            "https://[not-an-ip]/1",
        )
        for url in urls:
            with self.subTest(url=url), self.assertRaises(ValueError):
                career.validate_application_payload(
                    {"company": "X", "job_title": "Y", "source_url": url}
                )

        accepted = career.validate_application_payload({
            "company": "X",
            "job_title": "Y",
            "source_url": "https://jobs.example.com/1",
        })
        self.assertEqual(accepted["source_url"], "https://jobs.example.com/1")

    def test_contact_profile_requires_a_safe_https_url(self):
        valid = career.validate_application_payload({
            "company": "X",
            "job_title": "Y",
            "contact_name": " Recruiter ",
            "contact_url": "https://www.linkedin.com/in/recruiter",
        })
        self.assertEqual(valid["contact_name"], "Recruiter")
        self.assertEqual(valid["contact_url"], "https://www.linkedin.com/in/recruiter")

        for url in (
            "http://linkedin.com/in/recruiter",
            "javascript:alert(1)",
            "https://user:pass@example.com/",
            "https://localhost/profile",
            "https://10.0.0.5/profile",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "Ссылка на профиль контакта"):
                career.validate_application_payload({
                    "company": "X",
                    "job_title": "Y",
                    "contact_url": url,
                })

    def test_contact_email_requires_a_valid_public_address(self):
        accepted = career.validate_application_payload({
            "company": "Example",
            "job_title": "Backend",
            "contact_email": " recruiter+jobs@example.com ",
        })
        self.assertEqual(accepted["contact_email"], "recruiter+jobs@example.com")

        for email in (
            "recruiter",
            "@example.com",
            "recruiter@@example.com",
            ".recruiter@example.com",
            "recruiter..team@example.com",
            "recruiter@example",
            "recruiter@localhost",
            "recruiter@jobs.example",
            "recruiter@192.168.1.10",
            "recruiter @example.com",
            f"{'x' * 65}@example.com",
        ):
            with self.subTest(email=email), self.assertRaisesRegex(ValueError, "корректный публичный email"):
                career.validate_application_payload({
                    "company": "Example",
                    "job_title": "Backend",
                    "contact_email": email,
                })

    def test_public_hostname_validation_remains_available_for_external_links(self):
        self.assertTrue(career._is_public_web_hostname("jobs.example.com"))
        for hostname in ("localhost", "router.local", "127.1", "192.168.1.10", "jobs.test"):
            with self.subTest(hostname=hostname):
                self.assertFalse(career._is_public_web_hostname(hostname))

    def test_activity_request_id_must_be_a_canonical_uuid(self):
        valid = career.validate_activity_payload({
            "activity_type": "contact",
            "note": "Sent a message",
            "request_id": "d089926f-719c-4740-b11f-95d77ab85cc7",
        })
        self.assertEqual(valid["request_id"], "d089926f-719c-4740-b11f-95d77ab85cc7")
        self.assertIsNone(career.validate_activity_payload({
            "activity_type": "contact",
            "note": "Sent a message",
        })["request_id"])

        for request_id in ("not-a-uuid", "D089926F-719C-4740-B11F-95D77AB85CC7", 42):
            with self.subTest(request_id=request_id), self.assertRaises(ValueError):
                career.validate_activity_payload({
                    "activity_type": "contact",
                    "note": "Sent a message",
                    "request_id": request_id,
                })

    def test_action_item_payload_normalizes_title_and_requires_canonical_date(self):
        self.assertEqual(
            career.validate_career_action_item_payload({
                "title": "  Follow up with recruiter  ",
                "due_date": "2026-11-27",
            }),
            {"title": "Follow up with recruiter", "due_date": "2026-11-27"},
        )
        for payload in (
            {"title": "", "due_date": "2026-11-27"},
            {"title": "Follow up", "due_date": "2026-02-30"},
            {"title": "Follow up", "due_date": "20261127"},
            {"title": "Follow up", "due_date": 20261127},
            {"title": "Follow up", "due_date": "2026-11-27", "status": "completed"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                career.validate_career_action_item_payload(payload)

        with self.assertRaises(ValueError):
            career.validate_career_action_item_payload({
                "title": "x" * 161,
                "due_date": "2026-11-27",
            })

    def test_action_item_status_update_accepts_only_supported_status(self):
        self.assertEqual(
            career.validate_career_action_item_status_payload({"status": "completed"}),
            {"status": "completed"},
        )
        for payload in ({}, {"status": "done"}, {"status": "planned", "title": "Changed"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                career.validate_career_action_item_status_payload(payload)

    def test_action_item_edit_uses_the_same_validated_title_and_date_contract(self):
        self.assertEqual(
            career.validate_career_action_item_payload({
                "title": "  Написать рекрутеру  ",
                "due_date": "2026-11-27",
            }),
            {"title": "Написать рекрутеру", "due_date": "2026-11-27"},
        )
        for payload in (
            {"title": " ", "due_date": "2026-11-27"},
            {"title": "Написать", "due_date": "2026-02-30"},
            {"title": "Написать", "due_date": "20261127"},
            {"title": "Написать", "due_date": "2026-11-27", "status": "completed"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                career.validate_career_action_item_payload(payload)

    def test_message_draft_payload_preserves_text_and_enforces_private_text_bounds(self):
        text = "  Hello, recruiter.\nThanks!  "
        self.assertEqual(
            career.validate_career_message_draft_payload({"text": text}),
            {"text": text},
        )
        for payload in (
            {},
            {"text": "  "},
            {"text": 12},
            {"text": "x" * (career.CAREER_MESSAGE_DRAFT_LIMIT + 1)},
            {"text": "Contains\x00nul"},
            {"text": "Hello", "application_id": "other"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                career.validate_career_message_draft_payload(payload)


class CareerApplicationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = temporary_test_directory("career-applications-")
        self.addCleanup(self.temp_dir.cleanup)
        database_path = copy_migrated_database(self.temp_dir.name, "career.db")
        database_url = f"sqlite:///{database_path.as_posix()}"
        self.engine = create_database_engine(database_url)
        self.addCleanup(self.engine.dispose)
        self.store = Store(self.engine)

    def test_message_draft_upserts_deletes_and_stays_scoped_to_its_application(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        application = self.store.create_career_application("draft-application", values)
        other_application = self.store.create_career_application("other-draft-application", values)

        self.assertEqual(
            self.store.get_career_application_message_draft(application["id"]),
            {"text": None, "updated_at": None},
        )
        first = self.store.save_career_application_message_draft(application["id"], "First draft")
        second = self.store.save_career_application_message_draft(application["id"], "Updated draft")

        self.assertEqual(first["text"], "First draft")
        self.assertEqual(second["text"], "Updated draft")
        self.assertEqual(
            self.store.get_career_application_message_draft(other_application["id"]),
            {"text": None, "updated_at": None},
        )
        self.assertTrue(self.store.delete_career_application_message_draft(application["id"]))
        self.assertEqual(
            self.store.get_career_application_message_draft(application["id"]),
            {"text": None, "updated_at": None},
        )
        self.assertIsNone(self.store.get_career_application_message_draft("missing-application"))
        self.assertIsNone(
            self.store.save_career_application_message_draft("missing-application", "Draft")
        )
        self.assertIsNone(self.store.delete_career_application_message_draft("missing-application"))

    def test_deleting_application_cascades_to_its_message_draft(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        application = self.store.create_career_application("draft-cascade-application", values)
        self.store.save_career_application_message_draft(application["id"], "Private draft")

        self.assertTrue(self.store.delete_career_application(application["id"]))
        with self.engine.connect() as db:
            remaining = db.execute(
                text(
                    "SELECT count(*) FROM career_application_message_drafts "
                    "WHERE application_id=:application_id"
                ),
                {"application_id": application["id"]},
            ).scalar_one()
        self.assertEqual(remaining, 0)

    def test_manual_career_activity_request_is_idempotent_and_payload_bound(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        application = self.store.create_career_application("activity-idempotency", values)
        request_id = "b15e10c0-3588-4e84-b4ad-845a8cfd3a50"

        first = self.store.add_career_application_activity(
            application["id"], "interview", "Discussed next steps", request_id
        )
        retry = self.store.add_career_application_activity(
            application["id"], "interview", "Discussed next steps", request_id
        )

        self.assertEqual(retry["id"], first["id"])
        events = self.store.list_career_application_activity(application["id"])
        self.assertEqual([event["event_type"] for event in events].count("manual_interview"), 1)

        with self.assertRaises(IdempotencyConflict):
            self.store.add_career_application_activity(
                application["id"], "interview", "Different payload", request_id
            )

        other = self.store.create_career_application("activity-idempotency-other", values)
        with self.assertRaises(IdempotencyConflict):
            self.store.add_career_application_activity(
                other["id"], "interview", "Discussed next steps", request_id
            )

    def test_cursor_ordering_has_a_composite_index(self):
        indexes = {
            item["name"]: tuple(item["column_names"])
            for item in inspect(self.engine).get_indexes("career_applications")
        }

        self.assertEqual(
            indexes.get("ix_career_applications_created_at_id"),
            ("created_at", "id"),
        )

    def test_application_can_be_created_listed_and_updated(self):
        self.store.ensure_conversation("entropy-career-workspace", "Career search")
        payload = career.validate_application_payload({
            "company": "Example",
            "job_title": "Backend developer",
            "conversation_id": "entropy-career-workspace",
            "contact_name": "Recruiter",
            "contact_email": "recruiter@example.com",
            "contact_url": "https://www.linkedin.com/in/recruiter",
        })
        self.assertTrue(self.store.conversation_exists(payload["conversation_id"]))

        created = self.store.create_career_application("application-1", payload)
        updated = self.store.update_career_application("application-1", {"status": "interview"})

        self.assertEqual(created["status"], "saved")
        self.assertEqual(created["contact_name"], "Recruiter")
        self.assertEqual(created["contact_email"], "recruiter@example.com")
        self.assertEqual(created["contact_url"], "https://www.linkedin.com/in/recruiter")
        self.assertEqual(updated["status"], "interview")
        self.assertEqual(len(self.store.list_career_applications()), 1)
        self.assertEqual(
            {event["event_type"] for event in self.store.list_career_application_activity("application-1")},
            {"created", "status_changed"},
        )

    def test_interest_rating_round_trips_and_can_be_cleared(self):
        values = career.validate_application_payload({
            "company": "Example", "job_title": "Backend", "interest_rating": 5,
        })
        created = self.store.create_career_application("interest-rating-app", values)
        updated = self.store.update_career_application("interest-rating-app", {"interest_rating": 2})
        cleared = self.store.update_career_application("interest-rating-app", {"interest_rating": None})

        self.assertEqual(created["interest_rating"], 5)
        self.assertEqual(updated["interest_rating"], 2)
        self.assertIsNone(cleared["interest_rating"])
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as db:
                db.execute(
                    text("UPDATE career_applications SET interest_rating=6 WHERE id=:id"),
                    {"id": "interest-rating-app"},
                )

    def test_interest_rating_is_preserved_in_the_action_items_overview(self):
        values = career.validate_application_payload({
            "company": "Example", "job_title": "Backend", "interest_rating": 4,
        })
        application = self.store.create_career_application("interest-overview-app", values)
        self.store.create_career_application_action_item(
            application["id"],
            "interest-overview-step",
            {"title": "Написать рекрутеру", "due_date": "2026-11-30"},
        )

        overview = self.store.list_career_action_items_overview("2026-11-24")

        self.assertEqual(overview["items"][0]["application"]["interest_rating"], 4)

    def test_planned_action_item_can_be_edited_without_changing_its_status(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        application = self.store.create_career_application("editable-action-application", values)
        other_application = self.store.create_career_application("other-action-application", values)
        item = self.store.create_career_application_action_item(
            application["id"],
            "editable-action-item",
            {"title": "Проверить вакансию", "due_date": "2026-11-25"},
        )
        edited = self.store.update_career_application_action_item(
            application["id"],
            item["id"],
            {"title": "Написать рекрутеру", "due_date": "2026-11-27"},
        )
        wrong_parent = self.store.update_career_application_action_item(
            other_application["id"],
            item["id"],
            {"title": "Не должно сохраниться", "due_date": "2026-11-28"},
        )
        self.store.update_career_application_action_item_status(
            application["id"], item["id"], "completed"
        )
        completed_edit = self.store.update_career_application_action_item(
            application["id"],
            item["id"],
            {"title": "Нельзя менять завершённый шаг", "due_date": "2026-11-29"},
        )

        self.assertEqual(edited["title"], "Написать рекрутеру")
        self.assertEqual(edited["due_date"], "2026-11-27")
        self.assertEqual(edited["status"], "planned")
        self.assertIsNone(wrong_parent)
        self.assertIsNone(completed_edit)
        stored = self.store.list_career_application_action_items(application["id"])[0]
        self.assertEqual(stored["title"], "Написать рекрутеру")
        self.assertEqual(stored["status"], "completed")

    def test_application_conversation_link_changes_are_recorded(self):
        first_conversation = "entropy-career-00000000-0000-0000-0000-000000000001"
        second_conversation = "entropy-career-00000000-0000-0000-0000-000000000002"
        self.store.ensure_conversation(first_conversation, "First career review")
        self.store.ensure_conversation(second_conversation, "Second career review")
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        self.store.create_career_application("application-link", values)

        linked = self.store.update_career_application(
            "application-link", {"conversation_id": first_conversation}
        )
        unchanged = self.store.update_career_application(
            "application-link", {"conversation_id": first_conversation}
        )
        relinked = self.store.update_career_application(
            "application-link", {"conversation_id": second_conversation}
        )
        unlinked = self.store.update_career_application(
            "application-link", {"conversation_id": None}
        )

        self.assertEqual(linked["conversation_id"], first_conversation)
        self.assertEqual(unchanged["conversation_id"], first_conversation)
        self.assertEqual(relinked["conversation_id"], second_conversation)
        self.assertIsNone(unlinked["conversation_id"])
        events = self.store.list_career_application_activity("application-link")
        self.assertEqual(
            [event["event_type"] for event in events],
            ["conversation_unlinked", "conversation_linked", "conversation_linked", "created"],
        )
        self.assertEqual(events[1]["from_value"], first_conversation)
        self.assertEqual(events[1]["to_value"], second_conversation)

    def test_application_pages_cover_tied_timestamps_without_gaps(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        for index in range(5):
            self.store.create_career_application(
                f"00000000-0000-0000-0000-{index + 1:012d}",
                {**values, "company": f"Example {index}"},
            )

        expected_ids = [
            item["id"]
            for item in sorted(
                self.store.list_career_applications(),
                key=lambda item: (item["created_at"], item["id"]),
                reverse=True,
            )
        ]
        collected_ids = []
        cursor = None
        while True:
            page = self.store.list_career_applications_page(
                limit=2,
                **(cursor or {}),
            )
            collected_ids.extend(item["id"] for item in page["applications"])
            if not page["has_more"]:
                self.assertIsNone(page["next_cursor"])
                break
            cursor = {
                "before_created_at": page["next_cursor"]["created_at"],
                "before_id": page["next_cursor"]["id"],
            }

        self.assertEqual(collected_ids, expected_ids)
        self.assertEqual(len(collected_ids), len(set(collected_ids)))

    def test_application_page_rejects_partial_cursor(self):
        with self.assertRaisesRegex(ValueError, "Cursor must include creation time and ID"):
            self.store.list_career_applications_page(before_created_at="2026-11-15T00:00:00+00:00")

    def test_application_search_uses_unicode_casefold_and_treats_wildcards_literally(self):
        values = career.validate_application_payload({"company": "Пример", "job_title": "Backend"})
        self.store.create_career_application(
            "00000000-0000-0000-0000-000000000101",
            {**values, "contact_name": "Алия Иванова"},
        )
        self.store.create_career_application(
            "00000000-0000-0000-0000-000000000102",
            {**values, "company": "Dev_100%!"},
        )
        self.store.create_career_application(
            "00000000-0000-0000-0000-000000000103",
            {**values, "company": "DevX1000"},
        )
        self.store.create_career_application(
            "00000000-0000-0000-0000-000000000104",
            {**values, "company": "Straße Systems"},
        )
        self.store.create_career_application(
            "00000000-0000-0000-0000-000000000105",
            {**values, "company": "ＡＩＧ Labs"},
        )

        russian_match = self.store.list_career_applications_page(search="АЛИЯ")
        wildcard_match = self.store.list_career_applications_page(search="dev_100%!")
        casefold_match = self.store.list_career_applications_page(search="STRASSE")
        compatibility_match = self.store.list_career_applications_page(search="AIG")
        cross_field_match = self.store.list_career_applications_page(search="Пример Backend")

        self.assertEqual([item["contact_name"] for item in russian_match["applications"]], ["Алия Иванова"])
        self.assertEqual([item["company"] for item in wildcard_match["applications"]], ["Dev_100%!"])
        self.assertEqual([item["company"] for item in casefold_match["applications"]], ["Straße Systems"])
        self.assertEqual([item["company"] for item in compatibility_match["applications"]], ["ＡＩＧ Labs"])
        self.assertEqual(cross_field_match["total_count"], 0)
        self.assertEqual(russian_match["total_count"], 1)
        self.assertEqual(wildcard_match["total_count"], 1)
        self.assertNotIn("search_key", russian_match["applications"][0])

    def test_application_search_key_updates_with_searchable_fields(self):
        values = career.validate_application_payload({
            "company": "Example",
            "job_title": "Backend",
            "job_description": "Kafka и асинхронные очереди",
            "notes": "Первичный контакт",
        })
        self.store.create_career_application("00000000-0000-0000-0000-000000000106", values)

        updated = self.store.update_career_application(
            "00000000-0000-0000-0000-000000000106",
            career.validate_application_payload({"notes": "Касым получил приглашение"}, partial=True),
        )

        self.assertIsNotNone(updated)
        self.assertNotIn("search_key", updated)
        self.assertEqual(
            self.store.list_career_applications_page(search="КАСЫМ")["total_count"],
            1,
        )
        self.assertEqual(
            self.store.list_career_applications_page(search="АСИНХРОННЫЕ ОЧЕРЕДИ")["total_count"],
            1,
        )
        self.store.update_career_application(
            "00000000-0000-0000-0000-000000000106",
            career.validate_application_payload({"job_description": "Python и PostgreSQL"}, partial=True),
        )
        self.assertEqual(self.store.list_career_applications_page(search="KAFKA")["total_count"], 0)
        self.assertEqual(self.store.list_career_applications_page(search="POSTGRESQL")["total_count"], 1)
        self.assertEqual(
            self.store.list_career_applications_page(search="Первичный контакт")["total_count"],
            0,
        )

    def test_contact_email_is_searchable_after_create_and_update(self):
        values = career.validate_application_payload({
            "company": "Example",
            "job_title": "Backend",
            "contact_email": "recruiter@example.com",
        })
        created = self.store.create_career_application("contact-email-search", values)
        self.assertEqual(created["contact_email"], "recruiter@example.com")
        self.assertEqual(self.store.list_career_applications_page(search="RECRUITER@EXAMPLE.COM")["total_count"], 1)

        updated = self.store.update_career_application(
            created["id"],
            career.validate_application_payload({"contact_email": "hiring@example.org"}, partial=True),
        )
        self.assertEqual(updated["contact_email"], "hiring@example.org")
        self.assertEqual(self.store.list_career_applications_page(search="recruiter@example.com")["total_count"], 0)
        self.assertEqual(self.store.list_career_applications_page(search="hiring@example.org")["total_count"], 1)

    def test_terminal_outcome_migration_preserves_history_and_downgrade_maps_to_archive(self):
        database_path = Path(self.temp_dir.name) / "career-outcomes-migration.db"
        database_url = f"sqlite:///{database_path.as_posix()}"
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "0018_career_contact_email")

        engine = create_database_engine(database_url)
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO career_applications (
                    id, company, job_title, job_description, source_url, contact_name, contact_email,
                    contact_url, location, salary_range, status, notes, conversation_id,
                    follow_up_date, search_key, created_at, updated_at
                ) VALUES (
                    'outcome-migration', 'Example', 'Backend', '', '', '', '', '', '', '',
                    'applied', '', NULL, NULL, 'example',
                    '2026-11-14T10:00:00+00:00', '2026-11-14T10:00:00+00:00'
                )
            """))
            db.execute(text("""
                INSERT INTO career_application_activity (
                    application_id, event_type, from_value, to_value, note, created_at
                ) VALUES (
                    'outcome-migration', 'status_changed', 'applied', 'no_response', '',
                    '2026-11-14T10:05:00+00:00'
                )
            """))
        engine.dispose()

        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "head")

        migrated_engine = create_database_engine(database_url)
        with migrated_engine.begin() as db:
            db.execute(text("UPDATE career_applications SET status='no_response' WHERE id='outcome-migration'"))
            db.execute(text("""
                INSERT INTO career_applications (
                    id, company, job_title, job_description, source_url, contact_name, contact_email,
                    contact_url, location, salary_range, status, notes, conversation_id,
                    follow_up_date, search_key, created_at, updated_at
                ) VALUES (
                    'outcome-migration-withdrawn', 'Example 2', 'Backend', '', '', '', '', '', '', '',
                    'withdrawn', '', NULL, NULL, 'example 2',
                    '2026-11-14T10:00:00+00:00', '2026-11-14T10:00:00+00:00'
                )
            """))
            activity_count = db.execute(text(
                "SELECT COUNT(*) FROM career_application_activity WHERE application_id='outcome-migration'"
            )).scalar_one()
        with self.assertRaises(IntegrityError):
            with migrated_engine.begin() as db:
                db.execute(text("UPDATE career_applications SET status='unsupported' WHERE id='outcome-migration'"))

        migrated_engine.dispose()

        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.downgrade(config, "0018_career_contact_email")

        downgraded_engine = create_database_engine(database_url)
        try:
            with downgraded_engine.connect() as db:
                statuses = db.execute(text(
                    "SELECT id, status FROM career_applications ORDER BY id"
                )).all()
                retained_activity = db.execute(text(
                    "SELECT COUNT(*) FROM career_application_activity WHERE application_id='outcome-migration'"
                )).scalar_one()
            with self.assertRaises(IntegrityError):
                with downgraded_engine.begin() as db:
                    db.execute(text(
                        "UPDATE career_applications SET status='no_response' "
                        "WHERE id='outcome-migration'"
                    ))
        finally:
            downgraded_engine.dispose()

        self.assertEqual(activity_count, 1)
        self.assertEqual(retained_activity, 1)
        self.assertEqual(statuses, [
            ("outcome-migration", "archived"),
            ("outcome-migration-withdrawn", "archived"),
        ])

    def test_search_key_migration_backfills_unicode_rows(self):
        database_path = Path(self.temp_dir.name) / "search-key-backfill.db"
        database_url = f"sqlite:///{database_path.as_posix()}"
        config = Config("alembic.ini")
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "0008_career_cursor_idx")

        engine = create_database_engine(database_url)
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO career_applications (
                    id, company, job_title, source_url, contact_name, contact_url, location, salary_range,
                    status, notes, conversation_id, follow_up_date, created_at, updated_at
                ) VALUES (
                    'legacy-unicode-search', 'Алия Straße ＡＩＧ', 'Backend', '', '', '', '', '',
                    'applied', '', NULL, NULL, '2026-11-14T10:00:00+00:00', '2026-11-14T10:05:00+00:00'
                )
            """))
        engine.dispose()

        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "head")

        migrated_engine = create_database_engine(database_url)
        try:
            migrated_store = Store(migrated_engine)
            russian = migrated_store.list_career_applications_page(search="АЛИЯ")
            casefold = migrated_store.list_career_applications_page(search="STRASSE")
            compatibility = migrated_store.list_career_applications_page(search="AIG")
            with migrated_engine.connect() as db:
                search_key = db.execute(
                    text("SELECT search_key FROM career_applications WHERE id=:id"),
                    {"id": "legacy-unicode-search"},
                ).scalar_one()
        finally:
            migrated_engine.dispose()

        self.assertEqual(russian["total_count"], 1)
        self.assertEqual(casefold["total_count"], 1)
        self.assertEqual(compatibility["total_count"], 1)
        self.assertEqual(search_key, "алия strasse aig\ue000backend")

    def test_job_description_migration_preserves_existing_rows(self):
        database_path = Path(self.temp_dir.name) / "job-description-upgrade.db"
        database_url = f"sqlite:///{database_path.as_posix()}"
        config = Config("alembic.ini")
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "0009_career_search_key")

        engine = create_database_engine(database_url)
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO career_applications (
                    id, company, job_title, source_url, contact_name, contact_url, location, salary_range,
                    status, notes, conversation_id, follow_up_date, search_key, created_at, updated_at
                ) VALUES (
                    'legacy-job-description', 'Example', 'Backend', '', '', '', '', '',
                    'saved', '', NULL, NULL, 'example',
                    '2026-11-14T10:00:00+00:00', '2026-11-14T10:00:00+00:00'
                )
            """))
        engine.dispose()

        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "head")

        migrated_engine = create_database_engine(database_url)
        try:
            application = Store(migrated_engine).list_career_applications()[0]
        finally:
            migrated_engine.dispose()

        self.assertEqual(application["id"], "legacy-job-description")
        self.assertEqual(application["job_description"], "")

    def test_contact_email_migration_preserves_existing_rows_and_defaults_empty(self):
        database_path = Path(self.temp_dir.name) / "contact-email-upgrade.db"
        database_url = f"sqlite:///{database_path.as_posix()}"
        config = Config("alembic.ini")
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "0017_career_activity_request_id")

        engine = create_database_engine(database_url)
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO career_applications (
                    id, company, job_title, job_description, source_url, contact_name, contact_url,
                    location, salary_range, status, notes, conversation_id, follow_up_date,
                    search_key, created_at, updated_at
                ) VALUES (
                    'legacy-contact-email', 'Example', 'Backend', '', '', 'Recruiter', '',
                    '', '', 'saved', '', NULL, NULL, 'example',
                    '2026-11-14T10:00:00+00:00', '2026-11-14T10:00:00+00:00'
                )
            """))
        engine.dispose()

        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "head")

        migrated_engine = create_database_engine(database_url)
        try:
            application = Store(migrated_engine).list_career_applications()[0]
        finally:
            migrated_engine.dispose()

        self.assertEqual(application["id"], "legacy-contact-email")
        self.assertEqual(application["contact_name"], "Recruiter")
        self.assertEqual(application["contact_email"], "")

    def test_filtered_search_finds_a_match_after_the_first_unfiltered_page(self):
        base = career.validate_application_payload({
            "company": "Routine company",
            "job_title": "Backend developer",
        })
        records = []
        for index in range(1, 102):
            values = {**base, "company": f"Routine company {index}"}
            if index == 1:
                values.update({"company": "Rare target", "status": "interview"})
            records.append((f"career-{index:03d}", values))

        with patch("entropy_app.career_store.now", return_value="2026-11-15T00:00:00+00:00"):
            self.store.create_career_applications(records)

        unfiltered = self.store.list_career_applications_page(limit=100)
        filtered = self.store.list_career_applications_page(
            limit=100,
            search="RARE TARGET",
            status="interview",
        )

        self.assertEqual(unfiltered["total_count"], 101)
        self.assertTrue(unfiltered["has_more"])
        self.assertEqual(filtered["total_count"], 1)
        self.assertEqual([item["company"] for item in filtered["applications"]], ["Rare target"])

    def test_application_page_can_filter_by_exact_conversation_id(self):
        conversation_id = "entropy-career-target"
        other_conversation_id = "entropy-career-other"
        self.store.ensure_conversation(conversation_id, "Target career review")
        self.store.ensure_conversation(other_conversation_id, "Other career review")
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        records = [
            ("00000000-0000-0000-0000-000000000121", {**values, "conversation_id": conversation_id}),
            ("00000000-0000-0000-0000-000000000122", {**values, "conversation_id": conversation_id}),
            ("00000000-0000-0000-0000-000000000123", {**values, "conversation_id": other_conversation_id}),
        ]
        with patch("entropy_app.career_store.now", return_value="2026-11-15T00:00:00+00:00"):
            self.store.create_career_applications(records)

        page = self.store.list_career_applications_page(limit=1, conversation_id=conversation_id)
        missing = self.store.list_career_applications_page(conversation_id="entropy-career-missing")

        self.assertEqual(page["total_count"], 2)
        self.assertTrue(page["has_more"])
        self.assertEqual(page["applications"][0]["conversation_id"], conversation_id)
        self.assertEqual(missing["applications"], [])
        self.assertEqual(missing["total_count"], 0)

    def test_application_page_rejects_invalid_conversation_id_filter(self):
        for value in ("", " padded ", "x" * 65, "invalid\nid"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.list_career_applications_page(conversation_id=value)

    def test_application_due_filter_counts_all_matches_across_cursor_pages(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        records = [
            ("00000000-0000-0000-0000-000000000111", {**values, "follow_up_date": "2026-11-14", "status": "applied"}),
            ("00000000-0000-0000-0000-000000000112", {**values, "follow_up_date": "2026-11-15", "status": "interview"}),
            ("00000000-0000-0000-0000-000000000113", {**values, "follow_up_date": "2026-11-16", "status": "applied"}),
            ("00000000-0000-0000-0000-000000000114", {**values, "follow_up_date": "2026-11-14", "status": "offer"}),
        ]
        with patch("entropy_app.career_store.now", return_value="2026-11-15T00:00:00+00:00"):
            for application_id, payload in records:
                self.store.create_career_application(application_id, payload)

        first = self.store.list_career_applications_page(limit=1, due_by="2026-11-15")
        cursor = {
            "before_created_at": first["next_cursor"]["created_at"],
            "before_id": first["next_cursor"]["id"],
        }
        second = self.store.list_career_applications_page(limit=1, due_by="2026-11-15", **cursor)

        third_cursor = {
            "before_created_at": second["next_cursor"]["created_at"],
            "before_id": second["next_cursor"]["id"],
        }
        third = self.store.list_career_applications_page(limit=1, due_by="2026-11-15", **third_cursor)

        self.assertEqual(first["total_count"], 3)
        self.assertEqual(second["total_count"], 3)
        self.assertEqual(third["total_count"], 3)
        self.assertTrue(first["has_more"])
        self.assertTrue(second["has_more"])
        self.assertFalse(third["has_more"])
        returned_ids = {
            application["id"]
            for page in (first, second, third)
            for application in page["applications"]
        }
        self.assertEqual(returned_ids, {
            "00000000-0000-0000-0000-000000000111",
            "00000000-0000-0000-0000-000000000112",
            "00000000-0000-0000-0000-000000000114",
        })
        self.assertEqual(
            self.store.list_career_applications_page(status="applied")["total_count"],
            2,
        )

    def test_application_pages_do_not_skip_older_card_if_it_is_updated_between_pages(self):
        values = career.validate_application_payload({"company": "Example", "job_title": "Backend"})
        identifiers = [f"00000000-0000-0000-0000-{index:012d}" for index in range(1, 4)]
        with patch("entropy_app.career_store.now", return_value="2026-11-15T00:00:00+00:00"):
            for index, application_id in enumerate(identifiers):
                self.store.create_career_application(application_id, {**values, "company": f"Example {index}"})

        first = self.store.list_career_applications_page(limit=2)
        cursor = {
            "before_created_at": first["next_cursor"]["created_at"],
            "before_id": first["next_cursor"]["id"],
        }
        first_page_ids = {item["id"] for item in first["applications"]}
        remaining_id = next(
            application_id
            for application_id in identifiers
            if application_id not in first_page_ids
        )
        with patch("entropy_app.career_store.now", return_value="2026-11-15T00:01:00+00:00"):
            self.store.update_career_application(remaining_id, {"status": "preparing"})

        second = self.store.list_career_applications_page(limit=2, **cursor)

        self.assertEqual([item["id"] for item in second["applications"]], [remaining_id])
        self.assertFalse(second["has_more"])
        self.assertEqual(second["applications"][0]["updated_at"], "2026-11-15T00:01:00+00:00")

    def test_follow_up_date_persists_and_can_be_cleared(self):
        payload = career.validate_application_payload({
            "company": "Example",
            "job_title": "Backend developer",
            "follow_up_date": "2026-11-20",
        })
        created = self.store.create_career_application("application-follow-up", payload)
        updated = self.store.update_career_application(
            "application-follow-up",
            career.validate_application_payload({"follow_up_date": None}, partial=True),
        )

        self.assertEqual(created["follow_up_date"], "2026-11-20")
        self.assertIsNone(updated["follow_up_date"])
        events = self.store.list_career_application_activity("application-follow-up")
        self.assertEqual([event["event_type"] for event in events], ["follow_up_changed", "created"])
        self.assertEqual(events[0]["from_value"], "2026-11-20")
        self.assertIsNone(events[0]["to_value"])

    def test_activity_for_unknown_application_returns_none(self):
        self.assertIsNone(self.store.list_career_application_activity("missing"))

    def test_activity_migration_backfills_creation_for_existing_applications(self):
        database_path = Path(self.temp_dir.name) / "migration-backfill.db"
        database_url = f"sqlite:///{database_path.as_posix()}"
        config = Config("alembic.ini")
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "0004_career_follow_up_date")
        engine = create_database_engine(database_url)
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO career_applications (
                    id, company, job_title, source_url, location, salary_range,
                    status, notes, conversation_id, follow_up_date, created_at, updated_at
                ) VALUES (
                    'legacy-application', 'Example', 'Backend', '', '', '',
                    'applied', '', NULL, NULL, '2026-11-14T10:00:00+00:00', '2026-11-14T10:05:00+00:00'
                )
            """))
        engine.dispose()
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "head")

        migrated_engine = create_database_engine(database_url)
        try:
            migrated_store = Store(migrated_engine)
            events = migrated_store.list_career_application_activity("legacy-application")
            applications = migrated_store.list_career_applications()
        finally:
            migrated_engine.dispose()

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "created")
        self.assertEqual(events[0]["created_at"], "2026-11-14T10:00:00+00:00")
        self.assertEqual(applications[0]["contact_name"], "")
        self.assertEqual(applications[0]["contact_url"], "")

    def test_unknown_application_update_returns_none(self):
        self.assertIsNone(self.store.update_career_application("missing", {"status": "offer"}))


if __name__ == "__main__":
    unittest.main()
