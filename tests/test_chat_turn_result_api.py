import unittest
import uuid
from unittest.mock import Mock

from sqlalchemy.exc import SQLAlchemyError

from entropy_app.chat_http import handle_chat_turn_get


class ChatTurnResultApiTests(unittest.TestCase):
    def setUp(self):
        self.handler = Mock()
        self.store = Mock()

    def test_unmatched_path_is_left_for_other_routes(self):
        handled = handle_chat_turn_get(self.handler, "/api/chat", self.store)

        self.assertFalse(handled)
        self.handler._json.assert_not_called()
        self.store.get_chat_turn_result.assert_not_called()

    def test_invalid_or_noncanonical_turn_id_returns_not_found(self):
        for path in (
            "/api/chat/turns/not-a-uuid",
            f"/api/chat/turns/{str(uuid.uuid4()).upper()}",
            f"/api/chat/turns/{uuid.uuid4()}/extra",
        ):
            with self.subTest(path=path):
                self.handler.reset_mock()
                self.store.reset_mock()
                self.assertTrue(handle_chat_turn_get(self.handler, path, self.store))
                self.handler._json.assert_called_once_with(
                    {"error": "Ход диалога не найден."}, 404
                )
                self.store.get_chat_turn_result.assert_not_called()

    def test_response_contains_only_turn_metadata_and_reply(self):
        turn_id = str(uuid.uuid4())
        result = {
            "id": turn_id,
            "conversation_id": "entropy-career-private",
            "status": "thinking",
            "reply": None,
        }
        self.store.get_chat_turn_result.return_value = result

        self.assertTrue(
            handle_chat_turn_get(
                self.handler,
                f"/api/chat/turns/{turn_id}",
                self.store,
            )
        )

        self.handler._json.assert_called_once_with(
            {
                "turn_id": turn_id,
                "conversation_id": "entropy-career-private",
                "status": "thinking",
                "reply": None,
            }
        )
        self.assertNotIn("request", self.handler._json.call_args.args[0])

    def test_database_failure_returns_safe_service_error(self):
        self.store.get_chat_turn_result.side_effect = SQLAlchemyError("private details")
        turn_id = str(uuid.uuid4())

        self.assertTrue(
            handle_chat_turn_get(
                self.handler,
                f"/api/chat/turns/{turn_id}",
                self.store,
            )
        )

        self.handler._json.assert_called_once_with(
            {"error": "Не удалось проверить состояние ответа Entropy."}, 503
        )


if __name__ == "__main__":
    unittest.main()
