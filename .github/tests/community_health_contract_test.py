from pathlib import Path
import re
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]


class CommunityHealthContractTest(unittest.TestCase):
    def test_required_default_files_exist(self):
        required = (
            "SECURITY.md",
            "CONTRIBUTING.md",
            "CODE_OF_CONDUCT.md",
            ".github/CODEOWNERS",
            ".github/markdownlint-profile.yaml",
            ".github/ISSUE_TEMPLATE/bug_report.yml",
            ".github/ISSUE_TEMPLATE/feature_request.yml",
            ".github/ISSUE_TEMPLATE/question.yml",
            ".github/ISSUE_TEMPLATE/config.yml",
            ".github/PULL_REQUEST_TEMPLATE.md",
            ".github/workflows/standards-validation.yml",
        )

        missing = [path for path in required if not (ROOT / path).is_file()]

        self.assertEqual([], missing, f"missing community health files: {missing}")

    def test_repository_guide_links_to_consumer_docs(self):
        readme = self.read_text("README.md")
        self.assertIn("base%3Amain+head%3Adev%2Frepository-standards", readme)
        self.assertIn("## Community", readme)
        links = re.findall(r"\]\(([^)]+)\)", readme)
        for path in (
            "REPOSITORY_ONBOARDING.md",
            "CHANGELOG.md",
            "actions/changes-gate/README.md",
            "actions/tree-receipt/README.md",
        ):
            with self.subTest(path=path):
                self.assertIn(path, links)
                self.assertTrue((ROOT / path).is_file())

    def test_repository_guide_finds_the_promotion_for_the_selected_change(self):
        readme = self.read_text("README.md")
        guidance = " ".join(readme.split())
        self.assertIn("entry that describes the change you need", guidance)
        self.assertIn("workflow or action itself", guidance)
        self.assertIn("script it loads from the pinned revision", guidance)
        self.assertIn("update your own copy", guidance)
        self.assertIn("keep your current pin", guidance.lower())
        self.assertIn("merged promotions", guidance)
        self.assertIn("Files changed", guidance)
        self.assertIn("added your entry to `CHANGELOG.md`", guidance)
        self.assertIn("full merge commit SHA", guidance)

    def test_repository_guide_checks_the_first_install_path_at_the_pin(self):
        readme = self.read_text("README.md")
        paragraphs = (" ".join(p.split()) for p in readme.split("\n\n"))
        first_install = next((p for p in paragraphs if "first time" in p), "")
        self.assertRegex(
            first_install,
            r"latest promotion to `main`.*merge commit.*Browse files"
            r".*exact path from your `uses` line in that commit"
            r".*that commit’s full SHA after `@`",
        )

    def test_repository_guide_opens_the_question_form(self):
        community = self.read_text("README.md").split("## Community", 1)[1]
        self.assertIn(
            "](https://github.com/CodesWhat/.github/issues/new?template=question.yml)",
            community.split("\n## ", 1)[0],
        )

    def test_question_chooser_describes_what_the_form_handles(self):
        form = self.read_text(".github/ISSUE_TEMPLATE/question.yml")
        description = re.search(r"^description: (.+)$", form, re.MULTILINE)
        self.assertIsNotNone(description)
        chooser = description.group(1)
        self.assertIn("shared workflows", chooser.lower())
        self.assertIn("actions", chooser.lower())
        self.assertIn("project help", chooser.lower())
        self.assertNotRegex(chooser, r"(?i)\b(?:README|Community|Discussions)\b")

    def test_question_form_gives_a_direct_route_for_shared_workflow_questions(self):
        form = self.read_text(".github/ISSUE_TEMPLATE/question.yml").partition("body:")[2]
        self.assertIn("Discussions", form)
        self.assertIn("ask here", form.lower())
        self.assertIn("CodesWhat/.github", form)
        self.assertIn("shared workflows and actions", " ".join(form.split()))
        self.assertNotRegex(form, r"(?i)\b(?:README|Community)\b")
        self.assertIn("security@codeswhat.com", form)

    def test_question_form_allows_questions_without_previous_attempts(self):
        form = self.read_text(".github/ISSUE_TEMPLATE/question.yml")
        self.assertRegex(form, r"(?m)^    id: attempted$")
        required_fields = self.required_form_ids(form)
        self.assertIn("question", required_fields)
        self.assertNotIn("attempted", required_fields)

    def test_same_day_changes_link_to_their_own_promotions(self):
        changelog = self.read_text("CHANGELOG.md")
        sections = re.split(r"^## ", changelog, flags=re.MULTILINE)
        for date, number, change in (
            ("2026-12-14", 102, "emoji ranges next to a class"),
            ("2026-12-20", 115, "The issue chooser lists shared workflows"),
            ("2026-12-20", 118, "failed verifier still fails"),
        ):
            with self.subTest(promotion=number):
                heading = f"{date} ([#{number}](https://github.com/CodesWhat/.github/pull/{number}))"
                matches = [s for s in sections if s.splitlines()[:1] == [heading]]
                self.assertEqual(1, len(matches))
                self.assertIn(change, matches[0])
                if number == 118:
                    self.assertIn("Documentation only", matches[0])

    def test_codeowners_has_org_catch_all(self):
        codeowners = self.read_text(".github/CODEOWNERS")

        self.assertEqual(
            "* @scttbnsn @ALARGECOMPANY @biggest-littlest\n",
            codeowners,
        )

    def test_security_policy_has_org_baseline(self):
        policy = self.read_text("SECURITY.md")

        for expected in (
            "## Supported versions",
            "## Reporting a vulnerability",
            "## Security scope",
            "Do not open a public GitHub issue",
            "security@codeswhat.com",
            "private vulnerability reporting",
            "48 hours",
            "7 days",
        ):
            self.assertIn(expected, policy)

    def test_contributor_guide_matches_org_workflow(self):
        guide = self.read_text("CONTRIBUTING.md")

        for expected in (
            "AGENTS.md",
            "active development or integration branch",
            "Conventional Commits",
            "feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert",
            "without emoji",
            "tests",
            "documentation",
            "required checks and reviews",
            "SECURITY.md",
        ):
            self.assertIn(expected, guide)

    def test_code_of_conduct_has_org_contact_and_attribution(self):
        conduct = self.read_text("CODE_OF_CONDUCT.md")

        for expected in (
            "Contributor Covenant",
            "security@codeswhat.com",
            "monitored for both security and conduct reports",
            "## Enforcement",
        ):
            self.assertIn(expected, conduct)

    def test_issue_forms_have_unique_ids_and_required_reproduction_fields(self):
        bug_report = self.read_text(".github/ISSUE_TEMPLATE/bug_report.yml")
        feature_request = self.read_text(
            ".github/ISSUE_TEMPLATE/feature_request.yml"
        )
        question = self.read_text(".github/ISSUE_TEMPLATE/question.yml")

        self.assertIn('labels: ["bug"]', bug_report)
        self.assertIn('labels: ["enhancement"]', feature_request)
        self.assertIn('labels: ["question"]', question)
        self.assert_form_ids_are_unique(bug_report)
        self.assert_form_ids_are_unique(feature_request)
        self.assert_form_ids_are_unique(question)

        required_bug_fields = {"version", "description", "expected", "reproduce"}
        actual_required = self.required_form_ids(bug_report)
        self.assertTrue(required_bug_fields <= actual_required)

        self.assertIn("security@codeswhat.com", bug_report)
        self.assertIn("redact", bug_report.lower())

    def test_issue_template_config_routes_security_reports_privately(self):
        config = self.read_text(".github/ISSUE_TEMPLATE/config.yml")

        self.assertIn("blank_issues_enabled: false", config)
        urls = re.findall(r"^    url: (\S+)$", config, re.MULTILINE)
        self.assertIn(
            "https://github.com/CodesWhat/.github/blob/main/SECURITY.md"
            "#reporting-a-vulnerability",
            urls,
        )
        for url in urls:
            # GitHub drops contact links with any other scheme, such as mailto.
            self.assertTrue(url.startswith("https://"), url)
        self.assertIn("Security tab", config)
        self.assertIn("security@codeswhat.com", config)
        self.assertIn("## Reporting a vulnerability", self.read_text("SECURITY.md"))

    def test_security_policy_points_at_the_affected_repository(self):
        policy = " ".join(self.read_text("SECURITY.md").split())

        self.assertIn("Open the affected repository's **Security** tab", policy)
        self.assertNotIn("this repository's **Security**", policy)

    def test_issue_forms_put_private_reporting_before_email(self):
        for name in ("bug_report", "question"):
            with self.subTest(form=name):
                form = self.read_text(f".github/ISSUE_TEMPLATE/{name}.yml")
                intro = " ".join(form.split("\n  - type:")[1].split())
                for expected in (
                    "Security tab", "Report a vulnerability", "security@codeswhat.com",
                ):
                    self.assertIn(expected, intro)
                self.assertLess(
                    intro.index("Security tab"), intro.index("security@codeswhat.com")
                )

    def test_bug_form_can_be_answered_for_a_website(self):
        form = self.read_text(".github/ISSUE_TEMPLATE/bug_report.yml")
        fields = {}
        for field in form.split("\n  - type:"):
            field_id = re.search(r"^    id: (\S+)$", field, re.MULTILINE)
            description = re.search(r"^      description: (.+)$", field, re.MULTILINE)
            if field_id and description:
                fields[field_id.group(1)] = description.group(1)

        self.assertIn("website", fields["version"])
        self.assertIn("page URL", fields["version"])
        self.assertIn("label: Version, commit or page URL\n", form)
        self.assertRegex(form, r'placeholder: "e\.g\. .*https://')
        self.assertIn("website", fields["environment"])
        self.assertIn("browser", fields["environment"])
        self.assertIn("        - Browser and version (website):\n", form)
        self.assertTrue({"version", "environment"} <= self.required_form_ids(form))

    def test_ci_and_local_validation_lint_tracked_shell_scripts(self):
        command = "git ls-files -z '*.sh' | xargs -0 shellcheck --"
        local = self.read_text("scripts/validate.sh")
        workflow = self.read_text(".github/workflows/standards-validation.yml")

        for text in (local, workflow):
            self.assertEqual(
                1, [line.strip() for line in text.splitlines()].count(command)
            )
        self.assertRegex(
            workflow,
            r"run: \|\n +set -euo pipefail\n +" + re.escape(command) + r"\n",
        )

    def test_pull_request_template_requires_verification_and_safe_content(self):
        template = self.read_text(".github/PULL_REQUEST_TEMPLATE.md")

        for expected in (
            "## Summary",
            "## Changes",
            "## Verification",
            "## Security and compatibility",
            "## Checklist",
            "target branch",
            "tests",
            "documentation",
            "required checks and reviews",
            "secrets, credentials, or private data",
        ):
            self.assertIn(expected, template)

    def test_standards_workflow_has_unconditional_stable_jobs(self):
        workflow = self.read_text(".github/workflows/standards-validation.yml")

        self.assertEqual(2, workflow.count("name: Standards Validation"))
        self.assertIn("    name: CodeQL\n", workflow)
        self.assertIn("    name: CodeQL Actions\n", workflow)
        self.assertIn("  pull_request:\n", workflow)
        self.assertIn("      - main\n", workflow)
        self.assertIn("      - dev/repository-standards\n", workflow)
        self.assertNotIn("\n  push:", workflow)
        self.assertIn("permissions: {}", workflow)
        self.assertIn("concurrency:", workflow)
        self.assertIn("group: standards-validation-", workflow)
        self.assertIn("cancel-in-progress: true", workflow)
        self.assertIn("runs-on: ubuntu-26.04", workflow)
        self.assertNotIn("matrix:", workflow)
        self.assertNotIn("continue-on-error:", workflow)
        self.assertNotIn("\n    if:", workflow)

        validation_job = workflow.split("  validation:\n", 1)[1].split(
            "\n  codeql:\n", 1
        )[0]
        self.assertIn("      actions: read  # Read workflow metadata", validation_job)
        self.assertIn("      contents: read  # Check out and validate repository files", validation_job)
        self.assertNotIn("write", validation_job)

        codeql_job, codeql_actions_job = workflow.split("\n  codeql:\n", 1)[1].split(
            "\n  codeql-actions:\n", 1
        )
        self.assertIn("      actions: read  # Read workflow metadata", codeql_job)
        self.assertIn("      contents: read  # Check out Python sources", codeql_job)
        self.assertIn("      security-events: write  # Upload CodeQL analysis", codeql_job)
        self.assertIn("          languages: python\n", codeql_job)
        self.assertIn("          category: /language:python\n", codeql_job)
        self.assertNotIn("actions", codeql_job.split("languages:", 1)[1].split("\n", 1)[0])

        self.assertTrue(codeql_actions_job.startswith("    name: CodeQL Actions\n"))
        self.assertIn("      actions: read  # Read workflow metadata", codeql_actions_job)
        self.assertIn(
            "      contents: read  # Check out workflow and action sources", codeql_actions_job
        )
        self.assertIn("      security-events: write  # Upload CodeQL analysis", codeql_actions_job)
        self.assertIn("          languages: actions\n", codeql_actions_job)
        self.assertIn("          category: /language:actions\n", codeql_actions_job)
        self.assertNotIn("python", codeql_actions_job)

        jobs = re.findall(
            r"^  ([a-z][a-z0-9-]+):$",
            workflow.split("\njobs:\n", 1)[1],
            re.MULTILINE,
        )
        self.assertEqual(["validation", "codeql", "codeql-actions"], jobs)

    def test_standards_workflow_pins_actions_and_runs_every_contract(self):
        workflow = self.read_text(".github/workflows/standards-validation.yml")
        actions = re.findall(r"^\s+uses: ([^\s#]+)", workflow, re.MULTILINE)

        self.assertTrue(actions)
        for action in actions:
            self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$")

        for expected in (
            "persist-credentials: false",
            "community_health_contract_test.py",
            "python3 .github/tests/tracked_validation_test.py",
            "python3 scripts/validate_tracked_files.py python",
            "python3 scripts/validate_tracked_files.py data",
            "python3 scripts/validate_tracked_files.py markdown",
            "actionlint",
            "zizmorcore/zizmor-action@",
            "github/codeql-action/init@",
            "languages: python",
            "languages: actions",
            "category: /language:python",
            "category: /language:actions",
            "github/codeql-action/analyze@",
        ):
            self.assertIn(expected, workflow)

    def test_local_validation_runs_every_ci_contract_suite(self):
        pattern = r"(?m)^[ \t]*python3[ \t]+\.github/tests/([A-Za-z0-9_]+_test\.py)[ \t]*$"
        ci = set(re.findall(
            pattern, self.read_text(".github/workflows/standards-validation.yml"),
        ))
        local = set(re.findall(pattern, self.read_text("scripts/validate.sh")))
        present = {path.name for path in (ROOT / ".github/tests").glob("*_test.py")}

        self.assertEqual(ci, local)
        self.assertEqual(present, ci)

    def test_zizmor_action_owns_its_supported_cli_version(self):
        workflow = self.read_text(".github/workflows/standards-validation.yml")
        zizmor_step = workflow.split(
            "      - name: Validate workflows with zizmor\n", 1
        )[1].split("\n  codeql:\n", 1)[0]

        self.assertNotIn("\n          version:", zizmor_step)

    def test_actionlint_download_retries_and_is_bounded(self):
        workflow = self.read_text(".github/workflows/standards-validation.yml")
        curl_line = next(
            line for line in workflow.splitlines()
            if "curl" in line and "actionlint_1.7.12" in line
        )

        for flag in (
            "--proto =https",
            "--tlsv1.2",
            "--retry 3",
            "--retry-all-errors",
            "--connect-timeout 10",
            "--max-time 120",
        ):
            self.assertIn(flag, curl_line)
        self.assertIn("sha256", workflow)

    def test_linter_configs_do_not_suppress_workflow_findings(self):
        markdown_config = self.read_text(".github/markdownlint-profile.yaml")

        self.assertIn("MD033: false", markdown_config)
        self.assertIn("MD041: false", markdown_config)
        self.assertNotIn("ignores:", markdown_config)
        self.assertEqual(2, markdown_config.count(": false"))
        self.assertFalse((ROOT / ".github/zizmor.yml").exists())

        # actionlint config may only declare the hosted runner label actionlint
        # doesn't know yet. Anything else, including ignores or a wildcard
        # label, would suppress real findings.
        actionlint_config = [
            line for line in self.read_text(".github/actionlint.yaml").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertEqual(
            ["self-hosted-runner:", "  labels:", "    - ubuntu-26.04"],
            actionlint_config,
        )

    def test_profile_generator_has_one_canonical_location(self):
        self.assertFalse((ROOT / "generate_svg.py").exists())
        self.assertTrue((ROOT / "scripts/generate_profile_svg.py").is_file())

    def test_dead_profile_cache_is_removed(self):
        self.assertFalse((ROOT / "cache").exists())

    def test_font_reference_is_local_only(self):
        gitignore = self.read_text(".gitignore")
        self.assertIn("profile/font_reference.svg", gitignore.splitlines())

    def test_profile_offers_a_text_link_for_contact(self):
        profile = self.read_text("profile/README.md")
        self.assertRegex(
            profile, r"(?<!!)\[[^\]\n]+\]\(mailto:hello@codeswhat\.com\)"
        )

    def test_profile_labels_the_link_to_the_tool_catalogue(self):
        profile = self.read_text("profile/README.md")
        self.assertIn("[Browse the tools](https://codeswhat.com/#specimens)", profile)

    def test_profile_banner_does_not_link_back_to_the_organization(self):
        profile = self.read_text("profile/README.md")
        self.assertNotRegex(profile, r'<a\b[^>]*\bhref="https://github\.com/CodesWhat/?"')

    def test_profile_artwork_leaves_contact_in_the_readme(self):
        for mode in ("dark", "light"):
            with self.subTest(mode=mode):
                svg = self.read_text(f"profile/{mode}_mode.svg")
                self.assertNotIn("reach out", svg.lower())

    def test_profile_generator_reproduces_committed_assets(self):
        generator = ROOT / "scripts/generate_profile_svg.py"
        self.assertTrue(generator.is_file(), f"missing generator: {generator}")
        outputs = (
            ROOT / "profile/dark_mode.svg",
            ROOT / "profile/light_mode.svg",
        )
        before = {path: path.read_bytes() for path in outputs}

        subprocess.run(
            [sys.executable, generator],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )

        after = {path: path.read_bytes() for path in outputs}
        self.assertEqual(before, after)

    def test_profile_workflow_is_read_only_bounded_and_pinned(self):
        workflow = self.read_text(".github/workflows/profile-assets.yml")
        actions = re.findall(r"^\s+uses: ([^\s#]+)", workflow, re.MULTILINE)

        self.assertEqual(2, len(actions))
        for action in actions:
            self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$")

        harden_marker = "      - name: Harden runner\n"
        self.assertIn(harden_marker, workflow)
        harden_step = workflow.split(harden_marker, 1)[1].split("\n      - name:", 1)[0]

        self.assertIn("egress-policy: block", harden_step)
        self.assertIn("allowed-endpoints: github.com:443", harden_step)

        checkout_marker = "      - name: Check out repository\n"
        self.assertIn(checkout_marker, workflow)
        checkout_step = workflow.split(checkout_marker, 1)[1].split(
            "\n      - name:", 1
        )[0]

        self.assertIn("persist-credentials: false", checkout_step)
        self.assertIn("permissions: {}", workflow)
        self.assertIn("name: Profile Assets", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn("timeout-minutes:", workflow)
        self.assertIn("concurrency:", workflow)
        self.assertIn("step-security/harden-runner@", workflow)
        self.assertIn("python3 scripts/generate_profile_svg.py", workflow)
        self.assertIn("git diff --exit-code -- profile/", workflow)
        self.assertIn("git status --porcelain --untracked-files=all -- profile/", workflow)
        self.assertNotIn("contents: write", workflow)
        self.assertNotIn("git push", workflow)
        self.assertNotIn("GH_TOKEN", workflow)
        self.assertNotIn("schedule:", workflow)
        self.assertFalse((ROOT / ".github/workflows/update-stats.yml").exists())

    def read_text(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing community health file: {relative_path}")
        return path.read_text()

    def assert_form_ids_are_unique(self, form):
        ids = re.findall(r"^    id: ([a-z][a-z0-9_-]*)$", form, re.MULTILINE)
        self.assertEqual(len(ids), len(set(ids)))

    def required_form_ids(self, form):
        required = set()
        for field in form.split("\n  - type:"):
            field_id = re.search(r"^    id: ([a-z][a-z0-9_-]*)$", field, re.MULTILINE)
            if field_id and "      required: true" in field:
                required.add(field_id.group(1))
        return required


if __name__ == "__main__":
    unittest.main()
