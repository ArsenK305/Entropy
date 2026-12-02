"""Seed an isolated video-preview database with clearly synthetic job cards."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

# Direct PowerShell execution puts scripts/ on sys.path, not the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError

from entropy_app.agents import DemoAgentProvider
from entropy_app.career import validate_application_payload
from entropy_app.chat_service import process_chat_turn
from entropy_app.database import create_database_engine
from entropy_app.store import Store

DEMO_WORKFLOW_CONVERSATION_ID = "00000000-0000-4000-8000-000000000010"
DEMO_WORKFLOW_TURN_ID = "00000000-0000-4000-8000-000000000011"
DEMO_WORKFLOW_REQUEST_ID = "00000000-0000-4000-8000-000000000012"
DEMO_WORKFLOW_TITLE = "Демо: путь задачи через агентов"
DEMO_WORKFLOW_REQUEST = (
    "Покажи синтетическую обработку задачи через Entropy, Veltrics и Psyche. "
    "Файлы не читай и не меняй; это только локальная демонстрация."
)
DEMO_ACTION_ITEM_ID = "00000000-0000-4000-8000-000000000020"
DEMO_ACTION_ITEM_TITLE = "Подготовить два примера для технического интервью"

DEMO_APPLICATIONS = (
    {
        "id": "00000000-0000-4000-8000-000000000001",
        "company": "Northstar Demo",
        "job_title": "Backend-разработчик",
        "job_description": "Вымышленная вакансия для локальной демонстрации Entropy.",
        "contact_name": "Демо-рекрутер",
        "contact_email": "recruiter@example.com",
        "location": "Алматы · удалённо",
        "salary_range": "Не указана",
        "interest_rating": 5,
        "status": "interview",
        "status_history": ["preparing", "applied", "interview"],
        "follow_up_days": 2,
    },
    {
        "id": "00000000-0000-4000-8000-000000000002",
        "company": "Orbit Demo",
        "job_title": "Python API Engineer",
        "job_description": "Синтетическая запись; не является реальной заявкой.",
        "location": "Удалённо",
        "salary_range": "Не указана",
        "interest_rating": 4,
        "status": "applied",
        "status_history": ["preparing", "applied"],
        "follow_up_days": 5,
    },
    {
        "id": "00000000-0000-4000-8000-000000000003",
        "company": "Fieldnote Demo",
        "job_title": "FastAPI Backend Engineer",
        "job_description": "Синтетическая запись для проверки фильтров и карточек.",
        "location": "Алматы · гибрид",
        "salary_range": "Не указана",
        "interest_rating": 3,
        "status": "preparing",
        "status_history": ["preparing"],
        "follow_up_days": None,
    },
)
def preview_database_path(raw_path: str, project_root: Path) -> Path:
    """Resolve and validate that the target is an existing video preview copy."""
    target = Path(raw_path).resolve()
    preview_root = (project_root / "tmp").resolve()
    try:
        target.relative_to(preview_root)
    except ValueError as error:
        raise ValueError(
            "Refusing to seed a database outside the project's tmp directory."
        ) from error

    if (
        not target.is_file()
        or target.suffix.lower() != ".db"
        or not target.name.startswith("video_preview_synthetic_")
    ):
        raise ValueError("Target must be an existing tmp/video_preview_synthetic_*.db file.")
    return target


def seed_preview_database(database_path: Path, project_root: Path = PROJECT_ROOT) -> int:
    """Insert missing demo cards without duplicating cards on preview restarts."""
    database_path = preview_database_path(str(database_path), project_root)
    engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        store = Store(engine)
        identifiers = [application["id"] for application in DEMO_APPLICATIONS]
        query = text("SELECT id FROM career_applications WHERE id IN :identifiers").bindparams(
            bindparam("identifiers", expanding=True)
        )
        with engine.connect() as connection:
            existing_ids = set(connection.execute(query, {"identifiers": identifiers}).scalars())
        today = date.today()
        records = []
        for application in DEMO_APPLICATIONS:
            if application["id"] in existing_ids:
                continue
            follow_up_days = application["follow_up_days"]
            values = {
                "company": application["company"],
                "job_title": application["job_title"],
                "job_description": application["job_description"],
                "contact_name": application.get("contact_name", ""),
                "contact_email": application.get("contact_email", ""),
                "location": application["location"],
                "salary_range": application["salary_range"],
                "interest_rating": application["interest_rating"],
                "status": application["status"],
                "notes": (
                    "Демо-данные: компания и вакансия вымышлены; "
                    "реальный отклик не отправлялся."
                ),
                "follow_up_date": (
                    (today + timedelta(days=follow_up_days)).isoformat()
                    if follow_up_days is not None
                    else None
                ),
            }
            records.append((application["id"], validate_application_payload(values)))

        status_history = {
            application["id"]: application["status_history"]
            for application in DEMO_APPLICATIONS
            if application["id"] not in existing_ids
        }
        created = store.create_career_applications(records, status_history=status_history)
        if len(created) != len(records):
            raise RuntimeError("Not all synthetic video-preview records were created.")

        created_ids = {application["id"] for application in created}
        featured_application_id = DEMO_APPLICATIONS[0]["id"]
        if featured_application_id in created_ids:
            action_item = store.create_career_application_action_item(
                featured_application_id,
                DEMO_ACTION_ITEM_ID,
                {
                    "title": DEMO_ACTION_ITEM_TITLE,
                    "due_date": (today + timedelta(days=1)).isoformat(),
                },
            )
            if action_item is None:
                raise RuntimeError("Could not create the synthetic next-step action.")
        return len(created)
    finally:
        engine.dispose()


def _format_demo_psyche_review(review: dict) -> str:
    summary = str(review.get("summary", "Проверка недоступна."))
    return f"**Синтетическая проверка**\n{summary}"


def seed_preview_workflow(
    database_path: Path,
    project_root: Path = PROJECT_ROOT,
) -> bool:
    """Create one completed synthetic agent workflow in the isolated preview."""
    database_path = preview_database_path(str(database_path), project_root)
    engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        store = Store(engine)
        existing_conversation = store.conversation_exists(DEMO_WORKFLOW_CONVERSATION_ID)
        if existing_conversation:
            existing_tasks = [
                task for task in store.list_tasks()
                if task["conversation_id"] == DEMO_WORKFLOW_CONVERSATION_ID
            ]
            if len(existing_tasks) == 1 and existing_tasks[0]["status"] == "completed":
                return False
            raise RuntimeError(
                "The synthetic preview workflow already exists but is incomplete; "
                "start a fresh isolated preview database."
            )

        turn_id = store.create_chat_turn(
            DEMO_WORKFLOW_TURN_ID,
            DEMO_WORKFLOW_CONVERSATION_ID,
            DEMO_WORKFLOW_REQUEST,
            DEMO_WORKFLOW_TITLE,
            client_request_id=DEMO_WORKFLOW_REQUEST_ID,
        )
        if turn_id != DEMO_WORKFLOW_TURN_ID:
            raise RuntimeError("Could not create the synthetic preview chat turn.")

        process_chat_turn(
            turn_id,
            DEMO_WORKFLOW_CONVERSATION_ID,
            DEMO_WORKFLOW_REQUEST,
            workspace="general",
            store=store,
            agents=DemoAgentProvider(),
            load_project_context=lambda _workspace: (
                "Изолированный синтетический preview Entropy. "
                "Внешние сервисы и реальные файлы недоступны."
            ),
            load_career_rag_context=lambda _question: ("", []),
            task_follow_up_context=lambda _task: {},
            load_psyche_context=lambda: "Синтетический сценарий для локальной демонстрации.",
            format_psyche_review=_format_demo_psyche_review,
        )

        tasks = [
            task for task in store.list_tasks()
            if task["conversation_id"] == DEMO_WORKFLOW_CONVERSATION_ID
        ]
        if len(tasks) != 1 or tasks[0]["status"] != "completed":
            raise RuntimeError("The synthetic preview workflow did not complete.")
        return True
    finally:
        engine.dispose()


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: seed_video_preview.py PATH_TO_VIDEO_PREVIEW_DB", file=sys.stderr)
        return 2

    project_root = Path(__file__).resolve().parents[1]
    try:
        database_path = preview_database_path(sys.argv[1], project_root)
        created = seed_preview_database(database_path, project_root)
        workflow_created = seed_preview_workflow(database_path, project_root)
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as error:
        print(f"Could not seed isolated video preview: {error}", file=sys.stderr)
        return 1

    if created or workflow_created:
        additions = []
        if created:
            additions.append(f"{created} synthetic career cards")
        if workflow_created:
            additions.append("1 completed synthetic agent workflow")
        print(f"Added {' and '.join(additions)} to {database_path.name}.")
    else:
        print(f"Synthetic preview data already exists in {database_path.name}; no duplicates added.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
