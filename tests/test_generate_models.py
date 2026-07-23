import importlib.util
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


if __name__ == "__main__":
    unittest.main()
