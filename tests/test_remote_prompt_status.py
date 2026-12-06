import unittest

import app
from modules.remote_prompt_status import inspect_remote_prompt


class RemotePromptStatusTests(unittest.TestCase):
    def test_history_completion_is_authoritative(self):
        result = inspect_remote_prompt(
            "prompt-1",
            history={"prompt-1": {"status": {"completed": True}}},
            queue={"queue_running": [[0, "prompt-1", {}]], "queue_pending": []},
            history_available=True,
            queue_available=True,
        )
        self.assertEqual(result.state, "completed")

    def test_remote_error_retains_detail(self):
        result = inspect_remote_prompt(
            "prompt-1",
            history={"prompt-1": {"status": {"status_str": "error", "messages": ["CUDA out of memory"]}}},
            history_available=True,
            queue_available=True,
        )
        self.assertEqual(result.state, "failed")
        self.assertIn("CUDA out of memory", result.detail)

    def test_queue_distinguishes_running_and_pending(self):
        running = inspect_remote_prompt(
            "prompt-running",
            history={},
            queue={"queue_running": [[0, "prompt-running", {}]], "queue_pending": []},
            history_available=True,
            queue_available=True,
        )
        pending = inspect_remote_prompt(
            "prompt-pending",
            history={},
            queue={"queue_running": [], "queue_pending": [[1, "prompt-pending", {}]]},
            history_available=True,
            queue_available=True,
        )
        self.assertEqual(running.state, "running")
        self.assertEqual(pending.state, "pending")

    def test_missing_requires_two_successful_remote_responses(self):
        unavailable = inspect_remote_prompt(
            "prompt-1",
            history={},
            queue=None,
            history_available=True,
            queue_available=False,
        )
        missing = inspect_remote_prompt(
            "prompt-1",
            history={},
            queue={"queue_running": [], "queue_pending": []},
            history_available=True,
            queue_available=True,
        )
        self.assertEqual(unavailable.state, "unavailable")
        self.assertEqual(missing.state, "missing")

    def test_remote_status_tracking_does_not_claim_live_progress(self):
        job = {
            "progress": {"pct": 50},
            "remote_tracking": {
                "state": "running",
                "progress_source": "remote_status",
                "progress_known": False,
            },
        }

        self.assertFalse(app._job_has_live_progress(job))
        self.assertEqual(app._job_progress_pct(job), 0)


if __name__ == "__main__":
    unittest.main()
