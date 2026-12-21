import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import browser_upload, jobs


class BrowserUploadTests(unittest.TestCase):
    def test_normalize_platforms_keeps_all_selected_once(self):
        self.assertEqual(
            browser_upload.normalize_platforms(["youtube", "instagram", "rumble", "youtube"]),
            ["youtube", "instagram", "rumble"],
        )

    def test_playwright_attempts_every_selected_platform(self):
        targets = ["instagram", "youtube", "rumble"]
        expected_results = [
            {"platform": platform, "status": "uploaded"}
            for platform in targets
        ]
        context = object()
        playwright = types.SimpleNamespace(
            chromium=types.SimpleNamespace(
                launch_persistent_context=lambda **_: context,
            )
        )

        class PlaywrightContext:
            def __enter__(self):
                return playwright

            def __exit__(self, *_):
                return False

        sync_api = types.ModuleType("playwright.sync_api")
        sync_api.sync_playwright = PlaywrightContext
        playwright_module = types.ModuleType("playwright")
        playwright_module.__path__ = []

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.dict(sys.modules, {
                    "playwright": playwright_module,
                    "playwright.sync_api": sync_api,
                }),
                patch.object(browser_upload, "is_playwright_available", return_value=True),
                patch.object(browser_upload.config, "DATA", Path(directory)),
                patch.object(browser_upload, "write_upload_pack", return_value=Path("upload_pack.txt")),
                patch.object(browser_upload, "_copy_to_clipboard", return_value=True) as copy_to_clipboard,
                patch.object(browser_upload, "_reveal_folder", return_value=True) as reveal_folder,
                patch.object(
                    browser_upload,
                    "_playwright_upload_single",
                    side_effect=expected_results,
                ) as upload_single,
            ):
                result = browser_upload.upload_with_browser(
                    targets,
                    video_path=Path("video.mp4"),
                    thumb_path=None,
                    title="Title",
                    description="Description",
                    hashtags=[],
                    tags=[],
                    exports_dir=Path(directory),
                )

        self.assertEqual(result["platforms"], targets)
        self.assertEqual(result["results"], expected_results)
        self.assertEqual(
            [entry.args[1] for entry in upload_single.call_args_list],
            targets,
        )
        self.assertEqual(upload_single.call_count, 3)
        copy_to_clipboard.assert_not_called()
        reveal_folder.assert_not_called()

    def test_safari_upload_uses_safaridriver_and_attaches_files(self):
        targets = ["youtube", "instagram"]
        expected_results = [
            {"platform": platform, "status": "uploaded"}
            for platform in targets
        ]
        driver = types.SimpleNamespace(quit=lambda: None)
        selenium_module = types.ModuleType("selenium")
        selenium_module.webdriver = types.SimpleNamespace(Safari=lambda: driver)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.dict(sys.modules, {"selenium": selenium_module}),
                patch.object(browser_upload, "is_safari_automation_available", return_value=True),
                patch.object(browser_upload, "write_upload_pack", return_value=Path("upload_pack.txt")),
                patch.object(
                    browser_upload,
                    "_playwright_upload_single",
                    side_effect=expected_results,
                ) as upload_single,
                patch.object(browser_upload, "_open_url_in_browser") as open_url,
            ):
                result = browser_upload.upload_with_browser(
                    targets,
                    browser="safari",
                    video_path=Path(directory) / "video.mp4",
                    thumb_path=None,
                    title="Title",
                    description="Description",
                    hashtags=[],
                    tags=[],
                    exports_dir=Path(directory),
                )

        self.assertEqual(result["mode"], "safaridriver")
        self.assertEqual(result["results"], expected_results)
        self.assertEqual(upload_single.call_count, len(targets))
        self.assertTrue(all(call.kwargs["browser_label"] == "Safari" for call in upload_single.call_args_list))
        self.assertTrue(all(call.kwargs["mode"] == "safaridriver" for call in upload_single.call_args_list))
        open_url.assert_not_called()

    def test_safari_without_automation_reports_setup_instead_of_opening_page(self):
        with (
            patch.object(browser_upload, "is_safari_automation_available", return_value=False),
            patch.object(browser_upload, "write_upload_pack", return_value=Path("upload_pack.txt")),
            patch.object(browser_upload, "_open_url_in_browser") as open_url,
        ):
            result = browser_upload.upload_with_browser(
                ["youtube"],
                browser="safari",
                video_path=Path("video.mp4"),
                thumb_path=None,
                title="Title",
                description="Description",
                hashtags=[],
                tags=[],
                exports_dir=Path("."),
            )

        self.assertEqual(result["results"][0]["status"], "failed")
        self.assertIn("Allow Remote Automation", result["results"][0]["message"])
        open_url.assert_not_called()

    def test_safari_file_input_receives_absolute_video_path(self):
        attached_paths = []
        video_path = Path("video.mp4")
        locator = browser_upload._SafariLocator(
            object(),
            lambda: [types.SimpleNamespace(send_keys=attached_paths.append)],
        )

        locator.set_input_files(str(video_path))

        self.assertEqual(attached_paths, [str(video_path.resolve())])

    def test_browser_youtube_success_is_saved_as_uploaded(self):
        with tempfile.TemporaryDirectory() as directory:
            project_dir = Path(directory)
            final_video = project_dir / "render" / "final.mp4"
            final_video.parent.mkdir()
            final_video.write_bytes(b"test-video")
            project = {
                "id": "test-project",
                "topic": "Test topic",
                "render": {"path": "render/final.mp4"},
                "qa": {"status": "pass", "score": 100},
                "script": {"title": "Test upload"},
                "scenes": [],
                "research": {"sources": []},
            }

            def update_project(_project_id, mutate):
                mutate(project)
                return project

            browser_outcome = {
                "browser": "chrome",
                "mode": "playwright",
                "clipboard_copied": False,
                "folder_revealed": False,
                "upload_pack_file": "upload_pack.txt",
                "results": [
                    {"platform": platform, "status": "uploaded"}
                    for platform in ("instagram", "youtube", "rumble")
                ],
            }
            with (
                patch.object(jobs.store, "load_project", return_value=project),
                patch.object(jobs.store, "project_file", side_effect=lambda _id, path: final_video if path == "render/final.mp4" else None),
                patch.object(jobs.store, "project_dir", return_value=project_dir),
                patch.object(jobs.store, "relative_path", side_effect=lambda path: str(path)),
                patch.object(jobs.store, "log"),
                patch.object(jobs.store, "update_project", side_effect=update_project),
                patch.object(browser_upload, "upload_with_browser", return_value=browser_outcome),
            ):
                exported = jobs.export_job(
                    "test-project",
                    platforms=["instagram", "youtube", "rumble"],
                    browser_upload=True,
                )

            metadata = json.loads(
                (project_dir / "exports" / "metadata.json").read_text(encoding="utf-8")
            )

        self.assertTrue(exported["youtube_uploaded"])
        self.assertTrue(metadata["youtube_uploaded"])
        self.assertEqual(
            [result["platform"] for result in exported["upload_results"]],
            ["instagram", "youtube", "rumble"],
        )


if __name__ == "__main__":
    unittest.main()
