import json
import os
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from unittest.mock import patch

from sqlalchemy import text

from app import EntropyHandler
from entropy_app.career import validate_application_payload
from entropy_app.database import create_database_engine
from entropy_app.store import Store
from tests.database_support import copy_migrated_database, temporary_test_directory


class CareerApplicationsApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = temporary_test_directory("career-api-")
        self.addCleanup(self.temp_dir.cleanup)
        database_path = copy_migrated_database(self.temp_dir.name, "career-api.db")
        database_url = f"sqlite:///{database_path.as_posix()}"
        engine = create_database_engine(database_url)
        self.addCleanup(engine.dispose)
        self.store = Store(engine)
        self.store.ensure_conversation("entropy-career-workspace", "Career search")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), EntropyHandler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(self.server.shutdown)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def _request(self, method, path, payload=None, headers=None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request_headers = {"Content-Type": "application/json"} if body is not None else {}
        request_headers.update(headers or {})
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            method=method,
            headers=request_headers,
        )
        return urlopen(request, timeout=3)

    def test_create_list_and_update_application(self):
        payload = {
            "company": "Example",
            "job_title": "Backend developer",
            "job_description": "Kafka and event processing.\nDistributed team.",
            "source_url": "https://jobs.example.com/42",
            "contact_name": "Recruiter",
            "contact_email": "recruiter@example.com",
            "contact_url": "https://www.linkedin.com/in/recruiter",
            "conversation_id": "entropy-career-workspace",
            "follow_up_date": "2026-11-20",
            "interest_rating": 4,
        }
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", payload) as response:
                created = json.loads(response.read().decode("utf-8"))["application"]
                self.assertEqual(response.status, 201)
                self.assertEqual(created["contact_name"], "Recruiter")
                self.assertEqual(created["contact_email"], "recruiter@example.com")
                self.assertEqual(created["interest_rating"], 4)
                self.assertEqual(created["job_description"], "Kafka and event processing.\nDistributed team.")
                self.assertNotIn("search_key", created)
            update_path = f"/api/career/applications/{created['id']}"
            with self._request("PATCH", update_path, {
                "status": "interview",
                "follow_up_date": None,
                "contact_name": "Hiring manager",
                "contact_email": "hiring@example.org",
                "interest_rating": 2,
            }) as response:
                updated = json.loads(response.read().decode("utf-8"))["application"]
            self.assertEqual(updated["interest_rating"], 2)
            with self._request("GET", "/api/career/applications") as response:
                applications = json.loads(response.read().decode("utf-8"))["applications"]
            with self._request("GET", f"/api/career/applications?{urlencode({'search': 'DISTRIBUTED TEAM'})}") as response:
                search_results = json.loads(response.read().decode("utf-8"))["applications"]
            with self._request("GET", f"{update_path}/activity") as response:
                activity = json.loads(response.read().decode("utf-8"))["events"]
            with self._request(
                "GET",
                f"/api/career/applications?{urlencode({'conversation_id': 'entropy-career-workspace', 'limit': 1})}",
            ) as response:
                linked_applications = json.loads(response.read().decode("utf-8"))

        self.assertEqual(updated["status"], "interview")
        self.assertNotIn("search_key", updated)
        self.assertEqual(updated["contact_name"], "Hiring manager")
        self.assertEqual(updated["contact_email"], "hiring@example.org")
        self.assertEqual(updated["contact_url"], "https://www.linkedin.com/in/recruiter")
        self.assertIsNone(updated["follow_up_date"])
        self.assertEqual(applications[0]["id"], created["id"])
        self.assertEqual(applications[0]["job_description"], created["job_description"])
        self.assertEqual([item["id"] for item in search_results], [created["id"]])
        self.assertEqual(applications[0]["contact_name"], "Hiring manager")
        self.assertEqual(applications[0]["contact_email"], "hiring@example.org")
        self.assertNotIn("search_key", applications[0])
        self.assertEqual(applications[0]["conversation_id"], "entropy-career-workspace")
        self.assertEqual(linked_applications["total_count"], 1)
        self.assertEqual(len(linked_applications["applications"]), 1)
        self.assertEqual(linked_applications["applications"][0]["id"], created["id"])
        self.assertEqual(
            {event["event_type"] for event in activity},
            {"created", "status_changed", "follow_up_changed"},
        )

    def test_delete_application_removes_its_activity_and_keeps_linked_conversation(self):
        conversation_id = "entropy-career-workspace"
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
                "conversation_id": conversation_id,
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            application_path = f"/api/career/applications/{application['id']}"
            with self._request("POST", f"{application_path}/activity", {
                "activity_type": "contact",
                "note": "Написал рекрутеру.",
            }):
                pass
            with self._request("POST", f"{application_path}/action-items", {
                "title": "Подготовить follow-up",
                "due_date": "2026-11-27",
            }):
                pass

            with self.store.engine.connect() as db:
                activity_before_delete = db.execute(
                    text("SELECT count(*) FROM career_application_activity WHERE application_id=:id"),
                    {"id": application["id"]},
                ).scalar_one()
                actions_before_delete = db.execute(
                    text("SELECT count(*) FROM career_application_action_items WHERE application_id=:id"),
                    {"id": application["id"]},
                ).scalar_one()
            with self._request("DELETE", application_path) as response:
                deleted = json.loads(response.read().decode("utf-8"))
            with self._request("GET", "/api/career/applications") as response:
                applications = json.loads(response.read().decode("utf-8"))["applications"]
            with self._request("GET", f"/api/conversations/{conversation_id}") as response:
                conversation = json.loads(response.read().decode("utf-8"))["conversation"]
            with self.store.engine.connect() as db:
                activity_after_delete = db.execute(
                    text("SELECT count(*) FROM career_application_activity WHERE application_id=:id"),
                    {"id": application["id"]},
                ).scalar_one()
                actions_after_delete = db.execute(
                    text("SELECT count(*) FROM career_application_action_items WHERE application_id=:id"),
                    {"id": application["id"]},
                ).scalar_one()

        self.assertGreaterEqual(activity_before_delete, 2)
        self.assertEqual(actions_before_delete, 1)
        self.assertEqual(deleted, {"deleted": True})
        self.assertEqual(applications, [])
        self.assertEqual(activity_after_delete, 0)
        self.assertEqual(actions_after_delete, 0)
        self.assertEqual(conversation["id"], conversation_id)

    def test_delete_unknown_career_application_returns_not_found(self):
        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as response:
                self._request("DELETE", "/api/career/applications/00000000-0000-0000-0000-000000000000")
            payload = json.loads(response.exception.read().decode("utf-8"))
            response.exception.close()

        self.assertEqual(response.exception.code, 404)
        self.assertIn("не найдена", payload["error"])

    def test_conversation_link_changes_appear_in_application_activity(self):
        conversation_id = f"entropy-career-{uuid.uuid4()}"
        self.store.ensure_conversation(conversation_id, "Career review")
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            path = f"/api/career/applications/{application['id']}"
            with self._request("PATCH", path, {"conversation_id": conversation_id}):
                pass
            with self._request("GET", f"{path}/activity") as response:
                events = json.loads(response.read().decode("utf-8"))["events"]

        self.assertEqual(events[0]["event_type"], "conversation_linked")
        self.assertIsNone(events[0]["from_value"])
        self.assertEqual(events[0]["to_value"], conversation_id)

    def test_application_list_rejects_malformed_conversation_filter(self):
        invalid_ids = ("", " padded ", "x" * 65, "invalid\nid")
        with patch("app.STORE", self.store):
            for conversation_id in invalid_ids:
                with self.subTest(conversation_id=conversation_id), self.assertRaises(HTTPError) as raised:
                    self._request(
                        "GET",
                        f"/api/career/applications?{urlencode({'conversation_id': conversation_id})}",
                    )
                self.assertEqual(raised.exception.code, 400)
                raised.exception.close()

    def test_application_summary_counts_all_stages_and_due_follow_ups(self):
        base = {
            "source_url": "",
            "contact_name": "",
            "contact_url": "",
            "location": "",
            "salary_range": "",
            "notes": "",
            "conversation_id": None,
        }
        records = [
            ("saved", "saved", "2026-11-14"),
            ("interview", "interview", "2026-11-15"),
            ("offer", "offer", "2026-11-01"),
            ("future", "applied", "2026-11-16"),
            ("last day", "applied", "2026-11-22"),
            ("outside window", "saved", "2026-11-23"),
            ("closed", "archived", "2026-11-18"),
            ("no response", "no_response", "2026-11-14"),
            ("withdrawn", "withdrawn", "2026-11-14"),
        ]
        for company, status, follow_up_date in records:
            self.store.create_career_application(
                str(uuid.uuid4()),
                {
                    **base,
                    "company": company,
                    "job_title": "Backend developer",
                    "status": status,
                    "follow_up_date": follow_up_date,
                },
            )

        with patch("app.STORE", self.store):
            with self._request(
                "GET",
                "/api/career/applications/summary?as_of_date=2026-11-15",
            ) as response:
                summary = json.loads(response.read().decode("utf-8"))

        self.assertEqual(summary["total_count"], 9)
        self.assertEqual(summary["status_counts"], {
            "saved": 2,
            "preparing": 0,
            "applied": 2,
            "interview": 1,
            "offer": 1,
            "rejected": 0,
            "no_response": 1,
            "withdrawn": 1,
            "archived": 1,
        })
        self.assertEqual(summary["due_follow_up_count"], 3)
        self.assertEqual(summary["upcoming_follow_up_count"], 2)
        self.assertEqual(summary["reached_stages"], {
            "submitted_count": 6,
            "interview_count": 1,
            "offer_count": 1,
        })
        self.assertEqual(summary["as_of_date"], "2026-11-15")

    def test_application_summary_keeps_historically_reached_stages(self):
        application_id = str(uuid.uuid4())
        self.store.create_career_application(application_id, {
            "company": "Example",
            "job_title": "Backend developer",
            "job_description": "",
            "source_url": "",
            "contact_name": "",
            "contact_email": "",
            "contact_url": "",
            "location": "",
            "salary_range": "",
            "status": "saved",
            "notes": "",
            "conversation_id": None,
            "follow_up_date": None,
            "interest_rating": None,
        })
        for status in ("applied", "interview", "rejected", "archived"):
            self.store.update_career_application(application_id, {"status": status})

        with patch("app.STORE", self.store):
            with self._request(
                "GET",
                "/api/career/applications/summary?as_of_date=2026-11-25",
            ) as response:
                summary = json.loads(response.read().decode("utf-8"))

        self.assertEqual(summary["status_counts"]["archived"], 1)
        self.assertEqual(summary["reached_stages"], {
            "submitted_count": 1,
            "interview_count": 1,
            "offer_count": 0,
        })

    def test_upcoming_follow_up_filter_is_global_and_uses_seven_day_window(self):
        base = {
            "job_title": "Backend developer",
            "source_url": "",
            "contact_name": "",
            "contact_url": "",
            "location": "",
            "salary_range": "",
            "notes": "",
            "conversation_id": None,
        }
        records = [
            ("00000000-0000-0000-0000-000000000301", "Overdue", "applied", "2026-11-14"),
            ("00000000-0000-0000-0000-000000000302", "Today", "interview", "2026-11-15"),
            ("00000000-0000-0000-0000-000000000303", "Tomorrow", "saved", "2026-11-16"),
            ("00000000-0000-0000-0000-000000000304", "Last day", "preparing", "2026-11-22"),
            ("00000000-0000-0000-0000-000000000305", "Outside", "saved", "2026-11-23"),
            ("00000000-0000-0000-0000-000000000306", "Offer", "offer", "2026-11-18"),
            ("00000000-0000-0000-0000-000000000307", "Archived", "archived", "2026-11-17"),
        ]
        for application_id, company, status, follow_up_date in records:
            self.store.create_career_application(
                application_id,
                {
                    **base,
                    "company": company,
                    "status": status,
                    "follow_up_date": follow_up_date,
                },
            )

        query = urlencode({
            "filter": "follow_up_week",
            "as_of_date": "2026-11-15",
        })
        with patch("app.STORE", self.store):
            with self._request("GET", f"/api/career/applications?{query}") as response:
                result = json.loads(response.read().decode("utf-8"))

        self.assertEqual(result["total_count"], 3)
        self.assertEqual(
            {item["company"] for item in result["applications"]},
            {"Tomorrow", "Last day", "Offer"},
        )

    def test_upcoming_follow_up_filter_requires_a_valid_as_of_date(self):
        with patch("app.STORE", self.store):
            for query in (
                "filter=follow_up_week",
                "filter=follow_up_week&as_of_date=2026-02-30",
            ):
                with self.subTest(query=query):
                    with self.assertRaises(HTTPError) as error:
                        self._request("GET", f"/api/career/applications?{query}")
                    self.assertEqual(error.exception.code, 400)
                    error.exception.close()

    def test_application_summary_rejects_invalid_local_date(self):
        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as error:
                self._request(
                    "GET",
                    "/api/career/applications/summary?as_of_date=2026-02-30",
                )

        self.assertEqual(error.exception.code, 400)
        error.exception.close()

    def test_list_applications_uses_validated_stable_page_cursor(self):
        values = {
            "company": "Example",
            "job_title": "Backend",
            "source_url": "",
            "contact_name": "",
            "contact_url": "",
            "location": "",
            "salary_range": "",
            "status": "saved",
            "notes": "",
            "conversation_id": None,
            "follow_up_date": None,
        }
        identifiers = [str(uuid.UUID(int=index)) for index in range(1, 4)]
        for index, application_id in enumerate(identifiers):
            self.store.create_career_application(application_id, {**values, "company": f"Example {index}"})

        with patch("app.STORE", self.store):
            with self._request("GET", "/api/career/applications?limit=2") as response:
                first = json.loads(response.read().decode("utf-8"))
            self.assertTrue(first["has_more"])
            self.assertIsNotNone(first["next_cursor"])
            query = urlencode({
                "limit": 2,
                "before_created_at": first["next_cursor"]["created_at"],
                "before_id": first["next_cursor"]["id"],
            })
            with self._request("GET", f"/api/career/applications?{query}") as response:
                second = json.loads(response.read().decode("utf-8"))

        self.assertFalse(second["has_more"])
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(
            {item["id"] for item in first["applications"] + second["applications"]},
            {item["id"] for item in self.store.list_career_applications()},
        )
        self.assertEqual(len(first["applications"] + second["applications"]), 3)

    def test_list_applications_filters_globally_and_reports_match_count(self):
        base = {
            "job_title": "Backend developer",
            "source_url": "",
            "contact_name": "",
            "contact_url": "",
            "location": "",
            "salary_range": "",
            "notes": "",
            "conversation_id": None,
            "follow_up_date": None,
        }
        records = [
            ("00000000-0000-0000-0000-000000000201", {**base, "company": "Альфа", "status": "applied", "follow_up_date": "2026-11-14"}),
            ("00000000-0000-0000-0000-000000000202", {**base, "company": "Бета", "contact_name": "Алия Иванова", "status": "interview", "follow_up_date": "2026-11-15"}),
            ("00000000-0000-0000-0000-000000000203", {**base, "company": "Гамма", "status": "offer", "follow_up_date": "2026-11-14"}),
        ]
        with patch("entropy_app.career_store.now", return_value="2026-11-15T00:00:00+00:00"):
            for application_id, values in records:
                self.store.create_career_application(application_id, values)

        search_query = urlencode({"search": "АЛИЯ"})
        due_query = urlencode({"filter": "follow_up", "as_of_date": "2026-11-15", "limit": 1})
        with patch("app.STORE", self.store):
            with self._request("GET", f"/api/career/applications?{search_query}") as response:
                searched = json.loads(response.read().decode("utf-8"))
            with self._request("GET", f"/api/career/applications?{due_query}") as response:
                due = json.loads(response.read().decode("utf-8"))

        self.assertEqual(searched["total_count"], 1)
        self.assertEqual(searched["applications"][0]["contact_name"], "Алия Иванова")
        self.assertEqual(due["total_count"], 3)
        self.assertEqual(len(due["applications"]), 1)
        self.assertTrue(due["has_more"])

    def test_list_applications_rejects_invalid_page_parameters(self):
        with patch("app.STORE", self.store):
            for path in (
                "/api/career/applications?limit=101",
                "/api/career/applications?unknown=1",
                "/api/career/applications?filter=unknown",
                "/api/career/applications?filter=follow_up",
                "/api/career/applications?filter=all&as_of_date=2026-11-15",
                f"/api/career/applications?search={'x' * 201}",
                "/api/career/applications?before_id=00000000-0000-0000-0000-000000000001",
                "/api/career/applications?before_created_at=2026-11-15T00%3A00%3A00%2B00%3A00&before_id=not-a-uuid",
            ):
                with self.subTest(path=path), self.assertRaises(HTTPError) as response:
                    self._request("GET", path)
                self.assertEqual(response.exception.code, 400)
                response.exception.close()

    def test_csv_import_validates_every_row_before_saving_any(self):
        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as response:
                self._request("POST", "/api/career/applications/import", {
                    "rows": [
                        {"row_number": 2, "values": {"company": "Example", "job_title": "Backend"}},
                        {"row_number": 3, "values": {"company": "Missing title", "job_title": ""}},
                        {"row_number": 4, "values": {
                            "company": "Unsafe contact",
                            "job_title": "Backend",
                            "contact_email": "recruiter@localhost",
                        }},
                    ],
                })
            payload = json.loads(response.exception.read().decode("utf-8"))
            response.exception.close()
            applications = self.store.list_career_applications()

        self.assertEqual(response.exception.code, 400)
        self.assertIn("Строка 3", payload["error"])
        self.assertIn("Строка 4", payload["error"])
        self.assertIn("email контакта", payload["error"])
        self.assertIn("Ни одна запись не сохранена", payload["error"])
        self.assertEqual(applications, [])

    def test_career_api_rejects_nul_text_before_database_write(self):
        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as create_response:
                self._request("POST", "/api/career/applications", {
                    "company": "Unsafe\x00Company",
                    "job_title": "Backend",
                })
            create_payload = json.loads(create_response.exception.read().decode("utf-8"))
            create_response.exception.close()

            with self.assertRaises(HTTPError) as import_response:
                self._request("POST", "/api/career/applications/import", {
                    "rows": [
                        {"row_number": 2, "values": {"company": "Valid", "job_title": "Backend"}},
                        {"row_number": 3, "values": {"company": "Also valid", "job_title": "Platform", "notes": "Unsafe\x00note"}},
                    ],
                })
            import_payload = json.loads(import_response.exception.read().decode("utf-8"))
            import_response.exception.close()
            applications = self.store.list_career_applications()

        self.assertEqual(create_response.exception.code, 400)
        self.assertIn("недопустимый нулевой символ", create_payload["error"])
        self.assertIn("название компании", create_payload["error"])
        self.assertEqual(import_response.exception.code, 400)
        self.assertIn("Строка 3", import_payload["error"])
        self.assertIn("Ни одна запись не сохранена", import_payload["error"])
        self.assertIn("заметки", import_payload["error"])
        self.assertEqual(applications, [])

    def test_career_application_writes_reject_cross_site_browser_origins(self):
        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as response:
                self._request(
                    "POST",
                    "/api/career/applications",
                    {"company": "Example", "job_title": "Backend"},
                    headers={"Origin": "https://untrusted.example"},
                )
            create_payload = json.loads(response.exception.read().decode("utf-8"))
            response.exception.close()

            with self._request("POST", "/api/career/applications", {"company": "Example", "job_title": "Backend"}) as created_response:
                application = json.loads(created_response.read().decode("utf-8"))["application"]
            with self.assertRaises(HTTPError) as patch_response:
                self._request(
                    "PATCH",
                    f"/api/career/applications/{application['id']}",
                    {"status": "applied"},
                    headers={"Origin": "https://untrusted.example"},
                )
            patch_payload = json.loads(patch_response.exception.read().decode("utf-8"))
            patch_response.exception.close()

            with self.assertRaises(HTTPError) as delete_response:
                self._request(
                    "DELETE",
                    f"/api/career/applications/{application['id']}",
                    headers={"Origin": "https://untrusted.example"},
                )
            delete_payload = json.loads(delete_response.exception.read().decode("utf-8"))
            delete_response.exception.close()

            with self.assertRaises(HTTPError) as import_response:
                self._request(
                    "POST",
                    "/api/career/applications/import",
                    {"rows": [{"row_number": 2, "values": {"company": "Example", "job_title": "Backend"}}]},
                    headers={"Origin": "https://untrusted.example"},
                )
            import_payload = json.loads(import_response.exception.read().decode("utf-8"))
            import_response.exception.close()
            applications = self.store.list_career_applications()

        self.assertEqual(response.exception.code, 403)
        self.assertEqual(patch_response.exception.code, 403)
        self.assertEqual(delete_response.exception.code, 403)
        self.assertEqual(import_response.exception.code, 403)
        for payload in (create_payload, patch_payload, delete_payload, import_payload):
            self.assertIn("локального рабочего пространства", payload["error"])
        self.assertEqual(applications[0]["status"], "saved")
        self.assertEqual(len(applications), 1)

    def test_career_application_accepts_configured_compose_frontend_port(self):
        origin_headers = {"Origin": "http://127.0.0.1:5186"}
        payload = {"company": "Example", "job_title": "Backend"}

        with patch("app.STORE", self.store), patch.dict(os.environ, {"ENTROPY_LOCAL_FRONTEND_PORT": ""}):
            with self.assertRaises(HTTPError) as unconfigured_response:
                self._request("POST", "/api/career/applications", payload, headers=origin_headers)
            unconfigured_response.exception.close()

            with patch.dict(os.environ, {"ENTROPY_LOCAL_FRONTEND_PORT": "5186"}):
                with self._request("POST", "/api/career/applications", payload, headers=origin_headers) as response:
                    created = json.loads(response.read().decode("utf-8"))["application"]

        self.assertEqual(unconfigured_response.exception.code, 403)
        self.assertEqual(response.status, 201)
        self.assertEqual(created["company"], "Example")

    def test_csv_import_commits_all_rows_and_creation_history(self):
        rows = [
            {"row_number": 2, "values": {"company": "Example A", "job_title": "Backend", "status": "applied"}},
            {"row_number": 3, "values": {"company": "Example B", "job_title": "Platform", "follow_up_date": "2026-11-20"}},
        ]
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications/import", {"rows": rows}) as response:
                payload = json.loads(response.read().decode("utf-8"))
            activity = [self.store.list_career_application_activity(item["id"]) for item in payload["applications"]]

        self.assertEqual(response.status, 201)
        self.assertEqual(payload["imported_count"], 2)
        self.assertEqual([item["company"] for item in payload["applications"]], ["Example A", "Example B"])
        self.assertEqual([[event["event_type"] for event in history] for history in activity], [["created"], ["created"]])

    def test_csv_import_rolls_back_the_whole_batch_on_database_failure(self):
        with self.store.engine.begin() as db:
            db.execute(text("""
                CREATE TRIGGER fail_one_career_import
                BEFORE INSERT ON career_applications
                WHEN NEW.company = 'Reject this row'
                BEGIN
                    SELECT RAISE(ABORT, 'injected import failure');
                END;
            """))

        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as response:
                self._request("POST", "/api/career/applications/import", {
                    "rows": [
                        {"row_number": 2, "values": {"company": "Would be inserted first", "job_title": "Backend"}},
                        {"row_number": 3, "values": {"company": "Reject this row", "job_title": "Platform"}},
                    ],
                })
            payload = json.loads(response.exception.read().decode("utf-8"))
            response.exception.close()
            applications = self.store.list_career_applications()

        self.assertEqual(response.exception.code, 503)
        self.assertIn("откатила всю операцию", payload["error"])
        self.assertEqual(applications, [])

    def test_new_career_chat_can_be_linked_back_to_its_application(self):
        with patch("app.STORE", self.store), patch("app.WORKERS.submit") as submit:
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]

            conversation_id = f"entropy-career-{uuid.uuid4()}"
            with self._request("POST", "/api/chat", {
                "message": "Разбери вакансию Backend developer в Example.",
                "conversation_id": conversation_id,
                "workspace": "career",
                "output_token_limits": {"entropy": 300, "veltrics": 300, "psyche": 300},
            }) as response:
                chat = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.status, 202)

            with self._request(
                "PATCH",
                f"/api/career/applications/{application['id']}",
                {"conversation_id": chat["conversation_id"]},
            ) as response:
                updated = json.loads(response.read().decode("utf-8"))["application"]

            with self._request("GET", f"/api/conversations/{conversation_id}") as response:
                messages = json.loads(response.read().decode("utf-8"))["messages"]

        submit.assert_called_once()
        self.assertEqual(chat["conversation_id"], conversation_id)
        self.assertEqual(updated["conversation_id"], conversation_id)
        self.assertEqual(messages[0]["conversation_id"], conversation_id)
        self.assertEqual(messages[0]["speaker"], "Kars")

    def test_api_returns_not_found_for_unknown_application_activity(self):
        with patch("app.STORE", self.store):
            for path in (
                "/api/career/applications/00000000-0000-0000-0000-000000000000/activity",
                "/api/career/applications/entropy-career-not-a-uuid/activity",
            ):
                with self.subTest(path=path):
                    with self.assertRaises(HTTPError) as response:
                        self._request("GET", path)
                    self.assertEqual(response.exception.code, 404)
                    response.exception.close()

    def test_legacy_prefixed_application_ids_support_history_and_updates(self):
        application_id = f"entropy-career-{uuid.uuid4()}"
        self.store.create_career_application(
            application_id,
            validate_application_payload({
                "company": "Legacy example",
                "job_title": "Backend developer",
            }),
        )
        application_path = f"/api/career/applications/{application_id}"

        with patch("app.STORE", self.store):
            with self._request("GET", f"{application_path}/activity") as response:
                initial_events = json.loads(response.read().decode("utf-8"))["events"]
            with self._request("PATCH", application_path, {"status": "interview"}) as response:
                updated = json.loads(response.read().decode("utf-8"))["application"]
            with self._request("POST", f"{application_path}/activity", {
                "activity_type": "interview",
                "note": "Обсудили следующий этап.",
            }) as response:
                created_event = json.loads(response.read().decode("utf-8"))["event"]
            with self._request("GET", f"{application_path}/activity") as response:
                events = json.loads(response.read().decode("utf-8"))["events"]

        self.assertEqual(updated["id"], application_id)
        self.assertEqual(updated["status"], "interview")
        self.assertEqual([event["event_type"] for event in initial_events], ["created"])
        self.assertEqual(created_event["event_type"], "manual_interview")
        self.assertEqual(events[0], created_event)

    def test_manual_career_activity_is_saved_and_returned_in_history(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            activity_url = f"/api/career/applications/{application['id']}/activity"
            with self._request("POST", activity_url, {
                "activity_type": "interview",
                "note": "  Обсудили команду и следующий этап.  ",
            }) as response:
                created_event = json.loads(response.read().decode("utf-8"))["event"]
            with self._request("GET", activity_url) as response:
                events = json.loads(response.read().decode("utf-8"))["events"]

        self.assertEqual(response.status, 200)
        self.assertEqual(created_event["event_type"], "manual_interview")
        self.assertEqual(created_event["note"], "Обсудили команду и следующий этап.")
        self.assertEqual(events[0], created_event)

    def test_message_draft_is_saved_loaded_updated_and_deleted(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            draft_url = f"/api/career/applications/{application['id']}/message-draft"

            with self._request("GET", draft_url) as response:
                self.assertIsNone(json.loads(response.read().decode("utf-8"))["draft"])
            with self._request("POST", draft_url, {"text": "  First message  "}) as response:
                first = json.loads(response.read().decode("utf-8"))["draft"]
            with self._request("POST", draft_url, {"text": "Updated message"}) as response:
                updated = json.loads(response.read().decode("utf-8"))["draft"]
            with self._request("GET", draft_url) as response:
                loaded = json.loads(response.read().decode("utf-8"))["draft"]

            self.assertEqual(first["text"], "  First message  ")
            self.assertEqual(updated["text"], "Updated message")
            self.assertEqual(loaded, updated)
            self.assertIn("updated_at", loaded)

            with self._request("DELETE", draft_url) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8")), {"deleted": True})
            with self._request("GET", draft_url) as response:
                self.assertIsNone(json.loads(response.read().decode("utf-8"))["draft"])

    def test_message_draft_rejects_invalid_payload_and_untrusted_origin(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            draft_url = f"/api/career/applications/{application['id']}/message-draft"

            invalid_payloads = (
                {"text": "  "},
                {"text": "x" * 2_001},
                {"text": "Contains\x00nul"},
                {"text": "Valid", "extra": True},
            )
            failures = []
            for payload in invalid_payloads:
                with self.assertRaises(HTTPError) as response:
                    self._request("POST", draft_url, payload)
                failures.append(response.exception)

            with self.assertRaises(HTTPError) as untrusted_write:
                self._request(
                    "POST",
                    draft_url,
                    {"text": "Must remain local"},
                    headers={"Origin": "https://attacker.example"},
                )
            with self.assertRaises(HTTPError) as untrusted_read:
                self._request(
                    "GET",
                    draft_url,
                    headers={"Origin": "https://attacker.example"},
                )
            empty_draft = self.store.get_career_application_message_draft(application["id"])

        self.assertEqual([error.code for error in failures], [400] * len(invalid_payloads))
        for error in failures:
            error.close()
        self.assertEqual(untrusted_write.exception.code, 403)
        self.assertEqual(untrusted_read.exception.code, 403)
        untrusted_write.exception.close()
        untrusted_read.exception.close()
        self.assertEqual(empty_draft, {"text": None, "updated_at": None})

    def test_action_items_are_scoped_to_application_and_transition_reversibly(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            with self._request("POST", "/api/career/applications", {
                "company": "Other Example",
                "job_title": "Platform engineer",
            }) as response:
                other_application = json.loads(response.read().decode("utf-8"))["application"]

            collection_url = f"/api/career/applications/{application['id']}/action-items"
            with self._request("POST", collection_url, {
                "title": "Познакомиться с командой",
                "due_date": "2026-12-01",
            }) as response:
                later_item = json.loads(response.read().decode("utf-8"))["item"]
                self.assertEqual(response.status, 201)
            with self._request("POST", collection_url, {
                "title": "Проверить ответ рекрутера",
                "due_date": "2026-11-25",
            }) as response:
                earlier_item = json.loads(response.read().decode("utf-8"))["item"]
            with self._request("GET", collection_url) as response:
                items = json.loads(response.read().decode("utf-8"))["items"]
            with self._request("GET", f"/api/career/applications/{other_application['id']}/action-items") as response:
                other_items = json.loads(response.read().decode("utf-8"))["items"]

            update_url = f"{collection_url}/{earlier_item['id']}"
            with self._request("PATCH", update_url, {"status": "completed"}) as response:
                completed = json.loads(response.read().decode("utf-8"))["item"]
            with self._request("PATCH", update_url, {"status": "planned"}) as response:
                reopened = json.loads(response.read().decode("utf-8"))["item"]
            with self._request("PATCH", update_url, {
                "title": "  Уточнить статус у рекрутера  ",
                "due_date": "2026-11-28",
            }) as response:
                edited = json.loads(response.read().decode("utf-8"))["item"]
                self.assertEqual(response.status, 200)
            with self.assertRaises(HTTPError) as invalid_edit:
                self._request("PATCH", update_url, {
                    "title": "Исправить дату",
                    "due_date": "2026-02-30",
                })
            invalid_edit.exception.close()
            with self.assertRaises(HTTPError) as untrusted_edit:
                self._request(
                    "PATCH",
                    update_url,
                    {"title": "Не сохранять", "due_date": "2026-11-29"},
                    headers={"Origin": "https://attacker.example"},
                )
            untrusted_edit.exception.close()
            with self.assertRaises(HTTPError) as wrong_application:
                self._request(
                    "PATCH",
                    f"/api/career/applications/{other_application['id']}/action-items/{later_item['id']}",
                    {"status": "completed"},
                )
            wrong_application.exception.close()
            with self._request("PATCH", f"{collection_url}/{later_item['id']}", {
                "status": "cancelled",
            }) as response:
                cancelled = json.loads(response.read().decode("utf-8"))["item"]

        self.assertEqual([item["id"] for item in items], [earlier_item["id"], later_item["id"]])
        self.assertEqual(other_items, [])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(reopened["status"], "planned")
        self.assertEqual(edited["title"], "Уточнить статус у рекрутера")
        self.assertEqual(edited["due_date"], "2026-11-28")
        self.assertEqual(edited["status"], "planned")
        self.assertEqual(invalid_edit.exception.code, 400)
        self.assertEqual(untrusted_edit.exception.code, 403)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(wrong_application.exception.code, 404)

    def test_action_items_overview_counts_due_dates_and_returns_full_application(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
                "contact_email": "recruiter@example.org",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            with self._request("POST", "/api/career/applications", {
                "company": "Other Example",
                "job_title": "Platform engineer",
            }) as response:
                other_application = json.loads(response.read().decode("utf-8"))["application"]
            collection_url = f"/api/career/applications/{application['id']}/action-items"
            created_items = []
            for title, due_date, owner in (
                ("Yesterday", "2026-11-22", application),
                ("Today", "2026-11-23", application),
                ("This week", "2026-11-27", other_application),
                ("Later", "2026-12-02", other_application),
            ):
                with self._request("POST", f"/api/career/applications/{owner['id']}/action-items", {
                    "title": title,
                    "due_date": due_date,
                }) as response:
                    created_items.append(json.loads(response.read().decode("utf-8"))["item"])
            with self._request(
                "PATCH",
                f"{collection_url}/{created_items[1]['id']}",
                {"status": "completed"},
            ):
                pass

            with self._request("GET", "/api/career/action-items?as_of_date=2026-11-23&limit=3") as response:
                result = json.loads(response.read().decode("utf-8"))
            with self.assertRaises(HTTPError) as invalid_date:
                self._request("GET", "/api/career/action-items?as_of_date=2026-02-30")
            invalid_date.exception.close()

        self.assertEqual(result["planned_count"], 3)
        self.assertEqual(result["due_count"], 1)
        self.assertEqual(result["upcoming_count"], 1)
        self.assertEqual(result["as_of_date"], "2026-11-23")
        self.assertEqual([entry["item"]["title"] for entry in result["items"]], [
            "Yesterday",
            "This week",
            "Later",
        ])
        first = result["items"][0]
        self.assertEqual(first["application"]["id"], application["id"])
        self.assertEqual(first["application"]["company"], "Example")
        self.assertEqual(first["application"]["contact_email"], "recruiter@example.org")
        self.assertNotIn("search_key", first["application"])
        self.assertEqual(invalid_date.exception.code, 400)

    def test_action_items_reject_invalid_payloads_and_untrusted_origin(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            collection_url = f"/api/career/applications/{application['id']}/action-items"
            with self.assertRaises(HTTPError) as bad_date:
                self._request("POST", collection_url, {
                    "title": "Follow up",
                    "due_date": "2026-02-30",
                })
            bad_date.exception.close()
            with self.assertRaises(HTTPError) as wrong_origin:
                self._request(
                    "POST",
                    collection_url,
                    {"title": "Follow up", "due_date": "2026-11-27"},
                    headers={"Origin": "https://attacker.example"},
                )
            wrong_origin.exception.close()
            with self.assertRaises(HTTPError) as missing_application:
                self._request("GET", "/api/career/applications/00000000-0000-0000-0000-000000000000/action-items")
            missing_application.exception.close()
            items = self.store.list_career_application_action_items(application["id"])

        self.assertEqual(bad_date.exception.code, 400)
        self.assertEqual(wrong_origin.exception.code, 403)
        self.assertEqual(missing_application.exception.code, 404)
        self.assertEqual(items, [])

    def test_manual_career_activity_retry_returns_original_event(self):
        request_id = str(uuid.uuid4())
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            activity_url = f"/api/career/applications/{application['id']}/activity"
            payload = {
                "activity_type": "contact",
                "note": "Sent an application",
                "request_id": request_id,
            }
            with self._request("POST", activity_url, payload) as response:
                created = json.loads(response.read().decode("utf-8"))["event"]
            with self._request("POST", activity_url, payload) as response:
                retried = json.loads(response.read().decode("utf-8"))["event"]
            with self._request("GET", activity_url) as response:
                events = json.loads(response.read().decode("utf-8"))["events"]

        self.assertEqual(created["id"], retried["id"])
        self.assertEqual(
            [event["event_type"] for event in events].count("manual_contact"),
            1,
        )

    def test_manual_career_activity_request_id_conflict_returns_409(self):
        request_id = str(uuid.uuid4())
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            activity_url = f"/api/career/applications/{application['id']}/activity"
            with self._request("POST", activity_url, {
                "activity_type": "contact",
                "note": "Sent a message",
                "request_id": request_id,
            }):
                pass
            with self.assertRaises(HTTPError) as response:
                self._request("POST", activity_url, {
                    "activity_type": "interview",
                    "note": "Different action",
                    "request_id": request_id,
                })
            body = json.loads(response.exception.read().decode("utf-8"))
            response.exception.close()

        self.assertEqual(response.exception.code, 409)
        self.assertIn("уже использован", body["error"])

    def test_manual_career_activity_rejects_invalid_data_without_writing(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            activity_url = f"/api/career/applications/{application['id']}/activity"
            with self.assertRaises(HTTPError) as invalid_type:
                self._request("POST", activity_url, {"activity_type": "offer_claimed", "note": "Offer"})
            invalid_type.exception.close()
            with self.assertRaises(HTTPError) as blank_note:
                self._request("POST", activity_url, {"activity_type": "contact", "note": "  "})
            blank_note.exception.close()
            events = self.store.list_career_application_activity(application["id"])

        self.assertEqual(invalid_type.exception.code, 400)
        self.assertEqual(blank_note.exception.code, 400)
        self.assertEqual([event["event_type"] for event in events], ["created"])

    def test_manual_career_activity_rejects_non_local_origin(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]
            with self.assertRaises(HTTPError) as response:
                self._request(
                    "POST",
                    f"/api/career/applications/{application['id']}/activity",
                    {"activity_type": "contact", "note": "Sent a message"},
                    headers={"Origin": "https://attacker.example"},
                )
            payload = json.loads(response.exception.read().decode("utf-8"))
            response.exception.close()
            events = self.store.list_career_application_activity(application["id"])

        self.assertEqual(response.exception.code, 403)
        self.assertIn("локального рабочего пространства", payload["error"])
        self.assertEqual([event["event_type"] for event in events], ["created"])

    def test_career_tracker_reads_reject_non_local_origin(self):
        with patch("app.STORE", self.store):
            with self._request("POST", "/api/career/applications", {
                "company": "Example",
                "job_title": "Backend developer",
            }) as response:
                application = json.loads(response.read().decode("utf-8"))["application"]

            paths = (
                "/api/career/applications",
                "/api/career/applications/summary?as_of_date=2026-11-15",
                f"/api/career/applications/{application['id']}/activity",
                f"/api/career/applications/{application['id']}/action-items",
                f"/api/career/applications/{application['id']}/message-draft",
            )
            failures = []
            for path in paths:
                with self.assertRaises(HTTPError) as response:
                    self._request("GET", path, headers={"Origin": "https://attacker.example"})
                failures.append(response.exception)

        self.assertEqual([error.code for error in failures], [403, 403, 403, 403, 403])
        for error in failures:
            payload = json.loads(error.read().decode("utf-8"))
            error.close()
            self.assertIn("локального рабочего пространства", payload["error"])

    def test_api_rejects_invalid_follow_up_date(self):
        with patch("app.STORE", self.store):
            with self.assertRaises(HTTPError) as response:
                self._request("POST", "/api/career/applications", {
                    "company": "Example",
                    "job_title": "Backend",
                    "follow_up_date": "2026-02-30",
                })
        self.assertEqual(response.exception.code, 400)
        response.exception.close()

    def test_api_rejects_invalid_urls_and_nonexistent_conversation_links(self):
        with patch("app.STORE", self.store):
            for source_url in (
                "http://jobs.example/42",
                "https://localhost/42",
                "https://192.168.1.10/42",
                "https://127.1/42",
            ):
                with self.subTest(source_url=source_url):
                    bad_url = {
                        "company": "Example",
                        "job_title": "Backend",
                        "source_url": source_url,
                    }
                    with self.assertRaises(HTTPError) as invalid_url_response:
                        self._request("POST", "/api/career/applications", bad_url)
                    self.assertEqual(invalid_url_response.exception.code, 400)
                    invalid_url_response.exception.close()

            bad_contact_url = {
                "company": "Example",
                "job_title": "Backend",
                "contact_url": "http://linkedin.example/person",
            }
            with self.assertRaises(HTTPError) as invalid_contact_response:
                self._request("POST", "/api/career/applications", bad_contact_url)
            contact_error = json.loads(invalid_contact_response.exception.read().decode("utf-8"))
            invalid_contact_response.exception.close()

            bad_contact_email = {
                "company": "Example",
                "job_title": "Backend",
                "contact_email": "recruiter@localhost",
            }
            with self.assertRaises(HTTPError) as invalid_email_response:
                self._request("POST", "/api/career/applications", bad_contact_email)
            email_error = json.loads(invalid_email_response.exception.read().decode("utf-8"))
            invalid_email_response.exception.close()

            missing_conversation = {
                "company": "Example",
                "job_title": "Backend",
                "conversation_id": "entropy-career-00000000-0000-0000-0000-000000000000",
            }
            with self.assertRaises(HTTPError) as missing_link_response:
                self._request("POST", "/api/career/applications", missing_conversation)
            payload = json.loads(missing_link_response.exception.read().decode("utf-8"))
            missing_link_response.exception.close()

        self.assertEqual(missing_link_response.exception.code, 400)
        self.assertIn("разбор не найден", payload["error"])
        self.assertEqual(invalid_contact_response.exception.code, 400)
        self.assertIn("профиль контакта", contact_error["error"])
        self.assertEqual(invalid_email_response.exception.code, 400)
        self.assertIn("публичный email контакта", email_error["error"])


if __name__ == "__main__":
    unittest.main()
