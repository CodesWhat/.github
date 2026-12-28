import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
FUZZ = ROOT / "fuzz"
WORKFLOW = ROOT / ".github" / "workflows" / "quality-fuzz.yml"
AGGREGATE = ROOT / ".github" / "workflows" / "quality-report-aggregate.yml"
SHA_USES = re.compile(r"(?m)^\s+uses: ([^@\s]+)@([0-9a-f]{40}) # v\S+$")
SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"

sys.path.insert(0, str(FUZZ))
import harness  # noqa: E402

harness.add_module_paths()
import quality_report  # noqa: E402
import select_artifacts  # noqa: E402
import differential_minimatch  # noqa: E402


def load_yaml(path):
    out = subprocess.check_output(
        ["ruby", "-ryaml", "-rjson", "-e",
         "puts JSON.generate(YAML.safe_load(File.read(ARGV[0]), aliases: true))",
         "--", str(path)],
        text=True,
    )
    return json.loads(out)


def aggregate_description():
    document = load_yaml(AGGREGATE)
    triggers = document.get("on") or document.get("true")
    return triggers["workflow_call"]["inputs"]["result_artifact_pattern"]["description"]


class QualityFuzzContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.doc = load_yaml(WORKFLOW)
        cls.jobs = cls.doc["jobs"]

    # Workflow shape

    def test_name_and_triggers(self):
        triggers = self.doc.get("on") or self.doc.get("true")

        self.assertEqual("Quality Fuzz", self.doc["name"])
        self.assertEqual(["pull_request", "schedule", "workflow_dispatch"], list(triggers))
        pull_request = triggers["pull_request"]
        self.assertEqual(["main", "dev/repository-standards"], pull_request["branches"])
        self.assertEqual(
            ["quality-report/**", "fuzz/**", ".github/workflows/quality-fuzz.yml"],
            pull_request["paths"],
        )
        self.assertEqual(1, len(triggers["schedule"]))
        self.assertRegex(triggers["schedule"][0]["cron"], r"^\d+ \d+ \* \* \d$")
        self.assertNotIn("pull_request_target", self.text)

    def test_permissions_concurrency_and_timeouts(self):
        self.assertEqual({}, self.doc["permissions"])
        self.assertIn("group", self.doc["concurrency"])
        self.assertEqual({"atheris", "differential"}, set(self.jobs))
        for name, job in self.jobs.items():
            with self.subTest(job=name):
                self.assertEqual({"contents": "read"}, job["permissions"])
                self.assertIsInstance(job["timeout-minutes"], int)
                self.assertLessEqual(job["timeout-minutes"], 150)

    def test_every_job_hardens_first_and_checks_out_without_credentials(self):
        for name, job in self.jobs.items():
            steps = job["steps"]
            with self.subTest(job=name):
                self.assertTrue(steps[0]["uses"].startswith("step-security/harden-runner@"))
                self.assertEqual("audit", steps[0]["with"]["egress-policy"])
                checkout = steps[1]
                self.assertTrue(checkout["uses"].startswith("actions/checkout@"))
                self.assertIs(False, checkout["with"]["persist-credentials"])

    def test_actions_are_pinned_to_shas_already_used_in_the_repository(self):
        found = SHA_USES.findall(self.text)
        self.assertEqual(len(found), len(re.findall(r"(?m)^\s+uses:", self.text)))
        others = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (ROOT / ".github" / "workflows").glob("*.yml")
            if path != WORKFLOW
        )
        for action, sha in found:
            with self.subTest(action=action):
                if action == "actions/setup-python":
                    self.assertEqual(SETUP_PYTHON, "{0}@{1}".format(action, sha))
                else:
                    self.assertIn("{0}@{1}".format(action, sha), others)
        self.assertIn("python-version: \"3.14\"", self.text)

    def test_run_blocks_take_values_from_env_not_expressions(self):
        for name, job in self.jobs.items():
            for step in job["steps"]:
                if "run" in step:
                    with self.subTest(job=name, step=step["name"]):
                        self.assertNotIn("${{", step["run"])

    def test_atheris_jobs_install_hashed_requirements_and_bound_the_fuzzer(self):
        job = self.jobs["atheris"]
        runs = "\n".join(step.get("run", "") for step in job["steps"])

        self.assertIn("pip install --require-hashes -r fuzz/requirements.txt", runs)
        for flag in ("-max_total_time=", "-timeout=", "-rss_limit_mb=", "-artifact_prefix="):
            self.assertIn(flag, runs)
        self.assertEqual(
            {"quality-report": "fuzz_quality_report.py",
             "select-artifacts": "fuzz_select_artifacts.py"},
            {item["target"]: item["script"] for item in job["strategy"]["matrix"]["include"]},
        )
        for item in job["strategy"]["matrix"]["include"]:
            self.assertTrue((FUZZ / item["script"]).is_file())
        self.assertIn('-timeout="$FUZZ_TIMEOUT"', runs)
        self.assertEqual(
            {"quality-report": 10, "select-artifacts": 25},
            {item["target"]: item["timeout"] for item in job["strategy"]["matrix"]["include"]},
        )
        self.assertEqual("60", self.doc_env(job, "FUZZ_SECONDS", "pull_request"))
        self.assertEqual("900", self.doc_env(job, "FUZZ_SECONDS", "schedule"))

    def test_crash_inputs_are_uploaded_briefly_on_failure(self):
        steps = self.jobs["atheris"]["steps"]
        upload = steps[-1]

        self.assertTrue(upload["uses"].startswith("actions/upload-artifact@"))
        self.assertEqual("failure()", upload["if"])
        self.assertLessEqual(upload["with"]["retention-days"], 7)

    def test_differential_job_uses_a_locked_node_install_and_a_printed_seed(self):
        job = self.jobs["differential"]
        runs = "\n".join(step.get("run", "") for step in job["steps"])

        self.assertIn("npm ci --ignore-scripts --prefix fuzz", runs)
        self.assertIn("RUN_ID", runs)
        self.assertIn('echo "differential seed: $seed"', runs)
        self.assertIn('if [ "$GITHUB_EVENT_NAME" != pull_request ]', runs)
        self.assertIn("--seed", runs)
        self.assertEqual("20000", self.doc_env(job, "DIFFERENTIAL_PAIRS", "pull_request"))
        self.assertEqual("500000", self.doc_env(job, "DIFFERENTIAL_PAIRS", "schedule"))

    @staticmethod
    def doc_env(job, name, event):
        """Evaluate the one `event == 'pull_request' && A || B` env expression."""
        expression = job["env"][name] if name in job.get("env", {}) else None
        match = re.fullmatch(
            r"\$\{\{ github\.event_name == 'pull_request' && '(\d+)' \|\| '(\d+)' \}\}",
            expression or "",
        )
        if match is None:
            raise AssertionError("unexpected expression for {0}: {1}".format(name, expression))
        return match.group(1) if event == "pull_request" else match.group(2)

    # Pins

    def test_requirements_are_hash_pinned(self):
        text = (FUZZ / "requirements.txt").read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line and not line.startswith("#")]
        joined = " ".join(" ".join(lines).replace("\\", " ").split())
        requirements = re.findall(r"(\S+==\S+)((?: --hash=sha256:[0-9a-f]{64})+)", joined)

        self.assertEqual(["atheris==3.1.0"], [name for name, _hashes in requirements])
        self.assertGreaterEqual(len(re.findall(r"--hash=sha256:[0-9a-f]{64}", joined)), 1)
        self.assertEqual(
            len(re.findall(r"--hash=", joined)),
            len(re.findall(r"--hash=sha256:[0-9a-f]{64}", joined)),
        )
        self.assertEqual(1, len(re.findall(r"==", joined)))

    def test_minimatch_is_pinned_to_the_version_the_workflow_names(self):
        named = re.search(r"minimatch (\d+\.\d+\.\d+)", aggregate_description())
        self.assertIsNotNone(named)
        version = named.group(1)
        package = json.loads((FUZZ / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((FUZZ / "package-lock.json").read_text(encoding="utf-8"))

        self.assertEqual({"minimatch": version}, package["dependencies"])
        self.assertEqual({"minimatch": version}, lock["packages"][""]["dependencies"])
        self.assertEqual(version, lock["packages"]["node_modules/minimatch"]["version"])
        # actions/download-artifact bundles brace-expansion 5.0.x; 5.1 expands
        # some malformed braces differently, so the reference stays on 5.0.x.
        self.assertEqual({"brace-expansion": "5.0.13"}, package["overrides"])
        braces = [
            entry["version"]
            for path, entry in lock["packages"].items()
            if path.endswith("node_modules/brace-expansion")
        ]
        self.assertEqual(["5.0.13"], braces)
        self.assertEqual(version, differential_minimatch.EXPECTED_MINIMATCH)

    def test_renovate_leaves_the_fuzz_reference_alone(self):
        config = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
        rules = [
            rule for rule in config["packageRules"]
            if "fuzz/package.json" in rule.get("matchFileNames", [])
        ]

        self.assertEqual(1, len(rules))
        self.assertIs(False, rules[0]["enabled"])
        self.assertIn("fuzz/package-lock.json", rules[0]["matchFileNames"])
        self.assertEqual(["npm"], rules[0]["matchManagers"])
        shared = json.loads((ROOT / "renovate-config.json").read_text(encoding="utf-8"))
        self.assertNotIn("fuzz/package.json", json.dumps(shared))

    def test_renovate_keeps_fuzz_python_within_atheris_wheel_support(self):
        config = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
        rules = [
            rule for rule in config["packageRules"]
            if rule.get("matchPackageNames") == ["actions/python-versions"]
        ]

        self.assertEqual(1, len(rules))
        rule = rules[0]
        self.assertEqual(["github-actions"], rule["matchManagers"])
        self.assertEqual([".github/workflows/quality-fuzz.yml"], rule["matchFileNames"])
        self.assertEqual("<3.15", rule["allowedVersions"])

    def test_minimatch_lock_entries_are_integrity_pinned(self):
        lock = json.loads((FUZZ / "package-lock.json").read_text(encoding="utf-8"))
        for path, entry in lock["packages"].items():
            if path:
                with self.subTest(package=path):
                    self.assertTrue(entry["integrity"].startswith("sha512-"))
                    self.assertNotIn("hasInstallScript", entry)

    def test_targets_import_atheris_and_instrument_the_module_under_test(self):
        for script, module in (
            ("fuzz_quality_report.py", "quality_report"),
            ("fuzz_select_artifacts.py", "select_artifacts"),
        ):
            text = (FUZZ / script).read_text(encoding="utf-8")
            with self.subTest(script=script):
                self.assertRegex(text, r"(?m)^import atheris$")
                self.assertIn("with atheris.instrument_imports():", text)
                self.assertRegex(text, r"(?m)^    import {0}$".format(module))
        for script in ("harness.py", "differential_minimatch.py"):
            self.assertNotIn("import atheris", (FUZZ / script).read_text(encoding="utf-8"))
        selector = (FUZZ / "fuzz_select_artifacts.py").read_text(encoding="utf-8")
        parser = (FUZZ / "fuzz_quality_report.py").read_text(encoding="utf-8")
        self.assertIn("check_select_artifacts_bounded", selector)
        self.assertIn("harness.check_quality_report(", parser)
        self.assertNotIn("deadline", parser)

    # Deterministic pass over the harness, without atheris or node

    def test_quality_report_harness_survives_seeded_inputs(self):
        accepted = []
        aggregated = []
        original = quality_report.validate_document
        original_aggregate = quality_report.command_aggregate

        def record(document):
            result = original(document)
            accepted.append(result["kind"])
            return result

        def record_aggregate(args):
            code = original_aggregate(args)
            aggregated.append(code)
            return code

        with mock.patch.object(quality_report, "validate_document", record), \
                mock.patch.object(quality_report, "command_aggregate", record_aggregate):
            for prefix in (0, 1, 2):
                for data in harness.seeded_inputs(7 + prefix, 120):
                    harness.check_quality_report(quality_report, bytes([prefix]) + data)
        self.assertGreater(accepted.count("report"), 0)
        self.assertGreater(aggregated.count(0) + aggregated.count(1), 50)

    def test_quality_report_harness_aggregates_one_to_three_unfiltered_files(self):
        counts = set()
        original = harness.check_aggregate

        def record(module, texts, source):
            counts.add(len(texts))
            return original(module, texts, source)

        with mock.patch.object(harness, "check_aggregate", record):
            for data in harness.seeded_inputs(21, 200, size=160):
                harness.check_quality_report(quality_report, b"\x02" + data)
        self.assertEqual({1, 2, 3}, counts)

    def test_aggregate_property_fails_when_aggregate_raises_or_writes_nothing(self):
        text = (harness.FIXTURES / "complete" / "quality-result-stats"
                / "target-result.json").read_text(encoding="utf-8")
        source = harness.ByteSource(b"")
        original = quality_report.command_aggregate

        def partial(args):
            original(args)
            (args.output_dir / "summary.md").write_text("# fuzz\n", encoding="utf-8")
            return 1

        for patcher in (
            mock.patch.object(quality_report, "command_aggregate",
                              side_effect=UnicodeEncodeError("utf-8", "x", 0, 1, "bad")),
            mock.patch.object(quality_report, "command_aggregate",
                              side_effect=quality_report.ContractError("no report")),
        ):
            with patcher, self.assertRaises((UnicodeEncodeError, quality_report.ContractError)):
                harness.check_aggregate(quality_report, [text], source)
        with mock.patch.object(quality_report, "command_aggregate", partial):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_aggregate(quality_report, [text], source)

    def test_harness_values_include_the_known_hostile_inputs(self):
        for value in (10**26, 10**30, 1e308, "\ud800", "bad \ud800 x"):
            self.assertIn(value, harness.INTERESTING)

    def test_quality_report_harness_accepts_every_fixture_document(self):
        for path in sorted(harness.FIXTURES.rglob("target-result.*")):
            with self.subTest(path=path.name, parent=path.parent.name):
                harness.check_quality_report(quality_report, b"\x00" + path.read_bytes())
        self.assertGreater(len(harness.base_documents(quality_report)), 10)

    def test_select_artifacts_harness_survives_seeded_inputs(self):
        for prefix in (0, 1, 2):
            for data in harness.seeded_inputs(11 + prefix, 120, size=48):
                harness.check_select_artifacts(select_artifacts, bytes([prefix]) + data)

    def test_select_artifacts_harness_finds_both_outcomes(self):
        outcomes = set()
        for pattern, name in harness.seeded_pairs(5, 150, allow_slash=False):
            outcomes.add(harness.check_selection(select_artifacts, pattern, name))
        self.assertTrue({True, False} <= outcomes, outcomes)

    def test_seed_corpus_is_generated_and_accepted(self):
        for target, check, module in (
            ("quality-report", harness.check_quality_report, quality_report),
            ("select-artifacts", harness.check_select_artifacts, select_artifacts),
        ):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                count = harness.write_corpus(target, directory)
                self.assertGreater(count, 20)
                for path in sorted(Path(directory).iterdir()):
                    check(module, path.read_bytes())

    def test_seed_corpus_covers_the_minimatch_table(self):
        rows = harness.match_table()
        self.assertGreater(len(rows), 40)
        for pattern, name, expected in rows:
            with self.subTest(pattern=pattern, name=name):
                self.assertIs(expected, harness.check_selection(select_artifacts, pattern, name))

    # The harness must fail when the module under test is broken

    def fixture_input(self, name="complete/quality-result-stats"):
        return b"\x00" + (harness.FIXTURES / name / "target-result.json").read_bytes()

    def test_unexpected_exception_from_the_parser_escapes(self):
        for error in (RuntimeError("boom"), KeyError("kind"), RecursionError()):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(quality_report, "validate_document", side_effect=error):
                    with self.assertRaises(type(error)):
                        harness.check_quality_report(quality_report, self.fixture_input())
        with mock.patch.object(quality_report, "load_json_text", side_effect=TypeError("x")):
            with self.assertRaises(TypeError):
                harness.check_quality_report(quality_report, b"\x00{}")

    def test_contract_errors_are_the_expected_outcome(self):
        harness.check_quality_report(quality_report, b"\x00not json")
        harness.check_quality_report(quality_report, b"\x00" + b'{"kind": "report"}')
        harness.check_quality_report(quality_report, b"\x01[]")

    def test_aggregation_failures_on_an_accepted_document_escape(self):
        failures = (
            mock.patch.object(quality_report, "command_aggregate", side_effect=KeyError("x")),
            mock.patch.object(
                quality_report,
                "command_aggregate",
                side_effect=quality_report.ContractError("self-inconsistent"),
            ),
        )
        for patcher in failures:
            with patcher, self.assertRaises((KeyError, quality_report.ContractError)):
                harness.check_quality_report(quality_report, self.fixture_input())

    def test_parser_property_violations_are_reported(self):
        original = quality_report.command_aggregate

        def always_zero(args):
            original(args)
            return 0

        with mock.patch.object(quality_report, "command_aggregate", always_zero):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_quality_report(
                    quality_report, self.fixture_input("crash/quality-result-stats")
                )
        with mock.patch.object(quality_report, "build_summary", return_value="no newline"):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_quality_report(quality_report, self.fixture_input())
        with mock.patch.object(quality_report, "parse_expected_targets", return_value=[]):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_quality_report(quality_report, b'\x01["a"]')
        with self.assertRaises(harness.PropertyViolation):
            harness.check_percentages({"canonical_score_pct": 100.01}, "metrics")
        with self.assertRaises(harness.PropertyViolation):
            harness.check_percentages({"tool_score_pct": -1}, "metrics")

    def test_unexpected_exceptions_from_the_selector_escape(self):
        import re as regex

        for error in (regex.error("bad"), RecursionError(), MemoryError(), ValueError("x")):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(select_artifacts, "matches", side_effect=error):
                    with self.assertRaises(type(error)):
                        harness.check_select_artifacts(select_artifacts, b"\x00a*\x00ab")

    def test_selection_error_is_an_allowed_refusal(self):
        error = select_artifacts.SelectionError("refused")
        with mock.patch.object(select_artifacts, "matches", side_effect=error):
            self.assertIsNone(harness.check_selection(select_artifacts, "a", "a"))

    def test_harness_rejects_counts_no_aggregate_run_can_produce(self):
        for expected, targets, errors in (
            (2, [], []),
            (1, [{"metrics": None}, {"metrics": None}], ["x"]),
        ):
            report = {
                "completeness": {
                    "expected": expected,
                    "reported": len(targets),
                    "complete": False,
                },
                "errors": errors,
                "metrics": None,
                "targets": targets,
            }
            with self.subTest(expected=expected, reported=len(targets)):
                with mock.patch.object(quality_report, "build_summary", return_value="\n"):
                    with self.assertRaises(harness.PropertyViolation):
                        harness.check_report_document(quality_report, report)

    @staticmethod
    def selector_stub(matches):
        return types.SimpleNamespace(
            matches=matches,
            SelectionError=select_artifacts.SelectionError,
            _compile_pattern=None,
        )

    def test_selector_returning_none_is_not_a_refusal(self):
        with self.assertRaises(harness.PropertyViolation):
            harness.check_selection(
                self.selector_stub(lambda name, pattern: None), "a", "a"
            )
        slashed_only = self.selector_stub(
            lambda name, pattern: None if "/" in name else True
        )
        with self.assertRaises(harness.PropertyViolation):
            harness.check_selection(slashed_only, "a", "a")

    def test_differential_fails_on_a_non_boolean_result(self):
        stub = self.selector_stub(lambda name, pattern: None)
        with mock.patch.object(differential_minimatch, "select_artifacts", stub):
            stats = self.differential(self.Agreeing)
            output = io.StringIO()
            with mock.patch.object(differential_minimatch, "Minimatch", self.Agreeing), \
                    mock.patch.object(differential_minimatch, "installed_version",
                                      return_value=differential_minimatch.EXPECTED_MINIMATCH), \
                    contextlib.redirect_stdout(output):
                code = differential_minimatch.main(
                    ["--seed", "3", "--pairs", "50", "--min-match-share", "0"]
                )

        self.assertEqual(150, len(stats["mismatches"]))
        self.assertEqual("None", stats["mismatches"][0]["port"])
        self.assertEqual(3, stats["mismatches"][0]["seed"])
        self.assertEqual(1, code)
        self.assertIn('MISMATCH {"seed": 3', output.getvalue())

    def test_raw_mode_aggregates_a_target_with_its_own_tool_and_name(self):
        original = quality_report.command_aggregate
        seen = []

        def record(args):
            code = original(args)
            seen.append((args.track, args.tool, json.loads(args.expected_targets), code))
            return code

        passing = 0
        for path in sorted(harness.FIXTURES.rglob("target-result.*")):
            try:
                document = quality_report.load_json_file(path)
                quality_report.validate_target_document(document)
            except quality_report.ContractError:
                continue
            with self.subTest(parent=path.parent.name, fixture=path.parent.parent.name):
                del seen[:]
                with mock.patch.object(quality_report, "command_aggregate", record):
                    harness.check_quality_report(
                        quality_report, b"\x00" + path.read_bytes()
                    )
                self.assertEqual(1, len(seen))
                track, tool, expected, code = seen[0]
                self.assertEqual(
                    (document["track"], document["tool"], [document["target"]["name"]]),
                    (track, tool, expected),
                )
                if document["target"]["outcome"] == "passed":
                    passing += 1
                    self.assertEqual(0, code)
        self.assertGreater(passing, 0)

    def test_selector_property_violations_are_reported(self):
        original = select_artifacts.matches
        calls = []

        def flaky(name, pattern):
            calls.append(1)
            return len(calls) % 2 == 0

        with mock.patch.object(select_artifacts, "matches", flaky):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_selection(select_artifacts, "a", "a")
        with mock.patch.object(select_artifacts, "matches", lambda name, pattern: True):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_selection(select_artifacts, "*", "a")
        with mock.patch.object(select_artifacts, "matches", lambda name, pattern: False):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_literal(select_artifacts, "abc")
        with mock.patch.object(select_artifacts, "matches", lambda name, pattern: name != "abcx" or True):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_literal(select_artifacts, "abc")
        self.assertIs(True, original("abc", "abc"))

    def test_literal_generator_never_emits_glob_syntax(self):
        for data in harness.seeded_inputs(3, 200, size=32):
            literal = harness.gen_literal(harness.ByteSource(data))
            self.assertFalse(set(literal) & harness.LITERAL_FORBIDDEN, literal)
            self.assertNotIn(literal[:1], ("!", "#"))
            harness.check_literal(select_artifacts, literal)

    # CPU deadline for slow selector inputs

    def spin(self, *args, **kwargs):
        while True:
            pass

    def test_cpu_deadline_interrupts_and_always_cleans_up(self):
        import signal

        before = signal.getsignal(signal.SIGVTALRM)
        with self.assertRaises(harness.InputTooSlow):
            with harness.cpu_deadline(0.2):
                self.spin()
        self.assertEqual((0.0, 0.0), signal.getitimer(signal.ITIMER_VIRTUAL))
        self.assertIs(before, signal.getsignal(signal.SIGVTALRM))
        with harness.cpu_deadline(5):
            pass
        self.assertEqual((0.0, 0.0), signal.getitimer(signal.ITIMER_VIRTUAL))
        self.assertIs(before, signal.getsignal(signal.SIGVTALRM))
        with self.assertRaises(KeyError):
            with harness.cpu_deadline(5):
                raise KeyError("x")
        self.assertEqual((0.0, 0.0), signal.getitimer(signal.ITIMER_VIRTUAL))
        self.assertIs(before, signal.getsignal(signal.SIGVTALRM))

    def test_deadline_exception_is_not_swallowable_or_a_finding(self):
        self.assertFalse(issubclass(harness.InputTooSlow, Exception))
        self.assertFalse(issubclass(harness.InputTooSlow, select_artifacts.SelectionError))
        self.assertFalse(issubclass(harness.InputTooSlow, harness.PropertyViolation))

        def swallowing(name, pattern):
            try:
                self.spin()
            except Exception:
                return False

        with mock.patch.object(select_artifacts, "matches", swallowing):
            with self.assertRaises(harness.InputTooSlow):
                with harness.cpu_deadline(0.2):
                    harness.check_selection(select_artifacts, "a", "a")

    def test_bounded_select_target_skips_slow_inputs_and_counts_them(self):
        import contextlib
        import io

        before = harness.SKIPPED["slow"]
        errors = io.StringIO()
        with mock.patch.object(select_artifacts, "matches", self.spin):
            with contextlib.redirect_stderr(errors):
                harness.check_select_artifacts_bounded(
                    select_artifacts, b"\x00a\x00a", seconds=0.2
                )
        self.assertEqual(before + 1, harness.SKIPPED["slow"])
        self.assertIn("skipped a slow input", errors.getvalue())

    def test_bounded_select_target_still_fails_on_real_errors(self):
        with mock.patch.object(select_artifacts, "matches", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                harness.check_select_artifacts_bounded(select_artifacts, b"\x00a\x00a")
        with mock.patch.object(select_artifacts, "matches", lambda name, pattern: True):
            with self.assertRaises(harness.PropertyViolation):
                harness.check_select_artifacts_bounded(select_artifacts, b"\x00*\x00a/b")

    def test_quality_report_harness_has_no_deadline(self):
        with mock.patch.object(quality_report, "validate_document", self.spin):
            with self.assertRaises(harness.InputTooSlow):
                with harness.cpu_deadline(0.2):
                    harness.check_quality_report(quality_report, self.fixture_input())

    # Differential driver, with a stand-in for node

    class Agreeing(object):
        def __init__(self, node):
            pass

        def run(self, pairs, timeout):
            return [select_artifacts.matches(name, pattern) for pattern, name in pairs]

        def stop(self):
            pass

    class Disagreeing(Agreeing):
        def run(self, pairs, timeout):
            return [not value for value in super().run(pairs, timeout)]

    def differential(self, minimatch, pairs=150):
        with mock.patch.object(differential_minimatch, "Minimatch", minimatch):
            return differential_minimatch.run(3, pairs, 25, 5.0, 5.0, "node", False)

    def test_differential_counts_refusals_and_passes_on_agreement(self):
        stats = self.differential(self.Agreeing)

        self.assertEqual(150, stats["pairs"])
        self.assertEqual([], stats["mismatches"])
        self.assertEqual(150, stats["compared"] + stats["refused"] + stats["slow_python"])
        self.assertGreater(stats["compared"], 100)

    def test_differential_reports_seed_pattern_and_name_on_a_mismatch(self):
        stats = self.differential(self.Disagreeing)

        self.assertEqual(stats["compared"], len(stats["mismatches"]))
        first = stats["mismatches"][0]
        self.assertEqual({"seed", "pattern", "name", "port", "minimatch"}, set(first))
        self.assertEqual(3, first["seed"])
        self.assertNotEqual(first["port"], first["minimatch"])

    def test_differential_skips_pairs_the_reference_throws_on(self):
        class Throwing(self.Agreeing):
            def run(self, pairs, timeout):
                return [None for _pair in pairs]

        stats = self.differential(Throwing)

        self.assertEqual(stats["compared"], 0)
        self.assertEqual(stats["node_error"], 150 - stats["refused"] - stats["slow_python"])
        self.assertEqual([], stats["mismatches"])

    def test_differential_generates_the_same_pairs_for_a_seed(self):
        first = list(harness.seeded_pairs(9, 50))
        self.assertEqual(first, list(harness.seeded_pairs(9, 50)))
        self.assertNotEqual(first, list(harness.seeded_pairs(10, 50)))
        self.assertFalse(
            any("/" in name for _pattern, name in harness.seeded_pairs(9, 400, allow_slash=False))
        )


if __name__ == "__main__":
    unittest.main()
