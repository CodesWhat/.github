import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-workflows-e2e.yml"
FIXTURES = ROOT / ".github" / "tests" / "fixtures"
E2E_JOBS = ["node", "go", "quality-results", "quality-report", "composite-actions"]
LEVEL = {"none": 0, "read": 1, "write": 2}


def load_yaml(path):
    out = subprocess.check_output(
        ["ruby", "-ryaml", "-rjson", "-e",
         "puts JSON.generate(YAML.safe_load(File.read(ARGV[0]), aliases: true))",
         "--", str(path)],
        text=True,
    )
    return json.loads(out)


def level(permissions, name):
    if permissions in ("read-all",):
        return LEVEL["read"]
    if permissions in ("write-all",):
        return LEVEL["write"]
    return LEVEL[(permissions or {}).get(name, "none")]


class ReusableWorkflowsE2EContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.doc = load_yaml(WORKFLOW)
        cls.jobs = cls.doc["jobs"]

    def called(self, job):
        ref = self.jobs[job]["uses"]
        self.assertTrue(ref.startswith("./.github/workflows/"), ref)
        path = ROOT / ref[2:]
        self.assertTrue(path.is_file(), ref)
        return load_yaml(path)

    def test_trigger_and_top_level_shape(self):
        triggers = self.doc.get("on") or self.doc.get("true")

        self.assertEqual(["pull_request"], list(triggers))
        self.assertEqual(["main", "dev/repository-standards"], triggers["pull_request"]["branches"])
        self.assertEqual(
            [
                ".github/workflows/**",
                "actions/**",
                "quality-report/**",
                "scripts/ci/**",
                ".github/tests/fixtures/**",
            ],
            triggers["pull_request"]["paths"],
        )
        self.assertEqual({}, self.doc["permissions"])
        self.assertIs(True, self.doc["concurrency"]["cancel-in-progress"])
        self.assertEqual("Reusable Workflows E2E", self.doc["name"])
        self.assertEqual(E2E_JOBS + ["e2e"], list(self.jobs))

    def test_header_says_what_is_not_called(self):
        header = self.text.split("\non:\n", 1)[0]

        for name in ("release-gate", "main-is-released", "greptile-summon", "starchart-refresh"):
            self.assertIn(name, header)
            self.assertNotIn("./.github/workflows/{0}.yml".format(name), self.text.split("\non:\n", 1)[1])

    def test_reusable_workflows_and_actions_are_called_locally(self):
        self.assertEqual("./.github/workflows/node-ci.yml", self.jobs["node"]["uses"])
        self.assertEqual("./.github/workflows/go-ci.yml", self.jobs["go"]["uses"])
        self.assertEqual(
            "./.github/workflows/quality-report-aggregate.yml",
            self.jobs["quality-report"]["uses"],
        )
        steps = self.jobs["composite-actions"]["steps"]
        local = [step["uses"] for step in steps if step.get("uses", "").startswith("./")]
        self.assertEqual(
            [
                "./actions/changes-gate",
                "./actions/changes-gate",
                "./actions/tree-receipt/verify",
                "./actions/tree-receipt/record",
            ],
            local,
        )
        for ref in local:
            self.assertTrue((ROOT / ref[2:] / "action.yml").is_file(), ref)
        for job in self.jobs.values():
            if "uses" in job:
                self.assertNotRegex(job["uses"], r"@")

    def test_final_job_needs_every_other_job_and_always_runs(self):
        final = self.jobs["e2e"]

        self.assertEqual("Reusable Workflows E2E", final["name"])
        self.assertEqual(sorted(E2E_JOBS), sorted(final["needs"]))
        self.assertEqual(sorted(set(self.jobs) - {"e2e"}), sorted(final["needs"]))
        self.assertEqual("always()", final["if"])
        self.assertEqual({}, final["permissions"])
        script = final["steps"][-1]["run"]
        for name in E2E_JOBS:
            self.assertIn("needs.{0}.result".format(name), json.dumps(final["steps"][-1]["env"]))
        self.assertIn('check node "$NODE_RESULT" success', script)
        self.assertIn('check completeness "$COMPLETENESS" true', script)
        self.assertIn('check reported_targets "$REPORTED_TARGETS" 2', script)
        self.assertIn('check canonical_score_pct "$CANONICAL_SCORE_PCT" 80.00', script)
        self.assertIn('exit "$failed"', script)

    def test_caller_permissions_cover_every_called_job_including_skipped(self):
        for name in ("node", "go", "quality-report"):
            granted = self.jobs[name].get("permissions")
            self.assertIsInstance(granted, dict, name)
            workflow = self.called(name)
            self.assertEqual({}, workflow.get("permissions"), name)
            for job_name, job in workflow["jobs"].items():
                for scope in (job.get("permissions") or {}):
                    with self.subTest(caller=name, job=job_name, scope=scope):
                        self.assertGreaterEqual(
                            level(granted, scope), level(job["permissions"], scope),
                        )
        self.assertEqual("write", self.jobs["go"]["permissions"]["security-events"])
        self.assertEqual("read", self.jobs["composite-actions"]["permissions"]["pull-requests"])
        self.assertEqual("read", self.jobs["composite-actions"]["permissions"]["statuses"])

    def test_every_runner_job_starts_with_harden_runner_in_audit_mode(self):
        for name, job in self.jobs.items():
            if "steps" not in job:
                continue
            with self.subTest(job=name):
                first = job["steps"][0]
                self.assertTrue(first["uses"].startswith("step-security/harden-runner@"))
                self.assertEqual("audit", first["with"]["egress-policy"])
                self.assertEqual("ubuntu-26.04", job["runs-on"])
                self.assertIn("timeout-minutes", job)

    def test_remote_actions_are_pinned_to_full_shas(self):
        remote = [
            step["uses"]
            for job in self.jobs.values()
            for step in job.get("steps", [])
            if not step.get("uses", "./").startswith("./")
        ]

        self.assertTrue(remote)
        for ref in remote:
            self.assertRegex(ref, r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")
        self.assertEqual(
            len(re.findall(r"(?m)^\s+uses: [^.$].*@", self.text)),
            len(re.findall(r"(?m)^\s+uses: \S+@[0-9a-f]{40} # v\S+$", self.text)),
        )

    def test_run_steps_never_interpolate_expressions(self):
        for name, job in self.jobs.items():
            for step in job.get("steps", []):
                if "run" in step:
                    with self.subTest(job=name, step=step.get("name")):
                        self.assertNotIn("${{", step["run"])

    def test_checkouts_do_not_persist_credentials(self):
        for name, job in self.jobs.items():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("actions/checkout@"):
                    with self.subTest(job=name):
                        self.assertIs(False, step["with"]["persist-credentials"])
        steps = self.jobs["composite-actions"]["steps"]
        checkout = next(s for s in steps if s["uses"].startswith("actions/checkout@"))
        self.assertEqual(2, checkout["with"]["fetch-depth"])

    def test_node_and_go_inputs_point_at_real_fixtures_and_scripts(self):
        node = self.jobs["node"]["with"]
        go = self.jobs["go"]["with"]

        for key in ("run-lint", "run-test", "run-build"):
            self.assertIs(True, node[key])
        self.assertEqual("e2e", node["artifact-namespace"])
        self.assertTrue((ROOT / node["module-directory"] / "package.json").is_file())
        self.assertTrue((ROOT / node["lockfile-path"]).is_file())
        lock = json.loads((ROOT / node["lockfile-path"]).read_text())
        package = json.loads((ROOT / node["module-directory"] / "package.json").read_text())
        self.assertNotIn("dependencies", package)
        self.assertEqual({""}, set(lock["packages"]))

        for key in ("run-test", "run-lint", "run-workflow-security"):
            self.assertIs(True, go[key])
        self.assertTrue((ROOT / go["module-directory"] / "go.mod").is_file())
        self.assertEqual(go["go-version-file"], go["go-cache-dependency-path"])
        self.assertTrue((ROOT / go["go-cache-dependency-path"]).is_file())
        gomod = (ROOT / go["module-directory"] / "go.mod").read_text()
        self.assertNotIn("require", gomod)
        version = re.search(r"(?m)^go (\d+)\.(\d+)(?:\.(\d+))?$", gomod)
        self.assertIsNotNone(version)
        self.assertLessEqual(tuple(int(p or 0) for p in version.groups()), (1, 27, 5))
        fuzzers = json.loads(go["fuzzers-json"])
        self.assertEqual(1, len(fuzzers))
        sources = "".join(p.read_text() for p in (ROOT / go["module-directory"]).glob("*_test.go"))
        self.assertIn("func {0}(f *testing.F)".format(fuzzers[0]["name"]), sources)

        for script in ("node-lint", "node-test", "node-build", "go-test", "go-lint", "go-fuzz"):
            path = ROOT / "scripts" / "ci" / "{0}.sh".format(script)
            with self.subTest(script=script):
                self.assertTrue(os.access(path, os.X_OK))
                body = path.read_text()
                self.assertTrue(body.startswith("#!/usr/bin/env bash\n"))
                self.assertIn("set -euo pipefail", body)

    def test_quality_fixtures_and_expected_outputs_match_the_aggregator(self):
        results = self.jobs["quality-results"]["steps"]
        uploads = [s for s in results if s["uses"].startswith("actions/upload-artifact@")]
        self.assertEqual(
            ["quality-result-config", "quality-result-filter"],
            [s["with"]["name"] for s in uploads],
        )
        for step in uploads:
            self.assertTrue((ROOT / step["with"]["path"] / "target-result.json").is_file())
            self.assertIs(True, step["with"]["overwrite"])
        self.assertEqual(["quality-results"], [self.jobs["quality-report"]["needs"]])
        params = self.jobs["quality-report"]["with"]
        self.assertEqual("mutation", params["track"])
        self.assertEqual("gremlins", params["tool"])
        self.assertEqual("advisory", params["policy"])
        self.assertEqual(["./internal/config", "./internal/filter"], json.loads(params["expected_targets"]))
        self.assertLessEqual(params["retention_days"], 7)

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "github-output"
            result = subprocess.run(
                [
                    sys.executable, str(ROOT / "quality-report/v1/quality_report.py"), "aggregate",
                    "--input-dir", str(FIXTURES / "quality-report/v1/canonical-score"),
                    "--output-dir", str(Path(tmp) / "out"),
                    "--repository", "CodesWhat/.github", "--ref", "refs/pull/1/merge",
                    "--sha", "a" * 40, "--run-id", "1", "--run-attempt", "1",
                    "--event", "pull_request", "--run-url", "https://example.invalid/run/1",
                    "--started-at", "2026-01-01T00:00:00Z", "--track", params["track"],
                    "--tool", params["tool"], "--policy", params["policy"],
                    "--expected-targets", params["expected_targets"],
                    "--report-name", params["report_name"], "--fail-on-incomplete", "true",
                    "--github-output", str(output),
                    "--github-step-summary", str(Path(tmp) / "summary"),
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            produced = dict(
                line.split("=", 1) for line in output.read_text().splitlines() if "=" in line
            )

        self.assertEqual("true", produced["completeness"])
        self.assertEqual("2", produced["reported_targets"])
        self.assertEqual("80.00", produced["canonical_score_pct"])

    def test_self_repository_ignores_are_limited_to_local_refs(self):
        for line in self.text.splitlines():
            if "zizmor: ignore" in line:
                self.assertRegex(
                    line, r"^\s+uses: \./\S+  # zizmor: ignore\[self-repository\]$",
                )
        self.assertEqual(7, self.text.count("zizmor: ignore[self-repository]"))


if __name__ == "__main__":
    unittest.main()
