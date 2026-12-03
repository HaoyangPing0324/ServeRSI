"""Execute benchmark shell control flow with fake requests, never real services."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PROJECTS = [ROOT / "scripts/templates/inference-project",
            ROOT / "scripts/templates/inference-project-pd"]


class BenchmarkModeTests(unittest.TestCase):
    def setUp(self):
        self.bash = os.environ.get("NSYS_TEST_BASH") or shutil.which("bash")
        if not self.bash:
            self.skipTest("Bash unavailable; do not install")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_body(self, project, mode, gate_status=0, workload=""):
        text = (project / "benchmark_test.sh").read_text(encoding="utf-8")
        body = text.split("<<'REMOTE_SCRIPT'\n", 1)[1].rsplit("\nREMOTE_SCRIPT", 1)[0]
        body = body.replace("source /experiment.env", 'source "$1"; shift')
        body = body.replace('/client/results/', self.root.as_posix() + '/results/')
        env = self.root / "fixture.env"
        env.write_text('''CONCURRENCIES=(1 2 4 8 16 32)
BENCHMARK_CMD=(record_run)
BENCHMARK_BASE_ARGS=(--backend test)
SERVICE_PORT=12345
SERVED_MODEL_NAME=model
ACCURACY_DATASET=vstar_bench
ACCURACY_EXPECTED_SAMPLES=191
HEALTH_PATH=/health
DATASET_PATH=''
HEALTH_TIMEOUT_SECONDS=1
RESULT_NAME_PREFIX=fixture
ISL=16384
OSL=2048
REQUEST_MULTIPLIER=5
WARMUP_REQUESTS=2
SEED_BASE=20260923
DEVICE_COUNT=8
BENCHMARK_DATASET_PATH_FLAG=--dataset
BENCHMARK_INPUT_LEN_FLAG=--input
BENCHMARK_OUTPUT_LEN_FLAG=--output
BENCHMARK_WARMUP_FLAG=--warmup
BENCHMARK_NUM_PROMPTS_FLAG=--requests
BENCHMARK_CONCURRENCY_FLAG=--concurrency
BENCHMARK_SEED_FLAG=--seed
BENCHMARK_OUTPUT_FILE_FLAG=--file
curl() { return 0; }
python3() { if [[ "$1" == /client/accuracy_gate.py ]]; then echo ACCURACY; return "$GATE_STATUS"; fi; return 0; }
record_run() { printf 'REC'; printf ' %s' "$@"; printf '\\n'; }
''' + workload, encoding="utf-8")
        before = env.read_bytes()
        script = self.root / "body.sh"
        script.write_text(body, encoding="utf-8")
        result = subprocess.run([self.bash, script.as_posix(), env.as_posix(), mode],
                                capture_output=True, text=True, env=dict(os.environ,GATE_STATUS=str(gate_status)))
        self.assertEqual(result.returncode, gate_status, result.stderr)
        self.assertEqual(result.stdout.splitlines().count("ACCURACY"),1)
        if "REC " in result.stdout:
            self.assertLess(result.stdout.index("ACCURACY"),result.stdout.index("REC "))
        self.assertEqual(before, env.read_bytes())
        return [line.split() for line in result.stdout.splitlines() if line.startswith("REC ")]

    def test_full_and_tuning_preserve_per_stage_protocol(self):
        for project in PROJECTS:
            with self.subTest(project=project):
                full = self.run_body(project, "full")
                tuning = self.run_body(project, "tuning", workload="TUNING_CONCURRENCIES=(1 8 32)\n")
                def values(rows):
                    return {int(row[row.index("--concurrency") + 1]): row for row in rows}
                full, tuning = values(full), values(tuning)
                self.assertEqual(list(full), [1, 2, 4, 8, 16, 32])
                self.assertEqual(list(tuning), [1, 8, 32])
                for concurrency, row in tuning.items():
                    for flag in ("--requests", "--warmup", "--input", "--output", "--seed"):
                        self.assertEqual(row[row.index(flag) + 1], full[concurrency][full[concurrency].index(flag) + 1])
                    self.assertEqual(int(row[row.index("--requests") + 1]), 5 * concurrency)

    def test_user_workload_applies_to_both_modes(self):
        for project in PROJECTS:
            for mode in ("full", "tuning"):
                rows = self.run_body(project, mode, workload="CONCURRENCIES=(32)\nREQUEST_MULTIPLIER=3\n")
                self.assertEqual(len(rows), 1)
                row = rows[0]
                for flag, value in (("--concurrency", "32"), ("--requests", "96"), ("--warmup", "2")):
                    self.assertEqual(row[row.index(flag) + 1], value)

    def test_accuracy_failure_blocks_all_load(self):
        for project in PROJECTS:
            for mode in ("full", "tuning"):
                self.assertEqual(self.run_body(project, mode, gate_status=1), [])

    def test_first_benchmark_rejects_enabled_prefix_cache(self):
        for project in PROJECTS:
            script = self.root / "entry.sh"
            script.write_text((project / "benchmark_test.sh").read_text().replace(
                'source "$ROOT/experiment.env"', "PREFIX_CACHE_MODE=enabled"))
            result = subprocess.run([self.bash, str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("PREFIX_CACHE_MODE=disabled", result.stderr)

    def test_invalid_mode_rejected_before_container_access(self):
        for project in PROJECTS:
            text = (project / "benchmark_test.sh").read_text(encoding="utf-8")
            # Only source replacement: missing container settings ensure any container access would fail.
            text = text.replace('source "$ROOT/experiment.env"', "PREFIX_CACHE_MODE=disabled")
            script = self.root / "entry.sh"
            script.write_text(text, encoding="utf-8")
            for args in (["invalid"], ["tuning", "extra"]):
                result = subprocess.run([self.bash, script.as_posix(), *args], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("Usage:", result.stderr)

    def test_tuning_round_checks_winner_before_container_access(self):
        checker = ROOT / "scripts/templates/shared/check_tuning_selection.py"
        shutil.copy(checker, self.root)
        version = self.root / "version"
        version.write_text("loaded configuration and source digests")
        forecast = self.root / "forecast.json"
        digest = hashlib.sha256(version.read_bytes()).hexdigest()
        forecast.write_text(json.dumps({"study": "round1", "benchmark": "a", "versions": {"a": digest}}))
        (self.root / "experiment.env").write_text(
            'CONTAINER_CLI=(fake_container)\nCLIENT_CONTAINER_NAME=test\n'
            'fake_container() { echo container-access >&2; return 1; }\n')
        for project in PROJECTS:
            script = self.root / "entry.sh"
            shutil.copy(project / "benchmark_test.sh", script)
            for study, candidate, valid in (("round1", "b", False), ("round2", "a", False),
                                            ("round1", "a", True)):
                run = subprocess.run([self.bash, script, "tuning-round", forecast, study, candidate, version],
                                     capture_output=True, text=True)
                self.assertEqual("Client container does not exist" in run.stderr, valid, run.stderr)
            version.write_text("changed")
            run = subprocess.run([self.bash, script, "tuning-round", forecast, "round1", "a", version],
                                 capture_output=True, text=True)
            self.assertIn("manifest differs", run.stderr)
            self.assertNotIn("Client container does not exist", run.stderr)
            version.write_text("loaded configuration and source digests")

    def test_template_shell_syntax(self):
        for project in PROJECTS:
            result = subprocess.run([self.bash, "-n", (project / "benchmark_test.sh").as_posix()], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
