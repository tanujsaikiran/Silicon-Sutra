import threading
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from studio import jobs, server, visuals


class StoryboardApprovalTests(unittest.TestCase):
    def setUp(self):
        self.project = {
            "id": "test-project",
            "scenes": [{"scene_id": "s1"}],
            "approval": {"approved": False},
        }

    @patch.object(server.store, "load_settings", return_value={"auto_approve": False})
    @patch.object(server, "_project_or_404")
    def test_force_does_not_bypass_voice_approval(self, project, _settings):
        project.return_value = self.project
        with self.assertRaises(HTTPException) as raised:
            server.post_voice("test-project", {"force": True})
        self.assertEqual(raised.exception.status_code, 409)

    @patch.object(server.store, "load_settings", return_value={"auto_approve": False})
    @patch.object(server, "_project_or_404")
    def test_force_does_not_bypass_render_approval(self, project, _settings):
        project.return_value = self.project
        with self.assertRaises(HTTPException) as raised:
            server.post_render("test-project", {"force": True})
        self.assertEqual(raised.exception.status_code, 409)


class HeavyJobTests(unittest.TestCase):
    def test_idle_heavy_worker_starts_without_waiting_on_its_lock(self):
        completed = threading.Event()

        def finish_job(_progress):
            completed.set()
            return {"ok": True}

        with patch.object(jobs, "_HEAVY_LOCK", threading.Lock()):
            queued = jobs.submit_job(
                "test-project",
                "test",
                finish_job,
                heavy=True,
            )
            self.assertTrue(completed.wait(2), "heavy job did not start")
            finished = jobs.wait_job(queued["id"], timeout=2)

        self.assertIsNotNone(finished)
        self.assertEqual(finished["status"], "done")
        self.assertEqual(finished["result"], {"ok": True})


class VisualRelevanceTests(unittest.TestCase):
    def test_generic_query_overlap_cannot_select_an_unrelated_subject(self):
        scene = {
            "primary_search_query": "luxury electric car parked",
            "alternative_search_queries": [
                "electric vehicle charging",
                "automotive battery installation",
            ],
            "keywords": ["electric car", "battery"],
            "visual_description": "An electric car at a charging station.",
            "caption": "A new test bed",
            "visual_type": "stock_video",
        }
        unrelated = {
            "asset_id": "bathroom-video",
            "provider": "pixabay",
            "kind": "video",
            "title": "Modern bathroom with mountain view Video",
            "description": "A luxury bathroom with a freestanding tub.",
            "tags": ["bathroom", "bathtub", "modern", "luxury", "mountain"],
            "width": 1280,
            "height": 720,
            "duration": 12,
        }

        score = visuals._heuristic_score(unrelated, scene, True, set(), [])

        self.assertFalse(score["subject_match"])
        self.assertLess(score["total"], 45)
        self.assertIn("no core subject terms match the scene", score["reasons"])


if __name__ == "__main__":
    unittest.main()
