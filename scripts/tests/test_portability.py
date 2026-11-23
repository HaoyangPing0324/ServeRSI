"""Detect workstation paths and embedded private keys in distributable text."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
TEXT_FORMATS = {".md", ".py", ".sh", ".bat", ".toml", ".env", ".json",
                ".yaml", ".yml", ".txt", ".cfg", ".js"}
USER_HOME = re.compile(
    r"(?i)(?<![\w/])(?:/home/|/Users/|[a-z]:[/\\](?:users|workspace)[/\\])"
    r"[a-z0-9][\w.-]*[/\\]"
)
PRIVATE_KEY = re.compile(r"-----BEGIN (?:OPENSSH |RSA |EC |DSA |ENCRYPTED )?PRIVATE KEY-----")


class PortabilityTests(unittest.TestCase):
    def test_named_home_paths(self):
        for username in ("pinghaoyang", "haoyangping", "pingh"):
            with self.subTest(username=username):
                self.assertRegex(f"/home/{username}/project", USER_HOME)
                self.assertIsNone(USER_HOME.search(username))

    def test_distributable_sources_have_no_private_paths_or_keys(self):
        violations = []
        for path in ROOT.rglob("*"):
            relative = path.relative_to(ROOT)
            if (relative.parts[0] in {".git", "workspace"} or "__pycache__" in relative.parts
                    or path.suffix.lower() not in TEXT_FORMATS or not path.is_file()):
                continue
            text = path.read_text(encoding="utf-8")
            if USER_HOME.search(text) or PRIVATE_KEY.search(text):
                violations.append(str(relative))
        self.assertEqual(violations, [])
