import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "lint_composite_actions.py"
VALIDATE = ROOT / "scripts" / "validate.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "standards-validation.yml"

HAVE_SHELLCHECK = shutil.which("shellcheck") is not None
NEEDS_SHELLCHECK = unittest.skipUnless(
    HAVE_SHELLCHECK or os.environ.get("CI"),
    "shellcheck is not installed (required when CI is set)",
)


def git_env():
    names = subprocess.check_output(
        ["git", "rev-parse", "--local-env-vars"], text=True, env=os.environ.copy(),
    ).split()
    return {key: value for key, value in os.environ.items() if key not in names}


def composite(run, shell="bash"):
    lines = [
        "name: Fixture",
        "description: Fixture action",
        "runs:",
        "  using: composite",
        "  steps:",
        "    - name: Fixture step",
    ]
    if shell is not None:
        lines.append("      shell: {0}".format(shell))
    lines.append("      run: |")
    lines.extend("        " + line for line in run.splitlines())
    return "\n".join(lines) + "\n"


class CompositeActionLintContractTest(unittest.TestCase):
    def lint(self, root):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(root)],
            capture_output=True, text=True, env=git_env(),
        )

    def repo_with(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = git_env()
        subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
        return root

    @NEEDS_SHELLCHECK
    def test_real_actions_pass(self):
        result = self.lint(ROOT)

        self.assertEqual(0, result.returncode, result.stderr)

    @NEEDS_SHELLCHECK
    def test_clean_run_block_with_expressions_passes(self):
        run = 'echo "${{ inputs.value }}"\ncd "$HOME" || exit 1'
        root = self.repo_with({"actions/ok/action.yml": composite(run)})

        result = self.lint(root)

        self.assertEqual(0, result.returncode, result.stderr)

    @NEEDS_SHELLCHECK
    def test_quoted_closing_braces_do_not_end_an_expression(self):
        run = "echo ${{ contains('}}', 'x') }}\necho ${{ format('it''s }} {0}', 1) }}"
        root = self.repo_with({"actions/ok/action.yml": composite(run)})

        result = self.lint(root)

        self.assertEqual(0, result.returncode, result.stderr)

    @NEEDS_SHELLCHECK
    def test_unquoted_expansions_fail_and_name_the_file(self):
        run = "echo $1\ncd $x"
        root = self.repo_with({"actions/bad/action.yml": composite(run)})

        result = self.lint(root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("actions/bad/action.yml", result.stderr)
        self.assertIn("Fixture step", result.stderr)
        self.assertIn("SC2086", result.stderr)

    @NEEDS_SHELLCHECK
    def test_missing_shell_fails(self):
        root = self.repo_with({"actions/none/action.yml": composite("true", shell=None)})

        result = self.lint(root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("actions/none/action.yml", result.stderr)
        self.assertIn("no shell", result.stderr)

    @NEEDS_SHELLCHECK
    def test_unsupported_shell_fails(self):
        root = self.repo_with({"actions/py/action.yml": composite("print(1)", shell="python")})

        result = self.lint(root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("unsupported shell", result.stderr)

    @NEEDS_SHELLCHECK
    def test_non_composite_action_fails(self):
        node = "name: Node\ndescription: x\nruns:\n  using: node24\n  main: index.js\n"
        root = self.repo_with({"actions/node/action.yml": node})

        result = self.lint(root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("not a composite action", result.stderr)

    @NEEDS_SHELLCHECK
    def test_repository_without_actions_fails(self):
        root = self.repo_with({"README.md": "# nothing\n"})

        result = self.lint(root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("no tracked action.yml", result.stderr)

    @NEEDS_SHELLCHECK
    def test_untracked_actions_are_not_linted(self):
        root = self.repo_with({"actions/ok/action.yml": composite("true")})
        bad = root / "actions" / "bad"
        bad.mkdir()
        (bad / "action.yml").write_text(composite("echo $1"), encoding="utf-8")

        result = self.lint(root)

        self.assertEqual(0, result.returncode, result.stderr)

    def test_missing_shellcheck_fails(self):
        root = self.repo_with({"actions/ok/action.yml": composite("true")})
        env = git_env()
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        for name in ("git", "ruby"):
            found = shutil.which(name)
            os.symlink(found, os.path.join(empty.name, name))
        env["PATH"] = empty.name

        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(root)],
            capture_output=True, text=True, env=env,
        )

        self.assertNotEqual(0, result.returncode)
        self.assertIn("shellcheck is not installed", result.stderr)

    def test_validation_wiring_runs_the_linter(self):
        validate = VALIDATE.read_text(encoding="utf-8")
        workflow = WORKFLOW.read_text(encoding="utf-8")

        self.assertEqual(1, validate.count("python3 scripts/lint_composite_actions.py"))
        self.assertIn("command -v shellcheck", validate)
        self.assertEqual(1, workflow.count("python3 scripts/lint_composite_actions.py"))
        self.assertLess(
            workflow.index("actionlint\" -color"),
            workflow.index("python3 scripts/lint_composite_actions.py"),
        )

    def test_zizmor_covers_workflows_and_composite_actions(self):
        validate = VALIDATE.read_text(encoding="utf-8")
        workflow = WORKFLOW.read_text(encoding="utf-8")
        step = workflow.split("      - name: Validate workflows with zizmor\n", 1)[1]
        step = step.split("\n  codeql:\n", 1)[0]

        self.assertIn("zizmor --no-online-audits .github/workflows/ actions/", validate)
        self.assertRegex(step, r"(?m)^          collect: default$")
        self.assertRegex(step, r"(?m)^          inputs: \.github/workflows/ actions/$")
        self.assertRegex(step, r"(?m)^          online-audits: false$")
        self.assertRegex(step, r"(?m)^          advanced-security: false$")
        self.assertIsNone(re.search(r"collect: workflows", step))


if __name__ == "__main__":
    unittest.main()
