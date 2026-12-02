import os
import unittest
from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import patch

from entropy_app.telegram_bot import (
    TELEGRAM_MESSAGE_LIMIT,
    TELEGRAM_REPLY_CHUNK_LIMIT,
    TelegramBotPoller,
    split_telegram_message,
)


class ReadTrackingBytesIO(BytesIO):
    def read(self, size=-1):
        self.last_read_size = size
        return super().read(size)


class TelegramBotPollerTests(unittest.TestCase):
    def setUp(self):
        self.bot = TelegramBotPoller("token-for-test", "https://example.com/miniapp")

    def test_start_in_private_chat_returns_web_app_keyboard(self):
        with patch.object(self.bot, "_api_call") as api_call:
            self.bot._handle_update(
                {
                    "message": {
                        "chat": {"id": 42, "type": "private"},
                        "text": "/start@entropy_test_bot payload",
                    }
                }
            )

        api_call.assert_called_once()
        method, payload = api_call.call_args.args[:2]
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["chat_id"], 42)
        self.assertIn("Entropy Box", payload["text"])
        self.assertIn("цены не утверждены", payload["text"])
        self.assertIn("тестовый", payload["text"])
        button = payload["reply_markup"]["keyboard"][0][0]
        self.assertEqual(button["text"], "Открыть Entropy Box")
        self.assertEqual(button["web_app"]["url"], "https://example.com/miniapp")

    def test_product_question_shows_typing_then_sends_rag_answer(self):
        self.bot = TelegramBotPoller(
            "token-for-test",
            "https://example.com/miniapp",
            question_handler=lambda question: f"Ответ по базе: {question}",
        )
        with patch.object(self.bot, "_api_call") as api_call:
            self.bot._handle_update(
                {"message": {"chat": {"id": 42, "type": "private"}, "text": "Какие есть модули?"}}
            )

        self.assertEqual(api_call.call_count, 2)
        self.assertEqual(api_call.call_args_list[0].args[0], "sendChatAction")
        self.assertEqual(api_call.call_args_list[0].args[1]["action"], "typing")
        self.assertEqual(api_call.call_args_list[1].args[0], "sendMessage")
        self.assertEqual(api_call.call_args_list[1].args[1]["text"], "Ответ по базе: Какие есть модули?")

    def test_product_question_falls_back_if_handler_fails(self):
        def fail(_question):
            raise RuntimeError("private search endpoint")

        self.bot = TelegramBotPoller("token-for-test", "https://example.com/miniapp", question_handler=fail)
        with patch.object(self.bot, "_api_call") as api_call:
            self.bot._handle_update(
                {"message": {"chat": {"id": 42, "type": "private"}, "text": "Есть ли оплата?"}}
            )

        sent_text = api_call.call_args_list[1].args[1]["text"]
        self.assertIn("Не получилось ответить", sent_text)
        self.assertNotIn("private search endpoint", sent_text)

    def test_empty_question_handler_result_uses_safe_fallback(self):
        self.bot = TelegramBotPoller("token-for-test", "https://example.com/miniapp", question_handler=lambda _question: "  ")
        with patch.object(self.bot, "_api_call") as api_call:
            self.bot._handle_update(
                {"message": {"chat": {"id": 42, "type": "private"}, "text": "Есть ли оплата?"}}
            )

        self.assertIn("Не получилось ответить", api_call.call_args_list[1].args[1]["text"])

    def test_long_question_reply_is_split_without_losing_text(self):
        reply = ("Краткий абзац о продукте.\n\n" * 250)
        chunks = split_telegram_message(reply)

        self.assertEqual("".join(chunks), reply)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= TELEGRAM_REPLY_CHUNK_LIMIT for chunk in chunks))
        self.assertTrue(all(len(chunk) <= TELEGRAM_MESSAGE_LIMIT for chunk in chunks))

        self.bot = TelegramBotPoller("token-for-test", "https://example.com/miniapp", question_handler=lambda _question: reply)
        with patch.object(self.bot, "_api_call") as api_call:
            self.bot._handle_update(
                {"message": {"chat": {"id": 42, "type": "private"}, "text": "Расскажи подробнее"}}
            )

        sent_messages = [call.args[1]["text"] for call in api_call.call_args_list if call.args[0] == "sendMessage"]
        self.assertEqual(sent_messages, chunks)

    def test_ignores_group_messages(self):
        with patch.object(self.bot, "_api_call") as api_call:
            self.bot._handle_update(
                {"message": {"chat": {"id": -42, "type": "group"}, "text": "/start"}}
            )

        api_call.assert_not_called()

    def test_ignores_empty_private_messages_without_stopping_polling(self):
        for text in ("", " \n  "):
            with self.subTest(text=repr(text)), patch.object(self.bot, "_api_call") as api_call:
                self.bot._handle_update(
                    {"message": {"chat": {"id": 42, "type": "private"}, "text": text}}
                )

            api_call.assert_not_called()

    def test_rejects_non_https_or_parameterized_miniapp_urls(self):
        for url in (
            "http://example.com/miniapp",
            "https://example.com/miniapp?preview=1",
            "https://localhost:5173/miniapp",
            "https://127.0.0.1/miniapp",
            "https://example.com:bad/miniapp",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                TelegramBotPoller("token-for-test", url)

    def test_polling_requires_explicit_opt_in_and_configuration(self):
        with patch.dict(os.environ, {"ENTROPY_TELEGRAM_POLLING": "0"}, clear=False):
            self.assertIsNone(TelegramBotPoller.from_environment())
        with patch.dict(os.environ, {"ENTROPY_TELEGRAM_POLLING": "1", "TELEGRAM_BOT_TOKEN": ""}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "TELEGRAM_BOT_TOKEN"):
                TelegramBotPoller.from_environment()
        with patch.dict(os.environ, {"ENTROPY_TELEGRAM_POLLING": "1", "TELEGRAM_BOT_TOKEN": "disabled"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "TELEGRAM_BOT_TOKEN"):
                TelegramBotPoller.from_environment()

    def test_api_http_error_reports_status_without_token(self):
        error = HTTPError(
            "https://api.telegram.org/bottoken-for-test/getUpdates",
            409,
            "Conflict",
            hdrs=None,
            fp=None,
        )
        with patch.object(error, "close", wraps=error.close) as close_error:
            with patch("entropy_app.telegram_bot.open_without_redirects", side_effect=error):
                with self.assertRaisesRegex(RuntimeError, "HTTP 409") as raised:
                    self.bot._api_call("getUpdates", {"timeout": 10}, timeout=15)

        self.assertNotIn("token-for-test", str(raised.exception))
        close_error.assert_called_once()

    def test_api_response_is_bounded_and_closed(self):
        response_body = ReadTrackingBytesIO(b'{"ok":true,"result":[]}')
        with patch("entropy_app.telegram_bot.open_without_redirects", return_value=response_body):
            result = self.bot._api_call("getUpdates", {"timeout": 10}, timeout=15)

        self.assertEqual(result, [])
        self.assertEqual(response_body.last_read_size, 1_000_001)
        self.assertTrue(response_body.closed)

    def test_oversized_api_response_is_rejected_and_closed(self):
        response_body = ReadTrackingBytesIO(b"x" * 4)
        with patch("entropy_app.telegram_bot.MAX_TELEGRAM_RESPONSE_BYTES", 3):
            with patch("entropy_app.telegram_bot.open_without_redirects", return_value=response_body):
                with self.assertRaisesRegex(RuntimeError, "oversized response"):
                    self.bot._api_call("getUpdates", {"timeout": 10}, timeout=15)

        self.assertEqual(response_body.last_read_size, 4)
        self.assertTrue(response_body.closed)

    def test_api_response_rejects_invalid_json(self):
        with patch("entropy_app.telegram_bot.open_without_redirects", return_value=BytesIO(b"not-json")):
            with self.assertRaisesRegex(RuntimeError, "JSONDecodeError"):
                self.bot._api_call("getUpdates", {"timeout": 10}, timeout=15)

    def test_polling_logs_failure_and_continues_without_sensitive_data(self):
        def conflict(*_args, **_kwargs):
            self.bot._stop.set()
            raise RuntimeError("Telegram Bot API request failed with HTTP 409.")

        with patch("entropy_app.telegram_bot.logger.warning") as warning:
            with patch.object(self.bot, "_api_call", side_effect=conflict):
                self.bot._poll()

        warning.assert_called_once()
        logged_values = " ".join(str(value) for value in warning.call_args.args)
        self.assertIn("HTTP 409", logged_values)
        self.assertIn("Retrying Telegram polling", logged_values)
        self.assertNotIn("token-for-test", logged_values)


if __name__ == "__main__":
    unittest.main()
