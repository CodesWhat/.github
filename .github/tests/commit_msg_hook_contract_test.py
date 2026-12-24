from pathlib import Path
import os
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts" / "check-commit-msg.sh"

ACCEPTED = [
    "feat(scope): x",
    "fix: x",
    "fix!: x",
    "revert: x",
    "chore(deps/a.b-c): x",
    "Merge branch 'x'",
    "Merge pull request #1 from a/b",
    "Merge remote-tracking branch 'o/x'",
    "fixup! feat: x",
    "squash! feat: x",
    'Revert "feat: x"',
    "Merge tag 'v1.0.0'",
    "Merge commit 'abc1234'",
    "Merge https://github.com/a/b into topic",
    "Merge branches 'a' and 'b'",
    "Merge remote-tracking branches 'o/a' and 'o/b'",
    "Merge tags 'v1' and 'v2'",
    "Merge commits 'abc' and 'def'",
    "amend! feat: x",
    "docs(README): x",
    "fix(go_ci): x",
    "fix(ci,docs): x",
    "fix: handle a:b:c",
    "docs: caf\u00e9 na\u00efve \u00dcber",
    "docs: \u00e9tude",
    "docs: \u65e5\u672c\u8a9e",
    "docs: a \u2192 b",
    "docs: \u201cquoted\u201d \u2018text\u2019",
    "docs: 1\u20132 \u2026 \u20ac5",
    "docs: document \u2610 task markers",
    "docs: explain \u2713 marks",
    "fix: \u2600 sun",
]

EMOJI = [
    "feat: add \U0001F680",
    "feat: \U0001F600 faces",
    "fix: done \u2705",
    "fix: \u2600\ufe0f sun",
    "fix: \u231a watch",
    "fix: \u26a1 fast",
    "fix: last \u27bf",
    "docs: \u2b50 star",
    "docs: \u2b55 circle",
    "docs: info \u2139\ufe0f",
    "\u2728 feat: x",
    "feat(\U0001F680): x",
    "feat: :sparkles: shine",
    "feat: shine :sparkles:",
    "fix: :+1:",
    ":bug: fix: x",
]

REJECTED = [
    "feat: ",
    "Feat: x",
    "wip: x",
    "feat(Bad Scope): x",
    "feat x",
    "feat:x",
]


def run_hook(message, locale=None):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "COMMIT_EDITMSG"
        path.write_text(message, encoding="utf-8")
        env = None if locale is None else {**os.environ, "LC_ALL": locale}
        return subprocess.run(
            ["bash", str(HOOK), str(path)], capture_output=True,
            encoding="utf-8", errors="replace", env=env,
        )


class CommitMsgHookContractTest(unittest.TestCase):
    def test_accepts_valid_subjects(self):
        for subject in ACCEPTED:
            with self.subTest(subject=subject):
                result = run_hook(subject + "\n")
                self.assertEqual(0, result.returncode, result.stderr)

    def test_rejects_invalid_subjects(self):
        for subject in REJECTED:
            with self.subTest(subject=subject):
                result = run_hook(subject + "\n")
                self.assertEqual(1, result.returncode)
                self.assertIn(subject, result.stderr)
                self.assertIn("plain Conventional Commits", result.stderr)

    def test_rejects_emoji_in_any_locale(self):
        for locale in ("C", "en_US.UTF-8"):
            for subject in EMOJI:
                with self.subTest(locale=locale, subject=subject):
                    result = run_hook(subject + "\n", locale)
                    self.assertEqual(1, result.returncode, result.stderr)
                    self.assertIn("emoji aren't allowed", result.stderr)
                    self.assertIn(subject, result.stderr)

    def test_accepts_other_non_ascii_text_in_any_locale(self):
        for locale in ("C", "en_US.UTF-8"):
            for subject in ACCEPTED:
                with self.subTest(locale=locale, subject=subject):
                    result = run_hook(subject + "\n", locale)
                    self.assertEqual(0, result.returncode, result.stderr)

    def test_other_rejections_do_not_blame_emoji(self):
        self.assertNotIn("emoji", run_hook("wip: x\n").stderr)

    def test_rejection_message_shows_scope_is_optional(self):
        stderr = run_hook("wip: x\n").stderr
        self.assertIn("<type>(<optional scope>): <description>", stderr)
        for subject in ("fix: handle empty input", "fix(parser): handle empty input"):
            with self.subTest(subject=subject):
                self.assertIn(subject, stderr)
                result = run_hook(subject + "\n")
                self.assertEqual(0, result.returncode, result.stderr)

    def test_only_first_line_is_checked(self):
        result = run_hook("feat: x\n\nthis body is not a conventional subject\nwip: junk\n")
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
