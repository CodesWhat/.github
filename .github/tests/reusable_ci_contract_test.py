import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = {
    "go": ROOT / ".github/workflows/go-ci.yml",
    "node": ROOT / ".github/workflows/node-ci.yml",
    "release": ROOT / ".github/workflows/release-gate.yml",
}
TARGET_SHA = "a" * 40


class ReusableCIContractTest(unittest.TestCase):
    def test_workflow_call_interfaces_are_typed_and_have_no_outputs_or_secrets(self):
        go_inputs = [
            "module-directory",
            "go-version-file",
            "go-cache-dependency-path",
            "lint-check-name",
            "test-check-name",
            "fuzzers-json",
            "run-test",
            "run-lint",
            "run-govulncheck",
            "run-qlty",
            "run-goreleaser",
            "run-workflow-security",
            "run-commit-message",
            "run-codeql",
        ] + self.egress_inputs(
            (
                "test",
                "lint",
                "govulncheck",
                "workflow-security",
                "commit-message",
                "goreleaser",
                "codeql",
                "qlty",
                "fuzz",
            )
        ) + ["artifact-namespace"]
        node_inputs = [
            "module-directory",
            "node-version",
            "lockfile-path",
            "lint-check-name",
            "test-check-name",
            "build-check-name",
            "run-lint",
            "run-test",
            "run-build",
        ] + self.egress_inputs(("lint", "test", "build")) + ["artifact-namespace"]
        release_inputs = [
            "target-sha",
            "workflow-files-json",
            "max-attempts",
            "sleep-seconds",
        ]

        expected_inputs = {
            "go": go_inputs,
            "node": node_inputs,
            "release": release_inputs,
        }
        expected_jobs = {
            "go": {
                "test",
                "lint",
                "govulncheck",
                "workflow-security",
                "commit-message",
                "goreleaser",
                "codeql",
                "qlty",
                "fuzz",
            },
            "node": {"lint", "test", "build"},
            "release": {"gate"},
        }

        for name, path in WORKFLOWS.items():
            workflow = self.read_workflow(path)
            header = workflow.split("\npermissions:", 1)[0]
            inputs = re.findall(r"^      ([a-z][a-z0-9-]+):$", header, re.MULTILINE)
            self.assertEqual(expected_inputs[name], inputs)
            self.assertRegex(workflow, r"(?m)^on:\n  workflow_call:\s+inputs:")
            self.assertNotRegex(
                workflow,
                r"(?m)^  (push|pull_request|schedule|workflow_dispatch):",
            )
            self.assertNotIn("concurrency:", workflow)
            self.assertNotIn("outputs:", header)
            self.assertNotIn("secrets:", header)
            self.assertNotIn("secrets: inherit", workflow)
            self.assertIn("permissions: {}", workflow)

            jobs = set(
                re.findall(
                    r"^  ([a-z][a-z0-9-]+):$",
                    workflow.split("\njobs:\n", 1)[1],
                    re.MULTILINE,
                )
            )
            self.assertEqual(expected_jobs[name], jobs)

        self.assert_input("go", "module-directory", "string", default=".")
        self.assert_input("go", "go-version-file", "string", default="go.mod")
        self.assert_input("go", "go-cache-dependency-path", "string", default="go.sum")
        self.assert_input("go", "lint-check-name", "string", default="Go Lint")
        self.assert_input("go", "test-check-name", "string", default="Go Test")
        self.assert_input("go", "fuzzers-json", "string", default="[]")
        for input_name in ("run-test", "run-lint"):
            self.assert_input("go", input_name, "boolean", default="true")
        for input_name in (
            "run-govulncheck",
            "run-qlty",
            "run-goreleaser",
            "run-workflow-security",
            "run-commit-message",
            "run-codeql",
        ):
            self.assert_input("go", input_name, "boolean", default="false")

        self.assert_input("go", "artifact-namespace", "string", default="")
        self.assert_input("node", "artifact-namespace", "string", default="")
        self.assert_input("node", "module-directory", "string", default=".")
        self.assert_input("node", "node-version", "string", default="26")
        self.assert_input("node", "lockfile-path", "string", default="package-lock.json")
        self.assert_input("node", "lint-check-name", "string", default="Node Lint")
        self.assert_input("node", "test-check-name", "string", default="Node Test")
        self.assert_input("node", "build-check-name", "string", default="Node Build")
        for input_name in ("run-lint", "run-test", "run-build"):
            self.assert_input("node", input_name, "boolean", default="false")

        for workflow_name, job_names in (
            ("go", ("test", "lint", "govulncheck", "workflow-security", "commit-message", "goreleaser", "codeql", "qlty", "fuzz")),
            ("node", ("lint", "test", "build")),
        ):
            for job_name in job_names:
                self.assert_input(workflow_name, f"{job_name}-egress-policy", "string", default="audit")
                self.assert_input(workflow_name, f"{job_name}-allowed-endpoints", "string", default="")

        self.assert_input("release", "target-sha", "string", required=True)
        self.assert_input("release", "workflow-files-json", "string", required=True)
        self.assert_input("release", "max-attempts", "number", default="12")
        self.assert_input("release", "sleep-seconds", "number", default="300")

    def test_central_jobs_have_exact_names_fixed_commands_and_per_job_egress(self):
        go = self.read_workflow(WORKFLOWS["go"])
        expected_go_names = {
            "test": "${{ inputs.test-check-name }}",
            "lint": "${{ inputs.lint-check-name }}",
            "govulncheck": "Govulncheck",
            "workflow-security": "Workflow Security",
            "commit-message": "Commit Message",
            "goreleaser": "GoReleaser Config",
            "codeql": "CodeQL Analysis",
            "qlty": "Qlty Check",
            "fuzz": 'Go Fuzz (${{ matrix.fuzzer.name }})',
        }
        for job, display_name in expected_go_names.items():
            self.assertEqual(display_name, self.job_name(go, job))
            self.assert_job_egress(go, job)

        expected_go_scripts = [
            "./scripts/ci/go-test.sh",
            "./scripts/ci/go-lint.sh",
            "./scripts/ci/go-govulncheck.sh",
            "./scripts/ci/commit-message.sh",
            "./scripts/ci/go-release-check.sh",
            "./scripts/ci/go-codeql-build.sh",
            "./scripts/ci/go-qlty.sh",
            "./scripts/ci/go-fuzz.sh",
        ]
        self.assertEqual(expected_go_scripts, self.fixed_scripts(go))
        self.assertIn("fuzzer: ${{ fromJSON(inputs.fuzzers-json) }}", go)
        self.assertIn(
            "if: inputs.fuzzers-json != '' && fromJSON(inputs.fuzzers-json)[0] != null",
            go,
        )
        self.assertIn("go-version-file: ${{ inputs.go-version-file }}", go)
        self.assertIn("cache-dependency-path: ${{ inputs.go-cache-dependency-path }}", go)
        self.assertIn("MODULE_DIRECTORY: ${{ inputs.module-directory }}", go)

        node = self.read_workflow(WORKFLOWS["node"])
        expected_node_names = {
            "lint": "${{ inputs.lint-check-name }}",
            "test": "${{ inputs.test-check-name }}",
            "build": "${{ inputs.build-check-name }}",
        }
        for job, display_name in expected_node_names.items():
            self.assertEqual(display_name, self.job_name(node, job))
            self.assert_job_egress(node, job)
        self.assertEqual(
            [
                "./scripts/ci/node-lint.sh",
                "./scripts/ci/node-test.sh",
                "./scripts/ci/node-build.sh",
            ],
            self.fixed_scripts(node),
        )
        self.assertIn("node-version: ${{ inputs.node-version }}", node)
        self.assertIn("cache-dependency-path: ${{ inputs.lockfile-path }}", node)
        self.assertEqual(
            3, node.count("MODULE_DIRECTORY: ${{ inputs.module-directory }}")
        )

        for workflow in (go, node, self.read_workflow(WORKFLOWS["release"])):
            self.assertIn("runs-on: ubuntu-26.04", workflow)
            for action in re.findall(r"^\s+uses: ([^\s#]+)", workflow, re.MULTILINE):
                self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$")
            for run_block in re.findall(r"run: \|\n((?: {10}.*\n|\n)+)", workflow):
                self.assertNotIn("${{ inputs.", run_block)

    def test_artifact_uploads_are_central_and_fixed(self):
        go = self.read_workflow(WORKFLOWS["go"])
        node = self.read_workflow(WORKFLOWS["node"])

        self.assertEqual(
            ["artifacts/go-test/", "artifacts/go-fuzz/"],
            re.findall(r"^\s+path: (artifacts/[^\s]+)$", go, re.MULTILINE),
        )
        self.assertEqual(
            ["artifacts/node-test/", "artifacts/node-build/"],
            re.findall(r"^\s+path: (artifacts/[^\s]+)$", node, re.MULTILINE),
        )
        for workflow in (go, node):
            upload_count = workflow.count("actions/upload-artifact@")
            self.assertEqual(upload_count, workflow.count("if-no-files-found: ignore"))
            self.assertEqual(upload_count, workflow.count("retention-days: 14"))
            # The fuzz naming step also runs under always() so the upload has a name.
            self.assertEqual(
                upload_count + workflow.count("id: fuzz-artifact"),
                workflow.count("if: always()"),
            )

    def test_artifact_names_carry_the_optional_namespace(self):
        go = self.read_workflow(WORKFLOWS["go"])
        node = self.read_workflow(WORKFLOWS["node"])
        suffix = "${{ inputs.artifact-namespace != '' && format('-{0}', inputs.artifact-namespace) || '' }}"
        run = "${{ github.run_id }}-${{ github.run_attempt }}"

        for workflow, names in (
            (go, (f"go-test-{run}", f"go-fuzz-${{{{ steps.fuzz-artifact.outputs.name }}}}-{run}")),
            (node, (f"node-test-{run}", f"node-build-{run}")),
        ):
            for name in names:
                self.assertIn(f"          name: {name}{suffix}\n", workflow)

        step = self.fuzz_naming_step()
        self.assertIn("id: fuzz-artifact", step)
        self.assertIn("FUZZERS_JSON: ${{ inputs.fuzzers-json }}", step)
        self.assertIn("FUZZER: ${{ matrix.fuzzer.name }}", step)
        self.assertIn("JOB_INDEX: ${{ strategy.job-index }}", step)
        self.assertNotIn("${{", self.fuzz_naming_script())

    def test_fuzz_artifact_name_is_unchanged_unless_the_fuzzer_name_repeats(self):
        unique = json.dumps([{"name": "FuzzA", "pkg": "./a"}, {"name": "FuzzB", "pkg": "./b"}])
        duplicate = json.dumps([{"name": "FuzzA", "pkg": "./a"}, {"name": "FuzzA", "pkg": "./b"}])

        self.assertEqual("FuzzA", self.run_fuzz_naming(unique, "FuzzA", "0"))
        self.assertEqual("FuzzA-1", self.run_fuzz_naming(duplicate, "FuzzA", "1"))

    def test_release_gate_checks_every_workflow_by_exact_sha_push_and_nonempty_branch(self):
        exact_success = {
            "head_sha": TARGET_SHA,
            "event": "push",
            "head_branch": "dev/v1.7",
            "status": "completed",
            "conclusion": "success",
        }
        wrong_runs = [
            {**exact_success, "event": "pull_request"},
            {**exact_success, "head_branch": ""},
            {**exact_success, "head_sha": "b" * 40},
        ]
        result = self.run_release_gate(
            {
                "ci-verify.yml": wrong_runs + [exact_success],
                "e2e-playwright.yml": [
                    {**exact_success, "head_branch": "main"},
                ],
            }
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(f"Found successful CI Verify push run for {TARGET_SHA}.", result.stdout)
        self.assertIn(f"Found successful E2E Playwright push run for {TARGET_SHA}.", result.stdout)

    def test_release_gate_keeps_authoritative_client_side_run_filtering(self):
        release = self.read_workflow(WORKFLOWS["release"])

        self.assertIn("for ((page=1; page<=10; page++)); do", release)
        self.assertIn("/runs?per_page=100&page=${page}\"", release)
        self.assertIn("-lt 100 ]; then", release)
        self.assertNotRegex(release, r"runs\?[^\"\n]*(?:event|head_sha)=")
        self.assertIn("spuriously returning 0 results since 2026-04-27", release)

    def test_release_gate_finds_a_target_run_on_a_later_page(self):
        filler = {
            "head_sha": "b" * 40,
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
        }
        exact_success = {**filler, "head_sha": TARGET_SHA}
        result = self.run_release_gate(
            {"ci-verify.yml": [filler] * 100},
            extra_pages_by_workflow={"ci-verify.yml": [[exact_success]]},
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(f"Found successful CI Verify push run for {TARGET_SHA}.", result.stdout)
        self.assertEqual(2, len(result.requests), result.requests)
        self.assertTrue(result.requests[1].endswith("/runs?per_page=100&page=2"))

    def test_release_gate_stops_paging_after_a_short_page(self):
        short_page = [
            {
                "head_sha": "b" * 40,
                "event": "push",
                "head_branch": "main",
                "status": "completed",
                "conclusion": "success",
            }
        ] * 99
        result = self.run_release_gate({"ci-verify.yml": short_page})

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(1, len(result.requests), result.requests)
        self.assertTrue(result.requests[0].endswith("/runs?per_page=100&page=1"))

    def test_release_gate_finds_a_target_run_past_five_pages(self):
        filler = {
            "head_sha": "b" * 40,
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
        }
        exact_success = {**filler, "head_sha": TARGET_SHA}
        result = self.run_release_gate(
            {"ci-verify.yml": [filler] * 100},
            extra_pages_by_workflow={
                "ci-verify.yml": [[filler] * 100] * 4 + [[exact_success]]
            },
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(f"Found successful CI Verify push run for {TARGET_SHA}.", result.stdout)
        self.assertEqual(6, len(result.requests), result.requests)

    def test_release_gate_times_out_when_pages_are_exhausted_without_a_match(self):
        filler = {
            "head_sha": "b" * 40,
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
        }
        result = self.run_release_gate(
            {"ci-verify.yml": [filler] * 100},
            extra_pages_by_workflow={"ci-verify.yml": [[filler] * 100] * 4},
        )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Timed out waiting for successful CI Verify push run", result.stdout + result.stderr)
        self.assertEqual(6, len(result.requests), result.requests)

    def test_release_gate_caps_paging_at_the_api_result_ceiling(self):
        filler = {
            "head_sha": "b" * 40,
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
        }
        result = self.run_release_gate(
            {"ci-verify.yml": [filler] * 100},
            extra_pages_by_workflow={"ci-verify.yml": [[filler] * 100] * 14},
        )

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(10, len(result.requests), result.requests)

    def test_release_gate_uses_one_shared_poll_budget_for_every_workflow(self):
        in_progress = {
            "head_sha": TARGET_SHA,
            "event": "push",
            "head_branch": "dev/v1.7",
            "status": "in_progress",
            "conclusion": None,
        }
        success = {**in_progress, "status": "completed", "conclusion": "success"}
        result = self.run_release_gate(
            {},
            runs_sequences_by_workflow={
                "ci-verify.yml": [[in_progress], [success]],
                "e2e-playwright.yml": [[in_progress], [success]],
            },
            max_attempts="2",
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(1, result.stdout.count("FAKE_SLEEP"), result.stdout)

    def test_release_gate_waits_when_an_exact_run_is_still_in_progress(self):
        exact_run = {
            "head_sha": TARGET_SHA,
            "event": "push",
            "head_branch": "main",
        }
        result = self.run_release_gate(
            {
                "ci-verify.yml": [
                    {**exact_run, "status": "completed", "conclusion": "failure"},
                    {**exact_run, "status": "in_progress", "conclusion": None},
                ],
            }
        )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Attempt 1/1: waiting for CI Verify", result.stdout)
        self.assertIn(
            f"Timed out waiting for successful CI Verify push run for {TARGET_SHA}.",
            result.stdout,
        )

    def test_release_gate_needs_only_one_successful_push_run(self):
        exact_run = {
            "head_sha": TARGET_SHA,
            "event": "push",
            "head_branch": "main",
        }
        success = {**exact_run, "status": "completed", "conclusion": "success"}
        others = (
            {**exact_run, "status": "completed", "conclusion": "failure"},
            {**exact_run, "status": "in_progress", "conclusion": None},
        )
        for other in others:
            with self.subTest(status=other["status"]):
                result = self.run_release_gate({"ci-verify.yml": [success, other]})
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)

        workflow = (ROOT / ".github/workflows/release-gate.yml").read_text()
        description = workflow.split("      target-sha:\n", 1)[1].split("required:", 1)[0]
        self.assertIn("at least one", " ".join(description.split()))

    def test_release_gate_fails_closed_when_any_workflow_lacks_exact_success(self):
        result = self.run_release_gate(
            {
                "ci-verify.yml": [
                    {
                        "head_sha": TARGET_SHA,
                        "event": "push",
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "success",
                    }
                ],
                "e2e-playwright.yml": [
                    {
                        "head_sha": "b" * 40,
                        "event": "push",
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "success",
                    }
                ],
            }
        )

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"Timed out waiting for successful E2E Playwright push run for {TARGET_SHA}.",
            result.stdout,
        )

    def test_release_gate_rejects_unsafe_inputs_before_api_calls(self):
        bad_sha = self.run_release_gate({"ci-verify.yml": []}, target_sha="main")
        bad_files = self.run_release_gate(
            {"ci-verify.yml": []},
            workflow_files_json='["../../release.yml"]',
        )
        bad_attempts = self.run_release_gate(
            {"ci-verify.yml": []},
            max_attempts="0",
        )

        self.assertNotEqual(0, bad_sha.returncode)
        self.assertIn("target-sha must be a full lowercase commit SHA", bad_sha.stdout)
        self.assertNotEqual(0, bad_files.returncode)
        self.assertIn("workflow-files-json must be a nonempty JSON array", bad_files.stdout)
        self.assertNotEqual(0, bad_attempts.returncode)
        self.assertIn("max-attempts must be a positive integer", bad_attempts.stdout)

    def test_release_gate_requires_exactly_one_json_document(self):
        """jq -e only reports the last document, so an earlier one could skip
        validation and drop its workflow from the gate."""
        success = {
            "head_sha": TARGET_SHA,
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
        }
        runs = {"ci-verify.yml": [success], "e2e-playwright.yml": [success]}
        for value in (
            '"ci-verify.yml"\n["e2e-playwright.yml"]',
            '["ci-verify.yml"]\n["e2e-playwright.yml"]',
        ):
            with self.subTest(value=value):
                result = self.run_release_gate(runs, workflow_files_json=value)
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertIn(
                    "::error::workflow-files-json must be a nonempty JSON array of workflow filenames.",
                    result.stdout,
                )
                self.assertEqual([], result.calls)

        result = self.run_release_gate(
            runs, workflow_files_json='["ci-verify.yml","e2e-playwright.yml"]'
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        for name in ("CI Verify", "E2E Playwright"):
            self.assertIn(f"Found successful {name} push run", result.stdout)

    def test_go_fuzz_fails_when_the_target_does_not_exist(self):
        """go test -fuzz exits 0 when nothing matches, so a renamed target
        would pass without fuzzing anything."""
        for label, listed in (
            ("missing", "ok  \texample.com/m\t0.01s\n"),
            ("prefix only", "FuzzAddMore\nok  \texample.com/m\t0.01s\n"),
        ):
            with self.subTest(label):
                result = self.run_go_fuzz(listed)
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertIn("::error::", result.stdout)
                self.assertIn("FuzzAdd", result.stdout)
                self.assertIn("./pkg", result.stdout)
                self.assertEqual(["test -list ^FuzzAdd$ ./pkg"], result.calls)
                self.assertIn("::error::", result.log)

    def test_go_fuzz_rejects_an_ordinary_test_name(self):
        """go test -list prints ordinary tests too, and -fuzz ignores them."""
        result = self.run_go_fuzz(
            "TestAdd\nok  \texample.com/m\t0.01s\n", fuzzer="TestAdd"
        )

        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("::error::no fuzz target named TestAdd", result.stdout)

    def test_go_fuzz_runs_an_existing_target_and_keeps_the_log(self):
        result = self.run_go_fuzz("FuzzAdd\nok  \texample.com/m\t0.01s\n")

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(
            [
                "test -list ^FuzzAdd$ ./pkg",
                "test -run ^$ -fuzz ^FuzzAdd$ -fuzztime 5s ./pkg",
            ],
            result.calls,
        )
        self.assertIn("fuzz: elapsed", result.log)

    def test_go_fuzz_shows_the_output_when_listing_fails(self):
        result = self.run_go_fuzz("./pkg/a.go:3: undefined: nope\n", list_status="2")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("undefined: nope", result.stdout)
        self.assertIn("undefined: nope", result.log)
        self.assertEqual(["test -list ^FuzzAdd$ ./pkg"], result.calls)

    def test_release_gate_rejects_non_github_api_hosts_before_api_calls(self):
        result = self.run_release_gate(
            {
                "ci-verify.yml": [
                    {
                        "head_sha": TARGET_SHA,
                        "event": "push",
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "success",
                    }
                ]
            },
            api_url="https://github.example/api/v3",
        )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("release-gate supports api.github.com only", result.stdout)

    def test_standards_validation_runs_this_contract(self):
        workflow = self.read_workflow(ROOT / ".github/workflows/standards-validation.yml")
        self.assertEqual(1, workflow.count("python3 .github/tests/reusable_ci_contract_test.py"))

    def egress_inputs(self, job_names):
        return [item for job in job_names for item in (f"{job}-egress-policy", f"{job}-allowed-endpoints")]

    def read_workflow(self, path):
        self.assertTrue(path.is_file(), f"missing reusable workflow: {path.name}")
        return path.read_text()

    def input_header(self, workflow_name):
        workflow = self.read_workflow(WORKFLOWS[workflow_name])
        return workflow.split("\npermissions:", 1)[0]

    def assert_input(self, workflow_name, input_name, input_type, default=None, required=False):
        header = self.input_header(workflow_name)
        block = header.split(f"      {input_name}:\n", 1)[1]
        next_input = re.search(r"^      [a-z][a-z0-9-]+:$", block, re.MULTILINE)
        if next_input:
            block = block[: next_input.start()]
        self.assertIn(f"        type: {input_type}\n", block)
        if default is not None:
            expected = (
                f'        default: "{default}"\n'
                if default in {"", "[]"}
                else f"        default: {default}\n"
            )
            self.assertIn(expected, block)
        if required:
            self.assertIn("        required: true\n", block)

    def job_section(self, workflow, job_name):
        jobs = workflow.split("\njobs:\n", 1)[1]
        section = jobs.split(f"  {job_name}:\n", 1)[1]
        next_job = re.search(r"^  [a-z][a-z0-9-]+:$", section, re.MULTILINE)
        return section[: next_job.start()] if next_job else section

    def job_name(self, workflow, job_name):
        section = self.job_section(workflow, job_name)
        return re.search(r"^    name: (.+)$", section, re.MULTILINE).group(1).strip('"')

    def assert_job_egress(self, workflow, job_name):
        section = self.job_section(workflow, job_name)
        self.assertIn(f"egress-policy: ${{{{ inputs.{job_name}-egress-policy }}}}", section)
        self.assertIn(f"allowed-endpoints: ${{{{ inputs.{job_name}-allowed-endpoints }}}}", section)

    def fixed_scripts(self, workflow):
        return re.findall(r"^\s+run: (\./scripts/ci/[^\s]+)$", workflow, re.MULTILINE)

    def fuzz_naming_step(self):
        go = self.read_workflow(WORKFLOWS["go"])
        marker = "      - name: Name Go fuzz artifact\n"
        self.assertIn(marker, go)
        return go.split(marker, 1)[1].split("\n      - name:", 1)[0]

    def fuzz_naming_script(self):
        block = self.fuzz_naming_step().split("        run: |\n", 1)[1]
        return "\n".join(line[10:] for line in block.splitlines())

    def run_fuzz_naming(self, fuzzers_json, fuzzer, job_index):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "output"
            output.write_text("")
            env = os.environ.copy()
            env.update(
                {
                    "FUZZERS_JSON": fuzzers_json,
                    "FUZZER": fuzzer,
                    "JOB_INDEX": job_index,
                    "GITHUB_OUTPUT": str(output),
                }
            )
            result = subprocess.run(
                ["bash", "-c", self.fuzz_naming_script()],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            return output.read_text().strip().removeprefix("name=")

    def run_go_fuzz(self, list_output, list_status="0", fuzzer="FuzzAdd"):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            fake_bin = temp / "bin"
            fake_bin.mkdir()
            go = fake_bin / "go"
            go.write_text(
                "#!/usr/bin/env bash\n"
                "printf '%s\\n' \"$*\" >> \"$GO_CALLS\"\n"
                "if [ \"$2\" = -list ]; then\n"
                "  printf '%s' \"$LIST_OUTPUT\" >&$((LIST_STATUS == 0 ? 1 : 2))\n"
                "  exit \"$LIST_STATUS\"\n"
                "fi\n"
                "echo 'fuzz: elapsed: 5s'\n"
            )
            go.chmod(0o755)
            calls = temp / "calls.log"
            env = os.environ.copy()
            env.update(
                {
                    "FUZZER": fuzzer,
                    "PKG": "./pkg",
                    "MODULE_DIRECTORY": ".",
                    "GO_CALLS": str(calls),
                    "LIST_OUTPUT": list_output,
                    "LIST_STATUS": list_status,
                    "PATH": f"{fake_bin}:{env['PATH']}",
                }
            )
            result = subprocess.run(
                ["bash", str(ROOT / "scripts/ci/go-fuzz.sh")],
                cwd=temp,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            result.calls = calls.read_text().splitlines() if calls.exists() else []
            log = temp / f"artifacts/go-fuzz/{fuzzer}.log"
            result.log = log.read_text() if log.exists() else ""
            return result

    def release_gate_script(self):
        workflow = self.read_workflow(WORKFLOWS["release"])
        marker = "      - name: Verify required CI workflows\n"
        self.assertIn(marker, workflow)
        step = workflow.split(marker, 1)[1]
        block = step.split("        run: |\n", 1)[1]
        lines = []
        for line in block.splitlines():
            if line.startswith("          "):
                lines.append(line[10:])
            elif not line:
                lines.append("")
            else:
                break
        self.assertTrue(lines, "release gate shell step is empty")
        return "\n".join(lines)

    def run_release_gate(
        self,
        runs_by_workflow,
        target_sha=TARGET_SHA,
        workflow_files_json=None,
        max_attempts="1",
        api_url="https://api.github.com",
        runs_sequences_by_workflow=None,
        extra_pages_by_workflow=None,
    ):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            fake_bin = temp / "bin"
            fake_bin.mkdir()
            fixtures = temp / "fixtures"
            fixtures.mkdir()

            metadata = {
                "ci-verify.yml": (123, "CI Verify"),
                "e2e-playwright.yml": (456, "E2E Playwright"),
            }
            sequences = {
                workflow_file: [runs]
                for workflow_file, runs in runs_by_workflow.items()
            }
            sequences.update(runs_sequences_by_workflow or {})
            for workflow_file, runs_sequence in sequences.items():
                workflow_id = metadata[workflow_file][0]
                for index, runs in enumerate(runs_sequence, start=1):
                    (fixtures / f"{workflow_id}.{index}.json").write_text(
                        json.dumps({"workflow_runs": runs})
                    )
                (fixtures / f"{workflow_id}.last").write_text(str(len(runs_sequence)))

            # Extra pages (2, 3, ...) served for the first poll of a workflow.
            for workflow_file, pages in (extra_pages_by_workflow or {}).items():
                workflow_id = metadata[workflow_file][0]
                for page, runs in enumerate(pages, start=2):
                    (fixtures / f"{workflow_id}.1.p{page}.json").write_text(
                        json.dumps({"workflow_runs": runs})
                    )

            curl = fake_bin / "curl"
            curl.write_text(
                "#!/usr/bin/env bash\n"
                "for argument in \"$@\"; do url=\"$argument\"; done\n"
                "printf '%s\\n' \"$url\" >> \"$RUNS_FIXTURES/calls.log\"\n"
                "case \"$url\" in\n"
                "  */actions/workflows/ci-verify.yml) printf '%s' '{\"id\":123,\"name\":\"CI Verify\",\"path\":\".github/workflows/ci-verify.yml\"}' ;;\n"
                "  */actions/workflows/e2e-playwright.yml) printf '%s' '{\"id\":456,\"name\":\"E2E Playwright\",\"path\":\".github/workflows/e2e-playwright.yml\"}' ;;\n"
                "  */actions/workflows/123/runs?per_page=100\\&page=*) workflow_id=123 ;;\n"
                "  */actions/workflows/456/runs?per_page=100\\&page=*) workflow_id=456 ;;\n"
                "  *) printf 'unexpected URL: %s\\n' \"$url\" >&2; exit 22 ;;\n"
                "esac\n"
                "if [ -n \"${workflow_id:-}\" ]; then\n"
                "  printf '%s\\n' \"$url\" >> \"$RUNS_FIXTURES/requests.log\"\n"
                "  page=\"${url##*page=}\"\n"
                "  count_file=\"$RUNS_FIXTURES/$workflow_id.count\"\n"
                "  count=0\n"
                "  [ ! -f \"$count_file\" ] || count=$(cat \"$count_file\")\n"
                "  if [ \"$page\" = 1 ]; then\n"
                "    count=$((count + 1))\n"
                "    printf '%s' \"$count\" > \"$count_file\"\n"
                "  fi\n"
                "  last=$(cat \"$RUNS_FIXTURES/$workflow_id.last\")\n"
                "  [ \"$count\" -le \"$last\" ] || count=\"$last\"\n"
                "  if [ \"$page\" = 1 ]; then\n"
                "    cat \"$RUNS_FIXTURES/$workflow_id.$count.json\"\n"
                "  elif [ -f \"$RUNS_FIXTURES/$workflow_id.$count.p$page.json\" ]; then\n"
                "    cat \"$RUNS_FIXTURES/$workflow_id.$count.p$page.json\"\n"
                "  else\n"
                "    printf '%s' '{\"workflow_runs\":[]}'\n"
                "  fi\n"
                "fi\n"
            )
            curl.chmod(0o755)

            sleep = fake_bin / "sleep"
            sleep.write_text("#!/usr/bin/env bash\nprintf 'FAKE_SLEEP %s\\n' \"$1\"\n")
            sleep.chmod(0o755)

            if workflow_files_json is None:
                workflow_files_json = json.dumps(list(sequences))
            env = os.environ.copy()
            env.update(
                {
                    "GH_TOKEN": "test-token",
                    "GITHUB_API_URL": api_url,
                    "GITHUB_REPOSITORY": "CodesWhat/example",
                    "MAX_ATTEMPTS": max_attempts,
                    "PATH": f"{fake_bin}:{env['PATH']}",
                    "RUNS_FIXTURES": str(fixtures),
                    "SLEEP_SECONDS": "0",
                    "TARGET_SHA": target_sha,
                    "WORKFLOW_FILES_JSON": workflow_files_json,
                }
            )
            result = subprocess.run(
                ["bash", "-c", self.release_gate_script()],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            log = fixtures / "requests.log"
            result.requests = log.read_text().splitlines() if log.exists() else []
            calls = fixtures / "calls.log"
            result.calls = calls.read_text().splitlines() if calls.exists() else []
            return result


if __name__ == "__main__":
    unittest.main()
