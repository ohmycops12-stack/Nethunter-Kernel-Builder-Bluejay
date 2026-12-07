"""Offline tests: substitute repo and the upstream build, never fetch sources."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "build.sh"

MOCK_REPO = """\
#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
with open(os.environ["MOCK_LOG"], "a") as log:
    log.write(json.dumps(["repo", *args]) + "\\n")
if os.environ.get("MOCK_FAIL") == args[0]:
    sys.exit(7)
if args[0] == "init":
    Path(".repo").mkdir(exist_ok=True)
if args[0] == "sync" and not os.environ.get("MOCK_NO_ENTRYPOINT"):
    Path("build_bluejay.sh").write_text(os.environ["MOCK_BUILD_SCRIPT"])
if args[0] == "manifest":
    Path(args[args.index("-o") + 1]).write_text("<manifest/>\\n")
"""

MOCK_BUILD = """\
#!/usr/bin/env bash
python3 - "$@" <<'PY'
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
with open(os.environ["MOCK_LOG"], "a") as log:
    log.write(json.dumps(["build", *args]) + "\\n")
if os.environ.get("MOCK_FAIL") == "build":
    sys.exit(8)
dist = Path(next(arg.split("=", 1)[1] for arg in args if arg.startswith("--dist_dir=")))
dist.mkdir(parents=True, exist_ok=True)
if not os.environ.get("MOCK_NO_IMAGE"):
    image = os.environ.get("MOCK_IMAGE", "Image.lz4")
    (dist / image).write_bytes(b"" if os.environ.get("MOCK_EMPTY_IMAGE") else b"kernel")
PY
"""


class BuildHelperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.workspace = self.base / "workspace with spaces"
        self.config = self.base / "repos.json"
        self.target = json.loads((ROOT / "repos.json").read_text())
        self.config.write_text(json.dumps(self.target))
        self.log = self.base / "commands.jsonl"
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        repo = bin_dir / "repo"
        repo.write_text(textwrap.dedent(MOCK_REPO))
        repo.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CONFIGURATION": str(self.config),
            "WORKSPACE_DIR": str(self.workspace),
            "SYNC_JOBS": "2",
            "BUILD_JOBS": "3",
            "MOCK_LOG": str(self.log),
            "MOCK_BUILD_SCRIPT": textwrap.dedent(MOCK_BUILD),
        }

    def run_helper(self, *args):
        return subprocess.run(
            ["bash", str(HELPER), *args],
            cwd=self.base,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def commands(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_check_is_offline_and_does_not_create_workspace(self):
        result = self.run_helper("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.workspace.exists())
        self.assertEqual(self.commands(), [])

    def test_default_configuration_is_resolved_from_helper_location(self):
        self.env.pop("CONFIGURATION")
        result = self.run_helper("--check")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_targets_rejected_before_sync(self):
        cases = [
            [],
            self.target * 2,
            [{**self.target[0], "device": "gta4xl"}],
            [{**self.target[0], "withKernelSU": True}],
            [{**self.target[0], "build": {"system": "make", "sourceKernel": True}}],
            [{**self.target[0], "build": {"system": "kleaf", "sourceKernel": False}}],
            [{**self.target[0], "manifest": {"repo": "https://example.com", "branch": "main"}}],
            {"device": "bluejay"},
        ]
        for config in cases:
            with self.subTest(config=config):
                self.config.write_text(json.dumps(config))
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.commands(), [])
                self.assertFalse(self.workspace.exists())

    def test_malformed_and_missing_configuration_rejected(self):
        self.config.write_text("{not json")
        self.assertNotEqual(self.run_helper("--check").returncode, 0)
        self.config.unlink()
        result = self.run_helper("--check")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Configuration not found", result.stderr)
        self.assertEqual(self.commands(), [])

    def test_sync_and_source_build_arguments_and_manifest(self):
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        dist = self.workspace / "out/bluejay/dist"
        self.assertEqual(
            self.commands(),
            [
                ["repo", "init", "-u", self.target[0]["manifest"]["repo"],
                 "-b", self.target[0]["manifest"]["branch"]],
                ["repo", "sync", "-c", "--no-tags", "-j2"],
                ["build", "--config=use_source_tree_aosp", "--jobs=3",
                 "--", f"--dist_dir={dist}"],
                ["repo", "manifest", "-r", "-o", str(dist / "source-manifest.xml")],
            ],
        )
        self.assertTrue((dist / "Image.lz4").is_file())
        self.assertTrue((dist / "source-manifest.xml").is_file())

    def test_supported_image_formats(self):
        for name in ("Image", "Image.gz", "Image.lz4"):
            with self.subTest(name=name):
                self.env["WORKSPACE_DIR"] = str(self.base / name)
                self.env["MOCK_IMAGE"] = name
                result = self.run_helper()
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_failures_stop_pipeline(self):
        for stage in ("init", "sync", "build"):
            with self.subTest(stage=stage):
                self.env["WORKSPACE_DIR"] = str(self.base / stage)
                self.env["MOCK_FAIL"] = stage
                self.log.unlink(missing_ok=True)
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.commands()[-1][0:2], {
                    "init": ["repo", "init"],
                    "sync": ["repo", "sync"],
                    "build": ["build", "--config=use_source_tree_aosp"],
                }[stage])

    def test_missing_build_entrypoint_rejected(self):
        self.env["MOCK_NO_ENTRYPOINT"] = "1"
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not provide build_bluejay.sh", result.stderr)
        self.assertFalse(any(cmd[0] == "build" for cmd in self.commands()))

    def test_missing_or_empty_image_rejected(self):
        for mode in ("MOCK_NO_IMAGE", "MOCK_EMPTY_IMAGE"):
            with self.subTest(mode=mode):
                self.env["WORKSPACE_DIR"] = str(self.base / mode)
                self.env.pop("MOCK_NO_IMAGE", None)
                self.env[mode] = "1"
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("no nonempty Image", result.stderr)

    def test_invalid_job_counts_rejected_before_sync(self):
        for variable in ("SYNC_JOBS", "BUILD_JOBS"):
            for value in ("0", "-1", "abc", "1 2"):
                with self.subTest(variable=variable, value=value):
                    env = self.env.copy()
                    self.env[variable] = value
                    result = self.run_helper()
                    self.env = env
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(self.commands(), [])

    def test_unrelated_workspace_is_preserved(self):
        self.workspace.mkdir()
        existing = self.workspace / "keep.txt"
        existing.write_text("keep")
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Workspace is not empty", result.stderr)
        self.assertEqual(existing.read_text(), "keep")
        self.assertEqual(self.commands(), [])

    def test_dangerous_workspace_paths_rejected(self):
        for workspace in ("/", str(ROOT)):
            with self.subTest(workspace=workspace):
                self.env["WORKSPACE_DIR"] = workspace
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("dedicated source workspace", result.stderr)
                self.assertEqual(self.commands(), [])

    def test_unknown_options_rejected_without_sync(self):
        for args in (("--unknown",), ("--check", "unexpected")):
            with self.subTest(args=args):
                result = self.run_helper(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Usage:", result.stderr)
                self.assertEqual(self.commands(), [])


if __name__ == "__main__":
    unittest.main()
