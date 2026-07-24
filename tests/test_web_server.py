import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "web_server.py"
SPEC = importlib.util.spec_from_file_location("web_server", MODULE_PATH)
web_server = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = web_server
SPEC.loader.exec_module(web_server)


class OperationLockTests(unittest.TestCase):
    def setUp(self):
        web_server.jobs.clear()
        web_server.active_job_id = None

    def tearDown(self):
        web_server.jobs.clear()
        web_server.active_job_id = None

    def test_no_active_operation_by_default(self):
        self.assertIsNone(web_server.current_operation())

    def test_queued_job_blocks_another_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = web_server.Job(
                id="busy-job",
                kind="multiview",
                original_names={"front": "front.jpg", "left": "left.jpg"},
                upload_paths={"front": root / "front.jpg", "left": root / "left.jpg"},
                run_root=root / "run",
                log_path=root / "job.log",
            )
            web_server.jobs[job.id] = job
            with self.assertRaises(HTTPException) as context:
                web_server.reject_if_busy()
            self.assertEqual(context.exception.status_code, 409)
            self.assertEqual(context.exception.detail["kind"], "multiview")

    def test_completed_job_releases_operation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = web_server.Job(
                id="done-job",
                kind="single",
                original_names={"image": "image.jpg"},
                upload_paths={"image": root / "image.jpg"},
                run_root=root / "run",
                log_path=root / "job.log",
                status="completed",
                stage="completed",
            )
            web_server.jobs[job.id] = job
            self.assertIsNone(web_server.current_operation())


if __name__ == "__main__":
    unittest.main()
