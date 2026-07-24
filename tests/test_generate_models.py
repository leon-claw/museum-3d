import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "generate_models.py"
SPEC = importlib.util.spec_from_file_location("generate_models", MODULE_PATH)
generate_models = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = generate_models
SPEC.loader.exec_module(generate_models)


class InputValidationTests(unittest.TestCase):
    def test_validate_supported_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "object.png"
            image.write_bytes(b"placeholder")
            self.assertEqual(generate_models.validate_inputs([str(image)]), [image.resolve()])

    def test_rejects_unsupported_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "object.txt"
            image.write_text("placeholder", encoding="utf-8")
            with self.assertRaises(ValueError):
                generate_models.validate_inputs([str(image)])

    def test_create_run_root_is_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = generate_models.create_run_root(root)
            second = generate_models.create_run_root(root)
            self.assertNotEqual(first, second)
            self.assertTrue((first / "errors").is_dir())

    def test_create_explicit_run_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "web_job"
            created = generate_models.create_run_root_at(root)
            self.assertEqual(created, root)
            self.assertTrue((root / "input").is_dir())
            self.assertTrue((root / "output").is_dir())
            with self.assertRaises(FileExistsError):
                generate_models.create_run_root_at(root)

    def test_multiview_requires_front_and_second_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            front = Path(tmp) / "front.jpg"
            front.write_bytes(b"placeholder")
            with self.assertRaises(ValueError):
                generate_models.validate_multiview_inputs({"front": str(front)})

    def test_multiview_dry_run_copies_named_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            front = root / "artifact-front.jpg"
            left = root / "artifact-left.png"
            front.write_bytes(b"front")
            left.write_bytes(b"left")
            run_root = root / "run"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(MODULE_PATH),
                    "--mv-front",
                    str(front),
                    "--mv-left",
                    str(left),
                    "--run-root",
                    str(run_root),
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            metadata = json.loads((run_root / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["kind"], "multiview")
            self.assertEqual(metadata["model_key"], "multiview")
            self.assertTrue((run_root / "input" / "front.jpg").is_file())
            self.assertTrue((run_root / "input" / "left.png").is_file())
            self.assertEqual(metadata["results"][0]["status"], "dry-run")


if __name__ == "__main__":
    unittest.main()
