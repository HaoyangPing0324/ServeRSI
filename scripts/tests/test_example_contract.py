"""Check the local delivery illustration without executing a workload."""
from pathlib import Path
import unittest


class ExampleContractTests(unittest.TestCase):
    def test_single_delivery(self):
        root = Path(__file__).resolve().parents[2] / "example"
        project = root / "demo-card/demo-model/demo-framework/demo-mode"
        title = "_".join(project.relative_to(root).parts)
        expected = {project / name for name in (
            f"{title}.md", "experiment.toml", "source/framework/module.py",
            "source/operators/operator.py",
        )}
        self.assertEqual({path for path in root.rglob("*") if path.is_file()}, expected)


if __name__ == "__main__":
    unittest.main()
