"""Run shellcheck over the run blocks of every tracked composite action.

actionlint does not read action.yml files, so this covers the gap. Each
`runs.steps[].run` block with a bash or sh shell goes to shellcheck on stdin,
with `${{ ... }}` expressions swapped for same-length placeholder characters
the way actionlint does it.

Usage: lint_composite_actions.py [repository-root]
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

SHELLS = ("bash", "sh")
# A }} inside a single-quoted string doesn't close the expression. A doubled ''
# escape reads as two adjacent strings, so it needs no case of its own.
EXPRESSION = re.compile(r"\$\{\{(?:[^'}]|'[^']*'|\}(?!\}))*\}\}")
PARSE_YAML = (
    "require 'yaml'; require 'json'; "
    "puts JSON.generate(YAML.safe_load(File.read(ARGV[0]), aliases: true))"
)


def git_env():
    """Environment without git's repo-local variables (GIT_DIR, GIT_INDEX_FILE, ...)."""
    names = subprocess.check_output(
        ["git", "rev-parse", "--local-env-vars"], text=True, env=os.environ.copy(),
    ).split()
    return {key: value for key, value in os.environ.items() if key not in names}


def action_files(root, env):
    listing = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "-z", "--", "actions"], env=env,
    )
    paths = [Path(os.fsdecode(raw)) for raw in listing.split(b"\0") if raw]
    return sorted(p for p in paths if p.name in ("action.yml", "action.yaml"))


def load_yaml(path):
    result = subprocess.run(
        ["ruby", "-e", PARSE_YAML, "--", str(path)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise ValueError("cannot parse YAML: " + result.stderr.strip())
    return json.loads(result.stdout)


def mask_expressions(script):
    """Replace each ${{ ... }} with underscores of the same length, keeping newlines."""
    return EXPRESSION.sub(
        lambda match: re.sub(r"[^\n]", "_", match.group(0)), script,
    )


def step_label(index, step):
    label = "step {0}".format(index + 1)
    name = step.get("name") or step.get("id")
    return "{0} ({1})".format(label, name) if name else label


def shellcheck(shell, script):
    return subprocess.run(
        ["shellcheck", "--shell", shell, "--format", "gcc", "-"],
        input=script, capture_output=True, text=True,
    )


def lint_action(rel, document):
    """Return a list of problem strings for one parsed action file."""
    problems = []
    runs = document.get("runs") if isinstance(document, dict) else None
    if not isinstance(runs, dict) or runs.get("using") != "composite":
        return ["{0}: not a composite action (runs.using must be composite)".format(rel)]
    steps = runs.get("steps")
    if not isinstance(steps, list) or not steps:
        return ["{0}: composite action has no steps".format(rel)]
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or "run" not in step:
            continue
        where = "{0}: {1}".format(rel, step_label(index, step))
        shell = step.get("shell")
        if not isinstance(shell, str) or not shell.strip():
            problems.append("{0}: run step has no shell".format(where))
            continue
        if shell.strip() not in SHELLS:
            problems.append(
                "{0}: unsupported shell {1!r} (use bash or sh)".format(where, shell)
            )
            continue
        script = step["run"]
        if not isinstance(script, str):
            problems.append("{0}: run is not a string".format(where))
            continue
        result = shellcheck(shell.strip(), mask_expressions(script))
        if result.returncode != 0:
            detail = (result.stdout + result.stderr).strip().replace("\n", "\n    ")
            problems.append("{0}: shellcheck findings\n    {1}".format(where, detail))
    return problems


def main(argv):
    env = git_env()
    top = argv[1] if len(argv) > 1 else "."
    root = Path(subprocess.check_output(
        ["git", "-C", top, "rev-parse", "--show-toplevel"], text=True, env=env,
    ).strip())
    if shutil.which("shellcheck") is None:
        print("shellcheck is not installed", file=sys.stderr)
        return 1
    files = action_files(root, env)
    if not files:
        print("no tracked action.yml files found under actions/", file=sys.stderr)
        return 1
    problems = []
    for rel in files:
        try:
            document = load_yaml(root / rel)
        except ValueError as error:
            problems.append("{0}: {1}".format(rel, error))
            continue
        problems.extend(lint_action(rel, document))
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print("linted {0} composite action file(s)".format(len(files)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
