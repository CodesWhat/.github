import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
CONTRACT_ROOT = ROOT / "quality-report" / "v1"
FIXTURES = ROOT / ".github" / "tests" / "fixtures" / "quality-report" / "v1"
SCRIPT = CONTRACT_ROOT / "quality_report.py"
SCHEMA = CONTRACT_ROOT / "schema.json"
WORKFLOW = ROOT / ".github" / "workflows" / "quality-report-aggregate.yml"
DECISION = ROOT / "decisions" / "quality-reporting.md"
SHA = "0123456789abcdef0123456789abcdef01234567"
SELECTOR = CONTRACT_ROOT / "select_artifacts.py"
QUALITY_REPORT = runpy.run_path(str(SCRIPT))
SELECTOR_MODULE = runpy.run_path(str(SELECTOR))


class QualityReportContractTest(unittest.TestCase):
    def test_fixture_inventory_covers_failure_and_score_boundaries(self):
        self.assertEqual(
            {
                "canonical-score",
                "complete",
                "crash",
                "incomplete",
                "native-score",
                "parse-error",
            },
            {path.name for path in FIXTURES.iterdir() if path.is_dir()},
        )

    def test_complete_fuzz_fixture_emits_a_valid_report_and_summary(self):
        result, report, summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("quality-report/v1", report["schema_version"])
        self.assertEqual("report", report["kind"])
        self.assertEqual(
            {"expected": 2, "reported": 2, "complete": True},
            report["completeness"],
        )
        self.assertEqual("passed", report["outcome"])
        self.assertEqual(420, report["metrics"]["declared_budget_seconds"])
        self.assertEqual(420.0, report["metrics"]["elapsed_seconds"])
        self.assertEqual(1900000, report["metrics"]["executions"])
        self.assertEqual(5, report["metrics"]["new_interesting_inputs"])
        self.assertNotIn("canonical_score_pct", report["metrics"])
        self.assertIn("complete 2/2", summary)
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_aggregate_rejects_fail_on_incomplete_false(self):
        result, report, _summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
            fail_on_incomplete="false",
        )

        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(
            "fail_on_incomplete must be true for CodesWhat telemetry",
            report["errors"],
        )
        self.assertNotEqual("passed", report["outcome"])

    def test_incomplete_fixture_fails_closed_without_a_subset_score(self):
        result, report, summary = self.aggregate(
            "incomplete",
            track="mutation",
            tool="stryker",
            expected=["apps-api-ops-1", "apps-api-ops-2"],
        )

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(
            {"expected": 2, "reported": 1, "complete": False},
            report["completeness"],
        )
        self.assertEqual("error", report["outcome"])
        self.assertIsNone(report["metrics"])
        self.assertIn("missing target: apps-api-ops-2", report["errors"])
        self.assertIn("partial 1/2", summary)
        self.assertNotIn("Canonical score", summary)
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_partial_rerun_without_a_replacement_fails_closed(self):
        def drop_stale_target(input_dir):
            shutil.rmtree(input_dir / "quality-result-stats")

        result, report, summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
            input_mutator=drop_stale_target,
        )

        self.assertNotEqual(0, result.returncode)
        self.assertFalse(report["completeness"]["complete"])
        self.assertEqual("error", report["outcome"])
        self.assertIsNone(report["metrics"])
        self.assertNotIn("Canonical score", summary)

    def selector_fetch(self, artifacts, started_at="2026-08-13T12:00:00Z"):
        calls = []

        def fetch(path):
            calls.append(path)
            if "/attempts/" in path:
                return {"run_started_at": started_at}
            page = int(path.rsplit("page=", 1)[1])
            size = SELECTOR_MODULE["PAGE_SIZE"]
            return {
                "total_count": len(artifacts),
                "artifacts": artifacts[(page - 1) * size : page * size],
            }

        return fetch, calls

    def artifact(self, artifact_id, created_at, name="quality-result-a"):
        return {"id": artifact_id, "name": name, "created_at": created_at}

    def select(self, artifacts, pattern="quality-result-*", **kwargs):
        fetch, calls = self.selector_fetch(artifacts, **kwargs)
        ids = SELECTOR_MODULE["select_artifacts"](
            "CodesWhat/example", "1", "2", pattern, fetch
        )
        return ids, calls

    def test_selector_keeps_only_fresh_artifacts_matching_the_pattern(self):
        ids, calls = self.select(
            [
                self.artifact(1, "2026-08-13T11:59:59Z"),
                self.artifact(2, "2026-08-13T12:00:01Z"),
                self.artifact(3, "2026-08-13T12:05:00Z", name="other-result"),
                self.artifact(4, "2026-08-13T12:10:00Z", name="quality-result-b"),
            ]
        )

        self.assertEqual([2, 4], ids)
        self.assertIn("/repos/CodesWhat/example/actions/runs/1/attempts/2", calls[0])

    def test_selector_expands_brace_alternatives_like_download_artifact(self):
        ids, _ = self.select(
            [
                self.artifact(1, "2026-08-13T12:01:00Z", name="quality-result-auth"),
                self.artifact(2, "2026-08-13T12:01:00Z", name="quality-result-stats"),
                self.artifact(3, "2026-08-13T12:01:00Z", name="quality-result-other"),
                self.artifact(4, "2026-08-13T11:00:00Z", name="quality-result-auth"),
            ],
            pattern="quality-result-{auth,stats}",
        )

        self.assertEqual([1, 2], ids)

    def test_selector_selects_extglob_alternatives(self):
        ids, _ = self.select(
            [
                self.artifact(1, "2026-08-13T12:01:00Z", name="quality-result-auth"),
                self.artifact(2, "2026-08-13T12:01:00Z", name="quality-result-stats"),
                self.artifact(3, "2026-08-13T12:01:00Z", name="quality-result-other"),
            ],
            pattern="quality-result-@(auth|stats)",
        )

        self.assertEqual([1, 2], ids)

    def test_matches_agrees_with_minimatch_defaults(self):
        # Each row was checked against minimatch 10 with default options, the
        # matcher actions/download-artifact applies to its pattern input.
        rows = [
            ("quality-result-*", "quality-result-auth", True),
            ("quality-result-*", "quality-result-", True),
            ("quality-result-*", "quality-report-auth", False),
            ("quality-result-{auth,stats}", "quality-result-stats", True),
            ("quality-result-{auth,stats}", "quality-result-other", False),
            ("result-{1..3}", "result-2", True),
            ("result-{1..3}", "result-4", False),
            ("{a,{b,c}}", "c", True),
            ("a{b", "a{b", True),
            ("quality-result-@(auth|stats)", "quality-result-auth", True),
            ("quality-result-@(auth|stats)", "quality-result-other", False),
            ("@(a|b)c", "bc", True),
            ("@(a|b)c", "abc", False),
            ("?(a|b)c", "c", True),
            ("?(a|b)c", "abc", False),
            ("+(x)", "xxx", True),
            ("+(x)", "", False),
            ("*(a|b)c", "ababc", True),
            ("*(a|b)c", "abcd", False),
            ("target-result-!(windows)-*", "target-result-linux-x64", True),
            ("target-result-!(windows)-*", "target-result-windows-x64", False),
            # a leading ! negates the whole pattern, so !(...) at the start is
            # not an extglob: it negates the literal "(auth)*"
            ("!(auth)*", "stats", True),
            ("!(auth)*", "authz", True),
            ("!(a)", "a", True),
            ("!!(a)", "(a)", True),
            ("!a", "b", True),
            ("!a", "a", False),
            ("!!a", "a", True),
            ("#a", "#a", False),
            ("", "", True),
            ("", "a", False),
            ("*", ".hidden", False),
            ("*", "visible", True),
            (".*", ".hidden", True),
            ("?", ".", False),
            ("[a-c]x", "bx", True),
            ("[a-c]x", ".x", False),
            ("@(.a|b)", ".a", True),
            ("*(a|b)", ".a", False),
            ("+(*|.a)", ".a", True),
            ("[abc]", "b", True),
            ("[a-c]", "d", False),
            ("[!a]", "b", True),
            ("[^a]", "a", False),
            ("[a", "[a", True),
            ("[]a]", "]", True),
            ("[[:alpha:]]", "q", True),
            ("[[:alpha:]]", "7", False),
            ("[[:digit:]]x", "7x", True),
            ("a\\*", "a*", True),
            ("a\\*", "ab", False),
            ("@(a|b", "@(a|b", True),
            ("@()", "@()", True),
            ("quality-report-.dist", "quality-report-.dist", True),
            ("quality-report-*", "quality-report-.dist", True),
            ("*.txt", "a.txt", True),
            ("*.txt", ".txt", False),
            ("Quality-*", "quality-a", False),
        ]
        matches = SELECTOR_MODULE["matches"]
        for pattern, name, expected in rows:
            with self.subTest(pattern=pattern, name=name):
                self.assertIs(expected, matches(name, pattern))

    def test_selector_refuses_constructs_it_cannot_mirror(self):
        error = SELECTOR_MODULE["SelectionError"]
        for pattern in ("**/quality-result-a", "quality-result-a/**", "a\\|b", "a-[[:alpha:]]"):
            with self.subTest(pattern=pattern):
                with self.assertRaises(error):
                    self.select(
                        [self.artifact(1, "2026-08-13T12:01:00Z", name="quality-result-a")],
                        pattern=pattern,
                    )

    def refuses(self, pattern):
        error = SELECTOR_MODULE["SelectionError"]
        with self.assertRaises(error):
            self.select(
                [self.artifact(1, "2026-08-13T12:01:00Z", name="quality-result-a")],
                pattern=pattern,
            )

    def test_oversized_brace_range_bound_is_a_selection_error(self):
        self.refuses("a-{1.." + "9" * 4301 + "}")
        self.refuses("a-{" + "9" * 4301 + "..1}")
        self.assertEqual(["a-1", "a-2", "a-3"], SELECTOR_MODULE["expand_braces"]("a-{1..3}"))

    def test_brace_expansion_deduplicates_a_large_range_quickly(self):
        expanded = SELECTOR_MODULE["expand_braces"]("a-{0..99999}")
        self.assertEqual(100000, len(expanded))
        self.assertEqual("a-0", expanded[0])
        self.assertEqual(["a-1", "a-2"], SELECTOR_MODULE["expand_braces"]("a-{1,2,1}"))

    def test_deeply_nested_extglob_is_a_selection_error(self):
        self.refuses("@(" * 2000 + "a" + ")" * 2000)
        self.refuses("@(" * 65 + "a" + ")" * 65)
        self.assertTrue(SELECTOR_MODULE["matches"]("a", "@(@(a))"))

    def test_many_negation_groups_is_a_selection_error(self):
        started = time.monotonic()
        self.refuses("quality-result-" + "!(x)" * 14)
        self.refuses("quality-result-" + "!(x)" * 25)
        self.refuses("a" + "!(x|y|z)" * 8)
        self.assertLess(time.monotonic() - started, 2)

    def test_negation_copies_of_a_long_literal_are_a_selection_error(self):
        started = time.monotonic()
        self.refuses("quality-result-" + "!(x)" * 10 + "a" * 60000)
        matches = SELECTOR_MODULE["matches"]
        self.assertTrue(matches("a" * 60000, "*" + "a" * 59999))
        self.assertLess(time.monotonic() - started, 2)

    def test_ordinary_negation_groups_still_match(self):
        matches = SELECTOR_MODULE["matches"]
        started = time.monotonic()
        self.assertTrue(matches("ab", "!(a)!(b)"))
        self.assertTrue(matches("xy", "!(a)!(b)"))
        self.assertTrue(matches("quality-result-y", "quality-result-!(x)"))
        self.assertFalse(matches("quality-result-x", "quality-result-!(x)"))
        self.assertTrue(matches("pre-q-r", "pre-!(a)-!(b)"))
        self.assertFalse(matches("pre-a-r", "pre-!(a)-!(a)"))
        eight = "q-" + "!(x)" * 8
        self.assertTrue(matches("q-yyyyyyyy", eight))
        self.assertTrue(matches("q-y", eight))
        self.assertLess(time.monotonic() - started, 2)

    def test_escaped_pipe_is_refused_before_suffix_shortcuts(self):
        self.refuses("*a\\|b")
        self.refuses("??\\|b")
        self.assertTrue(SELECTOR_MODULE["matches"]("xa", "*a"))
        self.assertTrue(SELECTOR_MODULE["matches"]("b", "@(a|b)"))

    def test_brace_expansion_cap_never_drops_alternatives_silently(self):
        self.refuses("!{quality-result-{0..99999},a/../b}")
        self.refuses("!{quality-result-{0..1},a/../b}")
        self.refuses("{0..100000}")
        self.refuses("{0..99999}{a,b}")

    def test_brace_expansion_handles_nesting_and_literals(self):
        expand = SELECTOR_MODULE["expand_braces"]
        self.assertEqual(["a-x-1", "a-x-2", "a-y"], expand("a-{x-{1,2},y}"))
        self.assertEqual(["a-{x}"], expand("a-{x}"))
        self.assertEqual(["a-{x,y"], expand("a-{x,y"))
        self.assertEqual(["quality-result-*"], expand("quality-result-*"))

    def test_selector_rejects_an_artifact_created_at_the_attempt_start(self):
        ids, _ = self.select([self.artifact(1, "2026-08-13T12:00:00Z")])

        self.assertEqual([], ids)

    def test_selector_reads_every_artifact_page(self):
        artifacts = [
            self.artifact(i, "2026-08-13T13:00:00Z", name="quality-result-{0}".format(i))
            for i in range(1, 251)
        ]
        ids, calls = self.select(artifacts)

        self.assertEqual(list(range(1, 251)), ids)
        self.assertEqual(3, len([c for c in calls if "/artifacts?" in c]))

    def test_selector_rejects_missing_or_ambiguous_timestamps(self):
        error = SELECTOR_MODULE["SelectionError"]
        with self.assertRaises(error):
            self.select([{"id": 1, "name": "quality-result-a"}])
        with self.assertRaises(error):
            self.select([self.artifact(1, "2026-08-13T12:30:00")])
        with self.assertRaises(error):
            self.select([self.artifact(1, "2026-08-13T12:30:00Z")], started_at=None)

    def test_empty_selection_exits_zero_and_never_downloads_everything(self):
        fetch, _ = self.selector_fetch([self.artifact(1, "2026-08-13T11:00:00Z")])
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "github-output"
            code = SELECTOR_MODULE["main"](
                [
                    "--repository",
                    "CodesWhat/example",
                    "--run-id",
                    "1",
                    "--run-attempt",
                    "2",
                    "--pattern",
                    "quality-result-*",
                    "--github-output",
                    str(output),
                ],
                fetch,
            )
            self.assertEqual(0, code)
            self.assertEqual("artifact_ids=\n", output.read_text())

        workflow = WORKFLOW.read_text()
        self.assertIn("artifact-ids: ${{ steps.select.outputs.artifact_ids }}", workflow)
        self.assertIn("steps.select.outputs.artifact_ids != ''", workflow)
        self.assertNotIn("pattern: ${{ inputs.result_artifact_pattern }}", workflow)

    def test_crash_fixture_fails_even_when_every_target_reports(self):
        result, report, summary = self.aggregate(
            "crash",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
        )

        self.assertNotEqual(0, result.returncode)
        self.assertTrue(report["completeness"]["complete"])
        self.assertEqual("crashed", report["outcome"])
        self.assertIsNone(report["metrics"])
        self.assertIn("tool process exited 2", summary)
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_crash_fixture_uses_a_native_go_crasher_path(self):
        result = json.loads(
            (
                FIXTURES
                / "crash"
                / "quality-result-stats"
                / "target-result.json"
            ).read_text()
        )

        self.assertEqual(
            {
                "path": "internal/docker/testdata/fuzz/FuzzDecodeStats/6f2c1b8d9a4e5c37"
            },
            result["target"]["reproduction"],
        )

    def test_parse_error_fixture_still_emits_an_error_report(self):
        result, report, summary = self.aggregate(
            "parse-error",
            track="mutation",
            tool="gremlins",
            expected=["./internal/config", "./internal/filter"],
        )

        self.assertNotEqual(0, result.returncode)
        self.assertEqual("error", report["outcome"])
        self.assertFalse(report["completeness"]["complete"])
        self.assertIsNone(report["metrics"])
        self.assertTrue(
            any("invalid JSON" in error for error in report["errors"]),
            report["errors"],
        )
        self.assertIn("partial 1/2", summary)
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_non_utf8_target_still_emits_an_error_report(self):
        def corrupt_target(input_dir):
            target = next(input_dir.rglob("target-result.json"))
            target.write_bytes(b"\xff")

        result, report, summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
            input_mutator=corrupt_target,
        )

        self.assertNotEqual(0, result.returncode)
        self.assertEqual("error", report["outcome"])
        self.assertFalse(report["completeness"]["complete"])
        self.assertIsNone(report["metrics"])
        self.assertTrue(
            any("cannot read JSON" in error for error in report["errors"]),
            report["errors"],
        )
        self.assertIn("partial 1/2", summary)
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_utf8_target_load_does_not_depend_on_the_locale_encoding(self):
        fixture = (
            FIXTURES
            / "complete"
            / "quality-result-stats"
            / "target-result.json"
        )
        original_read_text = Path.read_text
        with mock.patch.object(
            Path, "read_text", autospec=True, side_effect=original_read_text
        ) as fixture_read:
            document = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(
            mock.call(fixture, encoding="utf-8"), fixture_read.call_args
        )
        document["target"]["name"] = "internal/docker/FuzzDécodage"

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "target-result.json"
            path.write_bytes(json.dumps(document, ensure_ascii=False).encode("utf-8"))

            def read_with_ascii_default(*, encoding=None, errors=None):
                return path.read_bytes().decode(
                    encoding or "ascii", errors or "strict"
                )

            with mock.patch.object(
                Path, "read_text", side_effect=read_with_ascii_default
            ):
                loaded = QUALITY_REPORT["load_json_file"](path)

        self.assertEqual(
            "internal/docker/FuzzDécodage", loaded["target"]["name"]
        )

    def test_canonical_score_counts_timeout_and_no_coverage(self):
        result, report, summary = self.aggregate(
            "canonical-score",
            track="mutation",
            tool="gremlins",
            expected=["./internal/config", "./internal/filter"],
        )

        self.assertEqual(0, result.returncode, result.stderr)
        metrics = report["metrics"]
        self.assertEqual(70, metrics["killed"])
        self.assertEqual(10, metrics["timeout"])
        self.assertEqual(5, metrics["survived"])
        self.assertEqual(15, metrics["no_coverage"])
        self.assertEqual(80, metrics["detected"])
        self.assertEqual(20, metrics["missed"])
        self.assertEqual(80.0, metrics["canonical_score_pct"])
        self.assertEqual(93.33, metrics["tool_score_pct"])
        self.assertIn("Canonical score: **80.00%**", summary)

    def test_decision_defines_canonical_score_as_a_percentage(self):
        decision = DECISION.read_text()

        self.assertIn(
            "canonical_score_pct = 100 * detected / (detected + missed)",
            decision,
        )

    def test_decision_documents_track_and_tool_pairings(self):
        decision = " ".join(DECISION.read_text().split())

        self.assertIn("`mutation` permits `gremlins` and `stryker`", decision)
        self.assertIn("`fuzz` permits `fast-check` and `go-fuzz`", decision)

    def test_decision_defines_go_fuzz_as_the_native_go_engine(self):
        decision = " ".join(DECISION.read_text().split())

        self.assertIn(
            "`go-fuzz` identifies Go's native `go test -fuzz` engine, not the legacy third-party go-fuzz tool.",
            decision,
        )

    def test_native_score_is_weighted_and_keeps_its_definition(self):
        result, report, summary = self.aggregate(
            "native-score",
            track="mutation",
            tool="stryker",
            expected=["apps-api-ops-1", "apps-api-ops-2"],
        )

        self.assertEqual(0, result.returncode, result.stderr)
        metrics = report["metrics"]
        self.assertEqual(60.0, metrics["canonical_score_pct"])
        self.assertEqual(66.67, metrics["tool_score_pct"])
        self.assertEqual(6, metrics["tool_score_numerator"])
        self.assertEqual(9, metrics["tool_score_denominator"])
        self.assertEqual(
            "detected / mutants with test coverage",
            metrics["tool_score_definition"],
        )
        self.assertIn("Native score: **66.67%**", summary)

    def test_validator_rejects_unknown_report_fields(self):
        result, report, _ = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report["unreviewed"] = True

        validation = self.validate_report(report)

        self.assertNotEqual(0, validation.returncode)
        self.assertIn("unknown field", validation.stderr)

    def test_validator_rejects_missing_start_time_from_a_success_report(self):
        result, report, _ = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report["run"]["started_at"] = None

        validation = self.validate_report(report)

        self.assertNotEqual(0, validation.returncode)
        self.assertIn("started_at", validation.stderr)

    def test_validator_rejects_target_names_beyond_the_schema_limit(self):
        target = json.loads(
            (
                FIXTURES
                / "complete"
                / "quality-result-stats"
                / "target-result.json"
            ).read_text()
        )
        target["target"]["name"] = "x" * 257

        with self.assertRaisesRegex(QUALITY_REPORT["ContractError"], "256"):
            QUALITY_REPORT["validate_target_document"](target)
        with self.assertRaisesRegex(QUALITY_REPORT["ContractError"], "256"):
            QUALITY_REPORT["parse_expected_targets"](
                json.dumps([target["target"]["name"]])
            )

    def test_validator_requires_a_positive_declared_fuzz_budget(self):
        metrics = {
            "declared_budget_seconds": 0,
            "elapsed_seconds": 0,
            "executions": 0,
            "new_interesting_inputs": 0,
        }

        with self.assertRaisesRegex(QUALITY_REPORT["ContractError"], ">= 1"):
            QUALITY_REPORT["validate_fuzz_report_metrics"](metrics, [], "$.metrics")

    def test_passed_fuzz_target_requires_its_full_declared_budget(self):
        target = {
            "name": "internal/auth/FuzzVerifyRequest",
            "outcome": "passed",
            "metrics": {
                "budget_seconds": 300,
                "elapsed_seconds": 299.99,
            },
        }

        with self.assertRaisesRegex(
            QUALITY_REPORT["ContractError"], "completed fuzz budget"
        ):
            QUALITY_REPORT["validate_target"](target, "fuzz", "$.target")

    def test_overflowing_elapsed_seconds_is_a_contract_error(self):
        target = {
            "name": "internal/docker/FuzzDecodeStats",
            "outcome": "passed",
            "metrics": {"budget_seconds": 300, "elapsed_seconds": 10**400},
        }

        with self.assertRaisesRegex(
            QUALITY_REPORT["ContractError"], "elapsed_seconds"
        ):
            QUALITY_REPORT["validate_target"](target, "fuzz", "$.target")

    def test_oversized_integer_json_is_a_contract_error(self):
        original_limit = sys.get_int_max_str_digits()
        self.addCleanup(sys.set_int_max_str_digits, original_limit)
        sys.set_int_max_str_digits(4300)

        with self.assertRaisesRegex(QUALITY_REPORT["ContractError"], "invalid JSON"):
            QUALITY_REPORT["load_json_text"]('{"a":' + "1" * 5000 + "}", "oversized")

    def test_oversized_integer_target_still_emits_an_error_report(self):
        def oversize_target(input_dir):
            target = next(input_dir.rglob("target-result.json"))
            target.write_text('{"a":' + "1" * 5000 + "}", encoding="utf-8")

        result, report, summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
            input_mutator=oversize_target,
            env={**os.environ, "PYTHONINTMAXSTRDIGITS": "4300"},
        )

        self.assertNotEqual(0, result.returncode)
        self.assertEqual("error", report["outcome"])
        self.assertTrue(
            any("invalid JSON" in error for error in report["errors"]),
            report["errors"],
        )
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_schema_requires_seed_and_path_for_fast_check_failures(self):
        definitions = json.loads(SCHEMA.read_text())["$defs"]
        failed = {
            "if": {
                "properties": {"outcome": {"enum": ["failed", "crashed", "flaked"]}},
                "required": ["outcome"],
            },
            "then": {"properties": {"reproduction": {"required": ["seed", "path"]}}},
        }

        def fast_check(properties):
            return {
                "if": {
                    "properties": {"tool": {"const": "fast-check"}},
                    "required": ["tool"],
                },
                "then": {"properties": properties},
            }

        self.assertIn(
            fast_check({"target": failed}), definitions["targetResult"]["allOf"]
        )
        self.assertIn(
            fast_check({"targets": {"items": failed}}),
            definitions["report"]["allOf"],
        )
        self.assertEqual(
            {"seed", "path", "corpus"},
            set(definitions["reproduction"]["properties"]),
        )
        self.assertEqual(1, definitions["reproduction"]["minProperties"])

    def test_fast_check_failures_require_seed_and_path(self):
        def target(reproduction):
            return {
                "name": "src/fuzz/decode",
                "outcome": "failed",
                "metrics": None,
                "diagnostic": "property failed",
                "reproduction": reproduction,
            }

        for reproduction in ({"path": "[0]"}, {"seed": "42"}):
            with self.subTest(reproduction=reproduction):
                with self.assertRaisesRegex(
                    QUALITY_REPORT["ContractError"],
                    r"\$\.target\.reproduction: fast-check failures require seed and path",
                ):
                    QUALITY_REPORT["validate_target"](
                        target(reproduction), "fuzz", "$.target", "fast-check"
                    )

        QUALITY_REPORT["validate_target"](
            target({"seed": "42", "path": "[0]"}), "fuzz", "$.target", "fast-check"
        )
        QUALITY_REPORT["validate_target"](
            target({"corpus": "corpus/crash-1"}), "fuzz", "$.target", "go-fuzz"
        )

    def test_validator_requires_time_and_offset_in_timestamps(self):
        for timestamp in ("2026-08-14", "2026-08-14T15:00:00"):
            with self.subTest(timestamp=timestamp):
                with self.assertRaisesRegex(
                    QUALITY_REPORT["ContractError"], "RFC 3339"
                ):
                    QUALITY_REPORT["require_timestamp"](timestamp, "$.run.started_at")

    def test_invalid_json_contract_error_retains_its_cause(self):
        with self.assertRaises(QUALITY_REPORT["ContractError"]) as raised:
            QUALITY_REPORT["load_json_text"]("{", "target-result.json")

        self.assertIsInstance(raised.exception.__cause__, json.JSONDecodeError)

    def test_invalid_timestamp_contract_error_retains_its_cause(self):
        with self.assertRaises(QUALITY_REPORT["ContractError"]) as raised:
            QUALITY_REPORT["require_timestamp"]("2026-08-14", "$.run.started_at")

        self.assertIsInstance(raised.exception.__cause__, ValueError)

    def test_json_parser_rejects_duplicate_fields_and_non_finite_numbers(self):
        cases = (
            ('{"value": 1, "value": 2}', "duplicate JSON field"),
            ('{"value": NaN}', "non-finite JSON number"),
            ('{"value": Infinity}', "non-finite JSON number"),
        )

        for document, message in cases:
            with self.subTest(document=document):
                with self.assertRaisesRegex(QUALITY_REPORT["ContractError"], message):
                    QUALITY_REPORT["load_json_text"](document, "target-result.json")

    def test_mutation_aggregate_rejects_mixed_native_score_definitions(self):
        targets = []
        for definition in ("detected / covered", "killed / lived"):
            targets.append(
                {
                    "metrics": {
                        "killed": 1,
                        "timeout": 0,
                        "survived": 0,
                        "no_coverage": 0,
                        "invalid": 0,
                        "ignored": 0,
                        "tool_score_numerator": 1,
                        "tool_score_denominator": 1,
                        "tool_score_pct": 100.0,
                        "tool_score_definition": definition,
                    }
                }
            )

        with self.assertRaisesRegex(
            QUALITY_REPORT["ContractError"],
            "inconsistent native score definitions",
        ):
            QUALITY_REPORT["aggregate_mutation_metrics"](targets)

    def test_target_collection_rejects_unexpected_and_duplicate_names(self):
        document = json.loads(
            (
                FIXTURES
                / "complete"
                / "quality-result-stats"
                / "target-result.json"
            ).read_text()
        )
        target_name = document["target"]["name"]

        with tempfile.TemporaryDirectory() as temp_dir:
            input_dir = Path(temp_dir)
            (input_dir / "unexpected").mkdir()
            (input_dir / "unexpected" / "target-result.json").write_text(
                json.dumps(document)
            )
            targets, errors = QUALITY_REPORT["collect_targets"](
                input_dir, ["expected-target"], "fuzz", "go-fuzz"
            )
            self.assertEqual([], targets)
            self.assertTrue(any("unexpected target" in error for error in errors))

        with tempfile.TemporaryDirectory() as temp_dir:
            input_dir = Path(temp_dir)
            for directory in ("first", "second"):
                path = input_dir / directory
                path.mkdir()
                (path / "target-result.json").write_text(json.dumps(document))
            targets, errors = QUALITY_REPORT["collect_targets"](
                input_dir, [target_name], "fuzz", "go-fuzz"
            )
            self.assertEqual([target_name], [target["name"] for target in targets])
            self.assertTrue(any("duplicate target" in error for error in errors))

    def test_failed_download_is_never_aggregated(self):
        workflow = WORKFLOW.read_text()
        step = workflow.split("- name: Validate and aggregate target results", 1)[1]
        step = step.split("- name:", 1)[0]
        match = re.search(
            r"(?m)^          RESULT_INPUT_DIR: \$\{\{ steps\.download\.outcome == 'success'"
            r" && '([^']+)' \|\| '([^']+)' \}\}$",
            step,
        )
        self.assertIsNotNone(match, "the input directory does not depend on the download")
        downloaded, unavailable = match.groups()
        self.assertEqual("quality-result-artifacts", downloaded)
        self.assertIn("          path: {0}\n".format(downloaded), workflow)
        self.assertNotEqual(downloaded, unavailable)
        # Nothing else in the workflow names it, so nothing creates it.
        self.assertEqual(1, workflow.count(unavailable))
        self.assertIn('--input-dir "$RESULT_INPUT_DIR"', step)
        upload = workflow.split("- name: Upload normalized quality report", 1)[1]
        self.assertIn("if: always()\n", upload)

    def test_missing_input_directory_still_writes_an_error_report(self):
        expected = [
            "internal/auth/FuzzVerifyRequest",
            "internal/docker/FuzzDecodeStats",
        ]
        result, report, _summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=expected,
            input_mutator=shutil.rmtree,
        )

        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual(
            {"expected": 2, "reported": 0, "complete": False}, report["completeness"]
        )
        self.assertEqual("error", report["outcome"])
        self.assertEqual([], report["targets"])
        for name in expected:
            self.assertIn("missing target: {0}".format(name), report["errors"])
        self.assertEqual(0, self.validate_report(report).returncode)

    def test_validator_rejects_counts_no_aggregate_run_can_produce(self):
        _result, report, _summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=[
                "internal/auth/FuzzVerifyRequest",
                "internal/docker/FuzzDecodeStats",
            ],
        )

        def broken(expected, targets, errors):
            document = dict(report)
            document["targets"] = targets
            document["errors"] = errors
            document["completeness"] = {
                "expected": expected,
                "reported": len(targets),
                "complete": False,
            }
            document["outcome"] = "error" if errors else "passed"
            document["metrics"] = None
            return document

        both = report["targets"]
        for label, document, diagnostic in (
            ("nothing reported", broken(2, [], []), "$.errors"),
            ("short without errors", broken(2, both[:1], []), "$.errors"),
            ("over without errors", broken(1, both, []), "$.completeness.reported"),
            ("over with errors", broken(1, both, ["x"]), "$.completeness.reported"),
        ):
            with self.subTest(label=label):
                result = self.validate_report(document)
                self.assertEqual(2, result.returncode, result.stdout + result.stderr)
                self.assertIn(diagnostic, result.stderr)

    def test_schema_is_versioned_and_fail_closed(self):
        with SCHEMA.open() as schema_file:
            schema = json.load(schema_file)

        self.assertEqual(
            "https://json-schema.org/draft/2020-12/schema",
            schema["$schema"],
        )
        self.assertEqual(
            "https://codeswhat.com/schemas/quality-report/v1/schema.json",
            schema["$id"],
        )
        self.assertEqual("quality-report/v1", schema["$defs"]["version"]["const"])
        self.assertNotIn("additionalProperties", schema)
        self.assertTrue(self.all_objects_are_closed(schema))

    def test_schema_encodes_python_target_and_track_guards(self):
        schema = json.loads(SCHEMA.read_text())
        definitions = schema["$defs"]

        self.assertEqual(
            [
                {
                    "if": {
                        "properties": {"outcome": {"const": "passed"}},
                        "required": ["outcome"],
                    },
                    "then": {
                        "properties": {"metrics": {"not": {"type": "null"}}},
                        "not": {
                            "anyOf": [
                                {"required": ["diagnostic"]},
                                {"required": ["reproduction"]},
                            ]
                        },
                    },
                    "else": {"required": ["diagnostic"]},
                }
            ],
            definitions["target"]["allOf"],
        )
        self.assertEqual(
            {"gremlins", "stryker"},
            set(
                definitions["targetResult"]["allOf"][0]["then"]["properties"][
                    "tool"
                ]["enum"]
            ),
        )
        self.assertEqual(
            {"fast-check", "go-fuzz"},
            set(
                definitions["targetResult"]["allOf"][0]["else"]["properties"][
                    "tool"
                ]["enum"]
            ),
        )
        self.assertEqual(
            "#/$defs/mutationTargetMetrics",
            definitions["mutationTarget"]["allOf"][1]["properties"]["metrics"][
                "oneOf"
            ][0]["$ref"],
        )
        self.assertEqual(
            "#/$defs/fuzzTargetMetrics",
            definitions["fuzzTarget"]["allOf"][1]["properties"]["metrics"][
                "oneOf"
            ][0]["$ref"],
        )
        self.assertEqual(
            ["reproduction"],
            definitions["fuzzTarget"]["allOf"][2]["then"]["required"],
        )
        self.assertEqual(
            "#/$defs/mutationTarget",
            definitions["report"]["allOf"][0]["then"]["properties"]["targets"][
                "items"
            ]["$ref"],
        )
        self.assertEqual(
            "#/$defs/fuzzTarget",
            definitions["report"]["allOf"][0]["else"]["properties"]["targets"][
                "items"
            ]["$ref"],
        )
        self.assertEqual(
            "#/$defs/mutationReportMetrics",
            definitions["report"]["allOf"][0]["then"]["properties"]["metrics"][
                "oneOf"
            ][0]["$ref"],
        )
        self.assertEqual(
            "#/$defs/fuzzReportMetrics",
            definitions["report"]["allOf"][0]["else"]["properties"]["metrics"][
                "oneOf"
            ][0]["$ref"],
        )
        self.assertTrue(definitions["report"]["properties"]["targets"]["uniqueItems"])

    def test_decision_names_python_as_the_cross_field_semantic_authority(self):
        decision = " ".join(DECISION.read_text().split())

        self.assertIn(
            "The Python validator is authoritative for cross-field semantics that JSON Schema cannot express, including unique and sorted target names, recomputed completeness, outcomes, and aggregate metrics.",
            decision,
        )

    def test_reusable_workflow_matches_the_public_contract(self):
        workflow = WORKFLOW.read_text()

        self.assertIn("  workflow_call:", workflow)
        for input_name in (
            "track",
            "tool",
            "policy",
            "expected_targets",
            "result_artifact_pattern",
            "report_name",
            "retention_days",
            "fail_on_incomplete",
        ):
            self.assertIn(f"      {input_name}:\n", workflow)
        for output_name in (
            "report_artifact_name",
            "completeness",
            "expected_targets",
            "reported_targets",
            "outcome",
            "canonical_score_pct",
        ):
            self.assertIn(f"      {output_name}:\n", workflow)

        self.assertIn("        default: quality-result-*", workflow)
        self.assertIn("        default: 90", workflow)
        self.assertIn("        default: true", workflow)
        self.assertIn("    if: always()", workflow)
        self.assertIn(
            "repository: ${{ fromJSON(toJSON(job)).workflow_repository }}", workflow
        )
        self.assertIn("ref: ${{ fromJSON(toJSON(job)).workflow_sha }}", workflow)
        self.assertIn(
            "name: quality-report-${{ inputs.track }}-${{ github.run_id }}-${{ github.run_attempt }}",
            workflow,
        )
        self.assertIn("retention-days: ${{ inputs.retention_days }}", workflow)
        self.assertIn("if: always()", workflow)

        actions = [
            line.split("uses: ", 1)[1].split()[0]
            for line in workflow.splitlines()
            if "uses: " in line
        ]
        self.assertTrue(actions)
        for action in actions:
            self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$")
        for forbidden in ("git add", "git commit", "git push", "badges/"):
            self.assertNotIn(forbidden, workflow)

    def test_public_decision_records_fail_closed_and_no_source_badges(self):
        decision = DECISION.read_text()

        for expected in (
            "quality-report/v1",
            "target-result.json",
            "if: always()",
            "quality-report-<track>-<run_id>-<attempt>",
            "90 days by default",
            "`retention_days`",
            "partial N/M",
            "Do not commit badge JSON to `main`",
            "Native percentages are not comparable",
        ):
            self.assertIn(expected, decision)
        self.assertNotIn("minimum retention", decision)

    def test_standards_validation_runs_this_contract(self):
        workflow = (ROOT / ".github/workflows/standards-validation.yml").read_text()
        self.assertEqual(
            1,
            workflow.count("python3 .github/tests/quality_report_contract_test.py"),
        )

    def test_unhashable_or_non_string_kind_is_a_contract_error(self):
        error = QUALITY_REPORT["ContractError"]
        for kind in ([], {}, [1], {"a": 1}, 1, 1.5, None, True):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(error, r"\$\.kind: expected one of"):
                    QUALITY_REPORT["validate_document"]({"kind": kind})

    def test_malformed_url_is_a_contract_error(self):
        error = QUALITY_REPORT["ContractError"]
        for value in ("https://[", "https://[::1", "https://a]b/", "https://[x]/"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(error, r"run\.url"):
                    QUALITY_REPORT["require_url"](value, "$.run.url")
        QUALITY_REPORT["require_url"]("https://github.com/a/b", "$.run.url")

    def test_deeply_nested_json_is_a_contract_error_with_the_cause_kept(self):
        error = QUALITY_REPORT["ContractError"]
        # How deep json can go depends on the interpreter's stack, so force it.
        with mock.patch("json.loads", side_effect=RecursionError("too deep")):
            with self.assertRaisesRegex(error, "nested too deeply") as caught:
                QUALITY_REPORT["load_json_text"]("[]", "doc.json")
        self.assertIn("doc.json", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, RecursionError)
        with self.assertRaises(error):
            QUALITY_REPORT["parse_expected_targets"]("[" * 100000)

    def test_validate_cli_exits_2_without_a_traceback_on_hostile_json(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            for name, text in (
                ("deep.json", "[" * 100000),
                ("kind.json", '{"kind": []}'),
            ):
                path = Path(temp_dir) / name
                path.write_text(text)
                with self.subTest(name=name):
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), "validate", str(path)],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(2, result.returncode, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertIn("quality-report:", result.stderr)

    def test_deep_nesting_is_a_contract_error_whatever_the_stack_size(self):
        # json.loads raises RecursionError once the stack is exhausted, and how
        # deep that is depends on the interpreter, so force it.
        error = QUALITY_REPORT["ContractError"]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "target-result.json"
            path.write_text("{}")
            with mock.patch("json.loads", side_effect=RecursionError("deep")):
                with self.assertRaisesRegex(error, "nested too deeply") as caught:
                    QUALITY_REPORT["load_json_file"](path)
                targets, errors = QUALITY_REPORT["collect_targets"](
                    Path(temp_dir), ["a"], "fuzz", "go-fuzz"
                )
        self.assertIsInstance(caught.exception.__cause__, RecursionError)
        self.assertEqual([], targets)
        self.assertTrue(any("nested too deeply" in item for item in errors))

    def test_aggregate_records_malformed_artifacts_beside_a_valid_one(self):
        # The `kind: []` file aggregated fine before the unhashable-kind fix
        # (validate_target_document compares with !=); it is kept as a
        # malformed-neighbour case. The nesting fix is guarded by the
        # in-process test above.
        valid = (
            FIXTURES / "complete" / "quality-result-stats" / "target-result.json"
        ).read_text()

        def mutate(input_dir):
            shutil.rmtree(input_dir)
            for name, text in (
                ("quality-result-deep", "[" * 100000),
                (
                    "quality-result-kind",
                    valid.replace('"kind": "target-result"', '"kind": []'),
                ),
                ("quality-result-stats", valid),
            ):
                (input_dir / name).mkdir(parents=True)
                (input_dir / name / "target-result.json").write_text(text)

        result, report, summary = self.aggregate(
            "complete",
            track="fuzz",
            tool="go-fuzz",
            expected=["internal/docker/FuzzDecodeStats"],
            input_mutator=mutate,
        )

        self.assertEqual(1, result.returncode, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(report["completeness"]["complete"])
        self.assertEqual(1, report["completeness"]["reported"])
        self.assertEqual("error", report["outcome"])
        self.assertTrue(
            any(
                "quality-result-deep" in e and "invalid JSON" in e
                for e in report["errors"]
            )
        )
        self.assertTrue(any("quality-result-kind" in e and ".kind:" in e for e in report["errors"]))
        self.assertIn("## Contract errors", summary)

    def target_text(self, fixture, name):
        return (FIXTURES / fixture / name / "target-result.json").read_text()

    def aggregate_texts(self, texts, track, tool, expected):
        """Aggregate target-result texts, each in its own artifact directory."""

        def mutate(input_dir):
            shutil.rmtree(input_dir)
            for index, text in enumerate(texts):
                folder = input_dir / "quality-result-{0}".format(index)
                folder.mkdir(parents=True)
                (folder / "target-result.json").write_text(text, encoding="utf-8")

        result, report, summary = self.aggregate(
            "complete", track=track, tool=tool, expected=expected, input_mutator=mutate
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual(0, self.validate_report(report).returncode)
        self.assertIn("# Fixture quality report", summary)
        self.assertIn("## Targets", summary)
        return report, summary

    def mutation_target(self, name, **metrics):
        document = json.loads(self.target_text("native-score", "quality-result-ops-1"))
        document["target"]["name"] = name
        document["target"]["metrics"].update(metrics)
        return document

    def test_oversized_counts_are_contract_errors_not_decimal_errors(self):
        error = QUALITY_REPORT["ContractError"]
        for count in (10**26, 10**30, 2**53):
            document = self.mutation_target(
                "a",
                tool_score_numerator=count,
                tool_score_denominator=1,
                tool_score_pct=100,
            )
            with self.subTest(count=count):
                with self.assertRaises(error):
                    QUALITY_REPORT["validate_target_document"](document)
        document = self.mutation_target("a", tool_score_numerator=2**53 - 1)
        document["target"]["metrics"].update(
            tool_score_denominator=2**53 - 1, tool_score_pct=100.0
        )
        QUALITY_REPORT["validate_target_document"](document)

    def test_aggregate_records_a_sum_past_the_integer_bound(self):
        big = 2**53 - 1
        texts = [
            json.dumps(
                self.mutation_target(
                    name,
                    killed=big,
                    timeout=0,
                    survived=0,
                    no_coverage=0,
                    tool_score_numerator=big,
                    tool_score_denominator=big,
                    tool_score_pct=100.0,
                )
            )
            for name in ("a", "b", "c")
        ]
        report, _summary = self.aggregate_texts(
            texts, "mutation", "stryker", ["a", "b", "c"]
        )

        self.assertFalse(report["completeness"]["complete"])
        self.assertEqual("error", report["outcome"])
        self.assertIsNone(report["metrics"])
        self.assertTrue(any("exceed" in item for item in report["errors"]))

    def test_aggregate_records_an_oversized_count_in_one_artifact(self):
        text = json.dumps(
            self.mutation_target(
                "a", tool_score_numerator=10**26, tool_score_denominator=1,
                tool_score_pct=100,
            )
        )
        report, _summary = self.aggregate_texts([text], "mutation", "stryker", ["a"])

        self.assertEqual(0, report["completeness"]["reported"])
        self.assertTrue(any("integer" in item for item in report["errors"]))

    def test_a_class_holding_one_astral_character_matches_by_utf16_unit(self):
        # Expected values are minimatch 10.2.6's. JavaScript sees two code
        # units in the class, so it isn't the one-character class that
        # minimatch turns into a literal.
        for pattern, name, expected in (
            ("[\U0001f600]x1x", "\U0001f600x1x", False),
            ("a[\U0001f600]", "a\U0001f600", False),
            ("[\\\U0001f600]x", "\U0001f600x", False),
            ("[\U0001f600][\U0001f600]", "\U0001f600", True),
            ("[\U0001f600]*", "\U0001f600x", True),
            ("\U0001f600x", "\U0001f600x", True),
            ("[\xe9]x", "\xe9x", True),
        ):
            with self.subTest(pattern=pattern, name=name):
                self.assertIs(expected, SELECTOR_MODULE["matches"](name, pattern))

    def test_a_posix_class_pattern_still_reads_ranges_by_utf16_unit(self):
        # Expected values are minimatch 10.2.6's. The posix class turns on the
        # u flag, but minimatch has already split the pattern into code units.
        for pattern, name, expected in (
            ("[![:alpha:]]*[^\U0001f601-!]", "\U0001f601\xe9", True),
            ("[[:alpha:]!][^\U0001d11e-!]", "!\xe9", True),
            ("[[:alpha:]\U0001f600]x", "\U0001f600x", True),
        ):
            with self.subTest(pattern=pattern, name=name):
                self.assertIs(expected, SELECTOR_MODULE["matches"](name, pattern))

    def test_lone_surrogates_are_rejected_and_never_crash_the_outputs(self):
        error = QUALITY_REPORT["ContractError"]
        for text in ("bad \ud800 x", "\udfff", "a\udc00"):
            document = json.loads(
                self.target_text("crash", "quality-result-stats")
            )
            document["target"]["diagnostic"] = text
            with self.subTest(text=text):
                with self.assertRaises(error):
                    QUALITY_REPORT["validate_target_document"](document)
        with self.assertRaises(error):
            QUALITY_REPORT["parse_expected_targets"]('["bad \\ud800 x"]')
        with self.assertRaises(error):
            QUALITY_REPORT["load_json_text"]('{"\\ud800": 1, "\\ud800": 2}', "src \ud800")

    def test_aggregate_survives_lone_surrogates_in_every_position(self):
        crash = self.target_text("crash", "quality-result-stats")
        valid = self.target_text("complete", "quality-result-stats")
        cases = {
            "diagnostic": crash.replace("tool process exited 2", "bad \\ud800 x"),
            "name": valid.replace("FuzzDecodeStats", "Fuzz\\udfffX"),
            "unknown key": valid.replace(
                '"kind": "target-result"', '"kind": "target-result", "\\ud800": 1'
            ),
            "metrics key": valid.replace('"budget_seconds"', '"\\udc00"'),
            "duplicate key": valid.replace(
                '"kind": "target-result"',
                '"\\ud800": 1, "\\ud800": 2, "kind": "target-result"',
            ),
        }
        for label, text in cases.items():
            with self.subTest(label=label):
                report, summary = self.aggregate_texts(
                    [text, valid], "fuzz", "go-fuzz", ["internal/docker/FuzzDecodeStats"]
                )
                self.assertFalse(report["completeness"]["complete"])
                summary.encode("utf-8")
                json.dumps(report, ensure_ascii=False).encode("utf-8")

    def test_aggregate_records_fuzz_elapsed_sums_that_overflow(self):
        texts = []
        for name in ("a", "b"):
            document = json.loads(self.target_text("complete", "quality-result-stats"))
            document["target"]["name"] = name
            document["target"]["metrics"]["elapsed_seconds"] = 1e308
            texts.append(json.dumps(document))
        report, _summary = self.aggregate_texts(texts, "fuzz", "go-fuzz", ["a", "b"])

        self.assertFalse(report["completeness"]["complete"])
        self.assertIsNone(report["metrics"])
        self.assertTrue(any("exceed" in item for item in report["errors"]))

    def test_aggregate_survives_a_surrogate_in_the_expected_targets(self):
        valid = self.target_text("complete", "quality-result-stats")
        report, summary = self.aggregate_texts(
            [valid], "fuzz", "go-fuzz", ["bad \ud800 x"]
        )

        self.assertFalse(report["completeness"]["complete"])
        self.assertTrue(any("expected_targets" in item for item in report["errors"]))
        summary.encode("utf-8")

    def string_schema_nodes(self, value, path):
        if isinstance(value, dict):
            kind = value.get("type")
            if kind == "string" or (isinstance(kind, list) and "string" in kind):
                yield path, value
            for key, item in value.items():
                yield from self.string_schema_nodes(item, path + (key,))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from self.string_schema_nodes(item, path + (str(index),))

    def schema_accepts(self, node, value):
        if not node.get("minLength", 0) <= len(value) <= node.get("maxLength", len(value)):
            return False
        if "pattern" in node and re.search(node["pattern"], value) is None:
            return False
        return "not" not in node or re.search(node["not"]["pattern"], value) is None

    def test_schema_and_validator_agree_that_free_text_is_one_line(self):
        schema = json.loads(SCHEMA.read_text())
        nodes = {}
        for path, node in self.string_schema_nodes(schema["$defs"], ()):
            nodes["/".join(part for part in path if part != "properties")] = node

        _result, mutation, _summary = self.aggregate(
            "native-score",
            track="mutation",
            tool="stryker",
            expected=["apps-api-ops-1", "apps-api-ops-2"],
        )
        crash = json.loads(self.target_text("crash", "quality-result-stats"))

        def in_report(*keys):
            def build(value):
                document = json.loads(json.dumps(mutation))
                parent = document
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = value
                return document

            return build

        def in_target(*keys):
            def build(value):
                document = json.loads(json.dumps(crash))
                parent = document["target"]
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = value
                return document

            return build

        def in_reproduction(field):
            def build(value):
                document = json.loads(json.dumps(crash))
                document["target"]["reproduction"] = {field: value}
                return document

            return build

        def in_target_definition(value):
            return self.mutation_target("a", tool_score_definition=value)

        fields = {
            "reproduction/seed": in_reproduction("seed"),
            "reproduction/path": in_reproduction("path"),
            "reproduction/corpus": in_reproduction("corpus"),
            "mutationTargetMetrics/tool_score_definition": in_target_definition,
            "target/name": in_target("name"),
            "target/diagnostic": in_target("diagnostic"),
            "mutationReportMetrics/tool_score_definition": in_report(
                "metrics", "tool_score_definition"
            ),
            "run/id": in_report("run", "id"),
            "run/event": in_report("run", "event"),
            "report/repository": in_report("repository"),
            "report/ref": in_report("ref"),
            "report/report_name": in_report("report_name"),
        }

        unconstrained = {
            name
            for name, node in nodes.items()
            if name not in fields and not {"pattern", "enum", "const", "format"} & set(node)
        }
        # errors can quote untrusted field names, so Python takes any text there
        self.assertEqual({"report/errors/items"}, unconstrained)
        ordinary = mutation["metrics"]["tool_score_definition"]
        for name, build in fields.items():
            node = nodes[name]
            with self.subTest(field=name, value=ordinary):
                self.assertTrue(self.schema_accepts(node, ordinary))
                QUALITY_REPORT["validate_document"](build(ordinary))
            for value in ("x\n", "\nx", "a\nb", "x\r", "a\rb"):
                with self.subTest(field=name, value=value):
                    self.assertFalse(self.schema_accepts(node, value))
                    with self.assertRaisesRegex(
                        QUALITY_REPORT["ContractError"],
                        name.rsplit("/", 1)[1] + ": expected non-empty single-line",
                    ):
                        QUALITY_REPORT["validate_document"](build(value))
            # "pattern": "^...$" lets a final LF through Python's regex engine
            with self.subTest(field=name, form="not"):
                self.assertEqual({"pattern": "[\\r\\n]"}, node.get("not"))
                self.assertNotIn("pattern", node)

    def test_schema_rejects_a_trailing_newline_in_formatted_fields(self):
        definitions = json.loads(SCHEMA.read_text())["$defs"]
        run = definitions["run"]["properties"]
        single_line = {"type": "string", "pattern": "[\\r\\n]"}
        for name, node in (
            ("sha", definitions["report"]["properties"]["sha"]),
            ("url", run["url"]),
            ("started_at", run["started_at"]),
        ):
            with self.subTest(field=name):
                # started_at may be null, which "not" without a type would reject
                self.assertEqual(single_line, node.get("not"))

    def unscored_target(self, name, numerator, denominator, pct):
        return self.mutation_target(
            name,
            tool_score_numerator=numerator,
            tool_score_denominator=denominator,
            tool_score_pct=pct,
        )

    def test_native_numerator_cannot_exceed_its_denominator(self):
        error = QUALITY_REPORT["ContractError"]
        expected = (
            r"\$\.target\.metrics\.tool_score_numerator: "
            r"expected at most tool_score_denominator"
        )
        # 100001 / 100000 rounds to 100.00, so the percentage check passes it
        for numerator, denominator, pct in ((50, 0, None), (100001, 100000, 100.0)):
            with self.subTest(numerator=numerator, denominator=denominator):
                with self.assertRaisesRegex(error, expected):
                    QUALITY_REPORT["validate_target_document"](
                        self.unscored_target("a", numerator, denominator, pct)
                    )
        QUALITY_REPORT["validate_target_document"](
            self.unscored_target("a", 0, 0, None)
        )

    def test_aggregate_records_a_numerator_past_its_denominator(self):
        valid = json.dumps(self.mutation_target("b"))
        for numerator, denominator, pct in ((50, 0, None), (100001, 100000, 100.0)):
            bad = json.dumps(
                self.unscored_target("a", numerator, denominator, pct)
            )
            for texts, expected in (([bad], ["a"]), ([bad, valid], ["a", "b"])):
                with self.subTest(numerator=numerator, targets=expected):
                    report, summary = self.aggregate_texts(
                        texts, "mutation", "stryker", expected
                    )

                    self.assertEqual("error", report["outcome"])
                    self.assertIsNone(report["metrics"])
                    self.assertTrue(
                        any(
                            item.startswith("quality-result-0/")
                            and "tool_score_numerator: expected at most" in item
                            for item in report["errors"]
                        ),
                        report["errors"],
                    )
                    self.assertIn("## Contract errors", summary)

    def test_a_definite_failure_outranks_a_flake(self):
        derive = QUALITY_REPORT["derive_outcome"]

        self.assertEqual(
            "failed", derive([{"outcome": "flaked"}, {"outcome": "failed"}], [])
        )
        self.assertEqual(
            ("error", "crashed", "cancelled", "failed", "flaked"),
            QUALITY_REPORT["OUTCOME_PRIORITY"],
        )

    def test_summary_says_when_no_mutant_was_scored(self):
        document = self.mutation_target(
            "a",
            killed=0,
            timeout=0,
            survived=0,
            no_coverage=0,
            tool_score_numerator=0,
            tool_score_denominator=0,
            tool_score_pct=None,
        )

        def mutate(input_dir):
            shutil.rmtree(input_dir)
            (input_dir / "quality-result-a").mkdir(parents=True)
            (input_dir / "quality-result-a" / "target-result.json").write_text(
                json.dumps(document)
            )

        result, report, summary = self.aggregate(
            "native-score",
            track="mutation",
            tool="stryker",
            expected=["a"],
            input_mutator=mutate,
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIsNone(report["metrics"]["canonical_score_pct"])
        self.assertIn("\n- Canonical score: n/a (no scored mutants)\n", summary)
        self.assertNotIn("Native score", summary)

    def summary_for(self, diagnostic="x", errors=(), name="a", definition=None):
        metrics = None
        if definition is not None:
            metrics = {
                "canonical_score_pct": 50.0,
                "tool_score_pct": 50.0,
                "tool_score_definition": definition,
            }
        return QUALITY_REPORT["build_summary"](
            {
                "report_name": "Report",
                "track": "mutation",
                "tool": "stryker",
                "policy": "advisory",
                "completeness": {"expected": 1, "reported": 1, "complete": True},
                "outcome": "failed",
                "metrics": metrics,
                "targets": [
                    {"name": name, "outcome": "failed", "diagnostic": diagnostic}
                ],
                "errors": list(errors),
            }
        )

    def test_summary_keeps_untrusted_text_in_code_spans(self):
        for text, span in (
            ("got <nil>", "`got <nil>`"),
            ("*T and *T", "`*T and *T`"),
            ("use `x` here", "``use `x` here``"),
            ("a ``` b", "````a ``` b````"),
            ("ends with `tick`", "`` ends with `tick` ``"),
            ("`starts", "`` `starts ``"),
            (" both ", "`  both  `"),
            (" lead", "` lead`"),
        ):
            with self.subTest(text=text):
                self.assertIn(
                    "\n- `a`: failed: {0}\n".format(span),
                    self.summary_for(diagnostic=text),
                )

    def test_summary_code_spans_names_errors_and_definitions(self):
        summary = self.summary_for(
            name="internal/<x>/`y`",
            errors=["$: unknown field(s): <nil>", "$: unknown field(s): a\n\n## b"],
            definition="killed / <covered>",
        )

        self.assertIn("\n- `` internal/<x>/`y` ``: failed: `x`\n", summary)
        self.assertIn("\n- `$: unknown field(s): <nil>`\n", summary)
        self.assertIn("\n- `$: unknown field(s): a ## b`\n", summary)
        self.assertIn(
            "\n- Native score: **50.00%** (`killed / <covered>`)\n", summary
        )
        self.assertTrue(summary.startswith("# Report\n"))

    def aggregate(
        self,
        fixture,
        *,
        track,
        tool,
        expected,
        input_mutator=None,
        env=None,
        fail_on_incomplete="true",
    ):
        self.assertTrue(SCRIPT.is_file(), f"missing aggregator: {SCRIPT}")
        with tempfile.TemporaryDirectory() as temp_dir:
            input_dir = Path(temp_dir) / "input"
            shutil.copytree(FIXTURES / fixture, input_dir)
            if input_mutator is not None:
                input_mutator(input_dir)
            for invalid_fixture in input_dir.rglob("target-result.invalid"):
                invalid_fixture.rename(invalid_fixture.with_name("target-result.json"))
            output_dir = Path(temp_dir) / "output"
            github_output = Path(temp_dir) / "github-output"
            summary_path = Path(temp_dir) / "step-summary"
            command = [
                sys.executable,
                str(SCRIPT),
                "aggregate",
                "--input-dir",
                str(input_dir),
                "--output-dir",
                str(output_dir),
                "--repository",
                "CodesWhat/example",
                "--ref",
                "refs/heads/dev/example",
                "--sha",
                SHA,
                "--run-id",
                "1234567890",
                "--run-attempt",
                "2",
                "--event",
                "workflow_dispatch",
                "--run-url",
                "https://github.com/CodesWhat/example/actions/runs/1234567890",
                "--started-at",
                "2026-08-13T12:34:56Z",
                "--track",
                track,
                "--tool",
                tool,
                "--policy",
                "advisory",
                "--expected-targets",
                json.dumps(expected),
                "--report-name",
                "Fixture quality report",
                "--fail-on-incomplete",
                fail_on_incomplete,
                "--github-output",
                str(github_output),
                "--github-step-summary",
                str(summary_path),
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=30, env=env
            )
            report_path = output_dir / "report.json"
            summary_file = output_dir / "summary.md"
            self.assertTrue(report_path.is_file(), result.stderr)
            self.assertTrue(summary_file.is_file(), result.stderr)
            report = json.loads(report_path.read_text())
            summary = summary_file.read_text()
            self.assertTrue(github_output.is_file(), result.stderr)
            self.assertTrue(summary_path.is_file(), result.stderr)
            github_outputs = dict(
                line.split("=", 1) for line in github_output.read_text().splitlines()
            )
            canonical_score = ""
            if (
                report["track"] == "mutation"
                and report["metrics"] is not None
                and report["metrics"]["canonical_score_pct"] is not None
            ):
                canonical_score = "{0:.2f}".format(
                    report["metrics"]["canonical_score_pct"]
                )
            self.assertEqual(
                {
                    "report_artifact_name": "quality-report-{0}-1234567890-2".format(
                        track
                    ),
                    "completeness": str(report["completeness"]["complete"]).lower(),
                    "expected_targets": str(report["completeness"]["expected"]),
                    "reported_targets": str(report["completeness"]["reported"]),
                    "outcome": report["outcome"],
                    "canonical_score_pct": canonical_score,
                },
                github_outputs,
            )
            self.assertEqual(summary, summary_path.read_text())
            return result, report, summary

    def validate_report(self, report):
        with tempfile.TemporaryDirectory() as temp_dir:
            report_path = Path(temp_dir) / "report.json"
            report_path.write_text(json.dumps(report))
            return subprocess.run(
                [sys.executable, str(SCRIPT), "validate", str(report_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )

    def all_objects_are_closed(self, value):
        if isinstance(value, dict):
            if (
                value.get("type") == "object"
                and value.get("additionalProperties") is not False
            ):
                return False
            return all(self.all_objects_are_closed(item) for item in value.values())
        if isinstance(value, list):
            return all(self.all_objects_are_closed(item) for item in value)
        return True


if __name__ == "__main__":
    unittest.main()
