import asyncio
import base64
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import yt_dlp

import bot


COOKIES = (
    "# Netscape HTTP Cookie File\n"
    ".youtube.com\tTRUE\t/\tTRUE\t0\tSESSION\tfake-youtube-cookie\n"
    "#HttpOnly_.googlevideo.com\tTRUE\t/\tTRUE\t0\tMEDIA\tfake-media-cookie\n"
    ".unrelated.example\tTRUE\t/\tTRUE\t0\tOTHER\tfake-unrelated-cookie\n"
)


class YouTubeTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_default_options_do_not_require_cookies(self):
        options = bot.get_ytdl_options()
        self.assertNotIn("cookiefile", options)
        self.assertEqual(options["format"], "bestaudio/best")

    def test_base64_cookies_are_loaded_and_whitespace_is_accepted(self):
        encoded = base64.b64encode(COOKIES.encode()).decode()
        os.environ["YOUTUBE_COOKIES_B64"] = encoded[:20] + "\n" + encoded[20:]
        with yt_dlp.YoutubeDL(bot.get_ytdl_options()) as ydl:
            cookies = ydl.cookiejar.get_cookies_for_url("https://www.youtube.com/watch?v=test")
            self.assertEqual([cookie.value for cookie in cookies], ["fake-youtube-cookie"])

    def test_cookie_file_is_read_without_modifying_it(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "cookies.txt"
            cookie_file.write_text(COOKIES, encoding="utf-8")
            os.environ["YOUTUBE_COOKIES"] = str(cookie_file)
            with yt_dlp.YoutubeDL(bot.get_ytdl_options()) as ydl:
                self.assertEqual(len(ydl.cookiejar), 3)
            self.assertEqual(cookie_file.read_text(encoding="utf-8"), COOKIES)

    def test_base64_takes_precedence_and_invalid_configuration_is_explicit(self):
        os.environ["YOUTUBE_COOKIES"] = "missing.txt"
        os.environ["YOUTUBE_COOKIES_B64"] = base64.b64encode(COOKIES.encode()).decode()
        self.assertIn("cookiefile", bot.get_ytdl_options())

        for invalid in ("invalid base64!", base64.b64encode(b'{"cookies": []}').decode()):
            with self.subTest(invalid=invalid):
                os.environ["YOUTUBE_COOKIES_B64"] = invalid
                with self.assertRaises(bot.YouTubeConfigurationError):
                    bot.get_ytdl_options()

        os.environ.pop("YOUTUBE_COOKIES_B64")
        with self.assertRaisesRegex(bot.YouTubeConfigurationError, "YOUTUBE_COOKIES"):
            bot.get_ytdl_options()

    def test_extraction_scopes_ffmpeg_cookies_and_preserves_headers(self):
        os.environ["YOUTUBE_COOKIES_B64"] = base64.b64encode(COOKIES.encode()).decode()

        def extract_info(ydl, url, download):
            self.assertFalse(download)
            return {
                "title": "Music",
                "url": "https://media.googlevideo.com/audio",
                "http_headers": {"User-Agent": "test agent", "Cookie": "do not forward"},
            }

        with patch.object(yt_dlp.YoutubeDL, "extract_info", autospec=True, side_effect=extract_info):
            data = bot.YTDLSource.extract("https://www.youtube.com/watch?v=test")

        self.assertEqual(data["title"], "Music")
        self.assertEqual(data["headers"], "User-Agent: test agent\r\n")
        self.assertIn("MEDIA=fake-media-cookie;", data["cookies"])
        self.assertNotIn("SESSION", data["cookies"])
        self.assertNotIn("OTHER", data["cookies"])
        self.assertIn(data["headers"], shlex.split(bot.get_ffmpeg_before_options(data)))
        self.assertIn(data["cookies"], shlex.split(bot.get_ffmpeg_before_options(data)))

    def test_search_results_and_empty_results(self):
        with patch.object(yt_dlp.YoutubeDL, "extract_info", return_value={
            "entries": iter([{"title": "Found", "url": "https://example.com/audio"}])
        }):
            data = asyncio.run(bot.YTDLSource.from_url("search query"))
        self.assertEqual(data["title"], "Found")
        with patch.object(yt_dlp.YoutubeDL, "extract_info", return_value={"entries": []}):
            with self.assertRaisesRegex(LookupError, "Nenhum resultado"):
                bot.YTDLSource.extract("missing query")

    def test_youtube_authentication_error_is_friendly_and_other_errors_are_preserved(self):
        for message in (
            "Sign in to confirm you’re not a bot",
            "Sign in to confirm you're not a bot",
            "Use --cookies-from-browser or --cookies for the authentication",
        ):
            with self.subTest(message=message):
                error = yt_dlp.utils.DownloadError(message)
                with patch.object(bot.YTDLSource, "extract", side_effect=error):
                    with self.assertRaisesRegex(bot.YouTubeAuthenticationError, "YOUTUBE_COOKIES_B64") as raised:
                        asyncio.run(bot.YTDLSource.from_url("query"))
                self.assertIs(raised.exception.__cause__, error)
                self.assertNotIn(message, str(raised.exception))

        os.environ["YOUTUBE_COOKIES_B64"] = "configured"
        with patch.object(bot.YTDLSource, "extract", side_effect=yt_dlp.utils.DownloadError("Sign in to confirm")):
            with self.assertRaisesRegex(bot.YouTubeAuthenticationError, "expirado"):
                asyncio.run(bot.YTDLSource.from_url("query"))

        error = yt_dlp.utils.DownloadError("Video unavailable")
        with patch.object(bot.YTDLSource, "extract", side_effect=error):
            with self.assertRaises(yt_dlp.utils.DownloadError) as raised:
                asyncio.run(bot.YTDLSource.from_url("query"))
        self.assertIs(raised.exception, error)

    def test_play_and_next_show_authentication_error_without_raw_details(self):
        interaction = MagicMock()
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        interaction.guild.id = 123
        interaction.guild.voice_client = MagicMock()
        interaction.guild.voice_client.is_playing.return_value = False
        error = bot.YouTubeAuthenticationError("Configure cookies.")

        with (
            patch.object(bot, "voice_backend_available", return_value=True),
            patch.object(bot, "get_ffmpeg_executable", return_value="ffmpeg"),
            patch.object(bot.YTDLSource, "from_url", new_callable=AsyncMock, side_effect=error),
        ):
            asyncio.run(bot.play.callback(interaction, "query"))
            asyncio.run(bot.next_track.callback(interaction, "query"))

        self.assertEqual(interaction.followup.send.await_count, 2)
        interaction.followup.send.assert_awaited_with("Configure cookies.")


if __name__ == "__main__":
    unittest.main()
