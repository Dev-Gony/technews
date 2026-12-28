import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

import telegram_bot
from preferences import DEFAULT_PREFERENCES
from telegram_bot import (
    handle_preference_command,
    parse_command,
)


class TelegramCommandTest(unittest.TestCase):
    def test_parse_command_with_argument(self):
        command, argument = parse_command(
            "/add FinOps"
        )

        self.assertEqual(command, "/add")
        self.assertEqual(argument, "FinOps")

    def test_parse_command_with_bot_suffix(self):
        command, argument = parse_command(
            "/add@my_bot MCP"
        )

        self.assertEqual(command, "/add")
        self.assertEqual(argument, "MCP")

    def test_non_command_text(self):
        command, argument = parse_command(
            "MCP 추가해줘"
        )

        self.assertEqual(command, "")
        self.assertEqual(argument, "")


class TelegramPreferenceMutationTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(
            self.temp_dir.name,
            "user_preferences.json",
        )

        preferences = json.loads(
            json.dumps(
                DEFAULT_PREFERENCES,
                ensure_ascii=False,
            )
        )

        with open(
            self.path,
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                preferences,
                file,
                ensure_ascii=False,
                indent=2,
            )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _load_file(self):
        with open(
            self.path,
            "r",
            encoding="utf-8",
        ) as file:
            return json.load(file)

    def test_add_interest(self):
        response, changed = handle_preference_command(
            "/add FinOps",
            self.path,
        )

        preferences = self._load_file()

        self.assertTrue(changed)
        self.assertIn("FinOps", preferences["interests"])
        self.assertIn("추가했습니다", response)

    def test_duplicate_interest_is_case_insensitive(self):
        response, changed = handle_preference_command(
            "/add python",
            self.path,
        )

        self.assertFalse(changed)
        self.assertIn("이미 등록된", response)

    def test_remove_interest(self):
        response, changed = handle_preference_command(
            "/remove SQL",
            self.path,
        )

        preferences = self._load_file()

        self.assertTrue(changed)
        self.assertNotIn("SQL", preferences["interests"])
        self.assertIn("삭제했습니다", response)

    def test_interests_does_not_change_file(self):
        response, changed = handle_preference_command(
            "/interests",
            self.path,
        )

        self.assertFalse(changed)
        self.assertIn("AI Agent", response)
        self.assertIn("상세 브리핑 기준", response)

    def test_unknown_command(self):
        response, changed = handle_preference_command(
            "/unknown",
            self.path,
        )

        self.assertFalse(changed)
        self.assertIn("지원하지 않는", response)


class _FakeTelegramResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class TelegramRequestRetryTest(unittest.TestCase):
    def setUp(self):
        self.original_token = telegram_bot.TELEGRAM_BOT_TOKEN
        telegram_bot.TELEGRAM_BOT_TOKEN = "test-token"

    def tearDown(self):
        telegram_bot.TELEGRAM_BOT_TOKEN = self.original_token

    @mock.patch.object(telegram_bot.time, "sleep")
    @mock.patch.object(telegram_bot.urllib.request, "urlopen")
    def test_retries_on_transient_errors_then_succeeds(
        self,
        mock_urlopen,
        mock_sleep,
    ):
        mock_urlopen.side_effect = [
            ConnectionResetError(104, "Connection reset by peer"),
            urllib.error.URLError(
                ConnectionResetError(
                    104,
                    "Connection reset by peer",
                )
            ),
            _FakeTelegramResponse(
                {"ok": True, "result": {"message_id": 1}}
            ),
        ]

        result = telegram_bot.send_message(
            1,
            "hello",
        )

        self.assertEqual(result, {"message_id": 1})
        self.assertEqual(mock_urlopen.call_count, 3)
        self.assertEqual(
            mock_sleep.call_args_list,
            [mock.call(1), mock.call(2)],
        )

    @mock.patch.object(telegram_bot.time, "sleep")
    @mock.patch.object(telegram_bot.urllib.request, "urlopen")
    def test_get_updates_retries_on_url_error(
        self,
        mock_urlopen,
        mock_sleep,
    ):
        mock_urlopen.side_effect = [
            urllib.error.URLError(
                ConnectionResetError(
                    104,
                    "Connection reset by peer",
                )
            ),
            _FakeTelegramResponse(
                {"ok": True, "result": [{"update_id": 1}]}
            ),
        ]

        updates = telegram_bot.get_updates(
            offset=42
        )

        self.assertEqual(updates, [{"update_id": 1}])
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1)

    @mock.patch.object(telegram_bot.time, "sleep")
    @mock.patch.object(telegram_bot.urllib.request, "urlopen")
    def test_gives_up_after_max_retries(
        self,
        mock_urlopen,
        mock_sleep,
    ):
        mock_urlopen.side_effect = TimeoutError(
            "timed out"
        )

        with self.assertRaises(TimeoutError):
            telegram_bot.get_updates()

        self.assertEqual(
            mock_urlopen.call_count,
            telegram_bot.TELEGRAM_REQUEST_MAX_RETRIES + 1,
        )
        self.assertEqual(
            mock_sleep.call_args_list,
            [
                mock.call(1),
                mock.call(2),
                mock.call(4),
            ],
        )

    @mock.patch.object(telegram_bot.time, "sleep")
    @mock.patch.object(telegram_bot.urllib.request, "urlopen")
    def test_http_error_is_not_retried(
        self,
        mock_urlopen,
        mock_sleep,
    ):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.telegram.org/bottest-token/getUpdates",
            500,
            "Internal Server Error",
            {},
            None,
        )

        with self.assertRaises(urllib.error.HTTPError):
            telegram_bot.get_updates()

        self.assertEqual(mock_urlopen.call_count, 1)
        mock_sleep.assert_not_called()

    @mock.patch.object(telegram_bot.time, "sleep")
    @mock.patch.object(telegram_bot.urllib.request, "urlopen")
    def test_telegram_error_response_is_not_retried(
        self,
        mock_urlopen,
        mock_sleep,
    ):
        mock_urlopen.return_value = _FakeTelegramResponse(
            {"ok": False, "description": "bad request"}
        )

        with self.assertRaises(RuntimeError):
            telegram_bot.get_updates()

        self.assertEqual(mock_urlopen.call_count, 1)
        mock_sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
