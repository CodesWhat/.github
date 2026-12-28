from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/starchart-refresh.yml"


def isolated_env(**extra):
    """os.environ minus GIT_* variables. Under a git hook, GIT_DIR and
    GIT_INDEX_FILE point at the real repository, and a throwaway repo's git
    calls would write there instead."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(extra)
    return env


class StarchartRefreshContractTest(unittest.TestCase):
    def test_reusable_workflow_shape_and_narrow_permissions(self):
        workflow = self.read_workflow()

        for expected in (
            "  workflow_call:\n",
            "      branch:\n",
            "        required: true\n",
            "      output-path:\n",
            "        default: docs/assets/star-history.svg\n",
            "      accent:\n",
            "      max-pages:\n",
            "        type: number\n",
            "permissions: {}",
            "    runs-on: ubuntu-26.04",
            "    timeout-minutes: 10",
            "uses: step-security/harden-runner@",
            "egress-policy: block",
            "api.github.com:443",
            "github.com:443",
        ):
            self.assertIn(expected, workflow)

        # contents: write is the whole point of this workflow, but it must be
        # the ONLY elevated scope. A second write scope here would be a
        # commit-back job that can also move issues, releases, or packages.
        job_scopes = re.findall(r"^      (\w[\w-]*): write", workflow, re.MULTILINE)
        self.assertEqual(job_scopes, ["contents"])

    def test_generator_is_embedded_rather_than_fetched_at_run_time(self):
        """The caller pins this file by SHA. Anything resolved at run time
        escapes that pin, so the generator lives inline and the only network
        reads are GitHub's own API."""
        workflow = self.read_workflow()

        self.assertIn("node --input-type=module - <<'GENERATOR'", workflow)
        self.assertIn("application/vnd.github.star+json", workflow)
        self.assertIn("https://api.github.com/", workflow)

        # No second repository checkout, and no curl/wget/npm pulling code in.
        self.assertEqual(workflow.count("actions/checkout@"), 1)
        self.assertNotIn("repository: CodesWhat/.github", workflow)
        for forbidden in ("curl ", "wget ", "npx ", "npm install", "pip install"):
            self.assertNotIn(forbidden, workflow)

    def test_untrusted_input_is_read_from_the_environment(self):
        """Caller-controlled values reach the script as env vars, never as
        ${{ }} interpolated into a shell or JavaScript body."""
        workflow = self.read_workflow()

        for expected in (
            "TARGET_REPO: ${{ github.repository }}",
            "OUTPUT_PATH: ${{ inputs.output-path }}",
            "ACCENT: ${{ inputs.accent }}",
            "MAX_PAGES: ${{ inputs.max-pages }}",
            "TARGET_BRANCH: ${{ inputs.branch }}",
            "const repo = process.env.TARGET_REPO",
            "const out = process.env.OUTPUT_PATH",
            "const accent = process.env.ACCENT",
        ):
            self.assertIn(expected, workflow)

        generator = workflow.split("<<'GENERATOR'", 1)[1].split("GENERATOR", 1)[0]
        self.assertNotIn("${{", generator)

    def test_chart_is_self_contained_with_no_external_references(self):
        """A committed artifact that reaches out at render time would
        reintroduce exactly the silent failure this replaced."""
        workflow = self.read_workflow()

        self.assertIn("<svg xmlns=", workflow)
        self.assertIn('role="img"', workflow)

        # No media query, deliberately. GitHub's theme toggle does not reach
        # one inside an <img>-embedded SVG, so a self-theming file shows a
        # white card to anyone reading GitHub dark with a light OS. Two files
        # and a README <picture> is the mechanism that does follow the toggle.
        self.assertNotIn("prefers-color-scheme", workflow)
        for forbidden in ("<script", "xlink:href", "<foreignObject", "@import"):
            self.assertNotIn(forbidden, workflow)

        for retired_host in ("star-history.com", "warpchart.dev", "goreportcard.com"):
            self.assertNotIn(retired_host, workflow)

    def test_commit_back_is_conditional_and_never_targets_a_protected_branch(self):
        workflow = self.read_workflow()

        # --porcelain, not `git diff`, so a first run with an untracked SVG
        # still commits.
        self.assertIn(
            'git status --porcelain --ignored=matching -- "$OUTPUT_PATH"', workflow
        )
        self.assertNotIn('git diff --quiet -- "$OUTPUT_PATH"', workflow)
        self.assertIn('git push origin "HEAD:$TARGET_BRANCH"', workflow)

        # Under the strict release flow nothing pushes straight to main, so
        # the branch input must stay a caller decision with no default.
        branch_block = workflow.split("      branch:\n", 1)[1].split("      output-path:", 1)[0]
        self.assertNotIn("default:", branch_block)

        for forbidden in ("--force", "--no-verify", "git tag", "gh pr merge"):
            self.assertNotIn(forbidden, workflow)

    def test_a_default_branch_target_is_rejected_before_checkout(self):
        """Omitting a default only prevents omission. A caller can still pass
        main, and on a repo whose ruleset lets the push through that would
        commit straight to the default branch."""
        workflow = self.read_workflow()

        guard = workflow.split("Reject a protected branch", 1)[1].split("- name:", 1)[0]
        for branch in ("main", "master", "HEAD"):
            self.assertIn(branch, guard)
        self.assertIn("exit 1", guard)
        self.assertIn("${TARGET_BRANCH#refs/heads/}", guard)

        # The guard is worthless after the checkout has already happened.
        self.assertLess(
            workflow.index("Reject a protected branch"),
            workflow.index("actions/checkout@"),
        )

    def test_generator_rejects_traversal_and_a_non_positive_page_cap(self):
        """max-pages: 0 previously produced an empty star list, which took the
        'too few stars' exit and reported a clean no-op for a repository that
        actually has stars."""
        workflow = self.read_workflow()

        self.assertIn("relative(workspace, target).startsWith('..')", workflow)
        self.assertIn("isAbsolute(out)", workflow)
        self.assertIn("!Number.isInteger(maxPages) || maxPages < 1", workflow)

        # Truncation must fail rather than publish a partial history.
        self.assertIn("if (pages > maxPages)", workflow)
        self.assertNotIn("Math.min(Math.ceil(total / 100), maxPages)", workflow)
        self.assertNotIn("::warning::capping", workflow)

    def test_an_accent_that_is_not_a_colour_fails_rather_than_drawing_nothing(self):
        """An unset or malformed accent reaches the SVG as stroke="" and
        renders a chart with no line: a green run producing a broken image,
        which is the silent-success shape this whole workflow exists to kill.
        """
        workflow = self.read_workflow()

        self.assertIn("/^#[0-9a-fA-F]{6}$/.test(accent ?? '')", workflow)
        # Required with no default, so a caller cannot inherit someone else's
        # brand colour by forgetting to pass its own.
        accent_block = workflow.split("      accent:\n", 1)[1].split("      max-pages:", 1)[0]
        self.assertIn("required: true", accent_block)
        self.assertNotIn("default:", accent_block)

    def test_both_themes_are_written_and_committed_together(self):
        """A <picture> that gained a fresh light chart and kept a stale dark
        one shows two different histories depending on who is looking, and
        nothing reports it as wrong."""
        workflow = self.read_workflow()

        self.assertIn("writeFileSync(target, light)", workflow)
        self.assertIn("writeFileSync(darkTarget, dark)", workflow)
        self.assertIn('DARK_PATH="${OUTPUT_PATH%.svg}-dark.svg"', workflow)
        self.assertIn('git add -- "$OUTPUT_PATH" "$DARK_PATH"', workflow)
        self.assertIn(
            'git status --porcelain --ignored=matching -- "$OUTPUT_PATH" "$DARK_PATH"',
            workflow,
        )

        # Both derivations strip a .svg suffix, so the input has to have one.
        self.assertIn("!out.endsWith('.svg')", workflow)

    def test_the_documented_trigger_is_a_dispatch_not_a_cron_or_a_release(self):
        """Two ways to get this wrong, and the second one looks right.

        A cron mutates a committed artifact underneath a tag, which 'main is
        the released version' forbids. And `release: [published]` never fires
        at all: GitHub suppresses workflow runs for events caused by
        GITHUB_TOKEN, which is what every repo here publishes releases with,
        so a caller wired that way is green everywhere and refreshes nothing.
        This file told three repos to do exactly that on 2026-08-21 before the
        sockguard lane caught it, so the example is pinned by a test now."""
        workflow = self.read_workflow()

        example = workflow.split("#   on:\n", 1)[1].split("#   permissions:", 1)[0]
        self.assertIn("workflow_dispatch:", example)
        self.assertIn('#         accent: "#49bcfb"', workflow)
        for dead in ("release:", "types: [published]", "cron", "schedule:"):
            self.assertNotIn(dead, example)

    def test_onboarding_doc_recommends_dispatch_not_release_trigger(self):
        doc = (ROOT / "REPOSITORY_ONBOARDING.md").read_text()
        start = doc.index("A repository that still commits a first-party star-history")
        item = " ".join(doc[start:].split("\n### ", 1)[0].split())

        for expected in (
            "workflow_dispatch",
            "integration branch",
            "`actions: write`",
            "`contents: write`",
            "Do not trigger it with `release: [published]`",
        ):
            self.assertIn(expected, item)

        # Any mention of the release trigger must sit inside a prohibition.
        for match in re.finditer(re.escape("`release: [published]`"), item):
            self.assertRegex(item[: match.start()], r"Do not trigger it with $")

    def test_the_suppression_trap_is_documented_not_just_avoided(self):
        """Removing the bad example only stops it being copied from here. The
        reason has to travel with it, or the next person reaches for the
        release trigger from first principles and it fails the same silent
        way."""
        workflow = self.read_workflow()

        for expected in (
            "GITHUB_TOKEN",
            "gh workflow run",
            "workflow_dispatch` and",
            "repository_dispatch",
        ):
            self.assertIn(expected, workflow)

        # The failure mode named, so it reads as a trap rather than a
        # preference: wired that way it lints clean and never runs.
        self.assertIn("refreshes nothing", workflow)

    def test_the_dispatch_snippet_carries_the_permission_it_needs(self):
        """The snippet shipped without `actions: write` and portwing's first
        real cut died on HTTP 403. Creating a dispatch is an Actions API
        write, and `contents: write` does not imply it, so a reader who
        copies the snippet and reasons about permissions from the commit it
        performs gets it wrong. The scope has to be IN the snippet, not
        described somewhere below it."""
        workflow = self.read_workflow()

        lines = workflow.split("\n")
        self.assertIn("#   dispatch-starchart:", lines)
        snippet = []
        for line in lines[lines.index("#   dispatch-starchart:"):]:
            if not line.startswith("#   "):
                break
            snippet.append(line[4:])
        job = "\n".join(snippet)

        self.assertRegex(job, r"(?m)^  permissions:\n(?:    .*\n)*?    actions: write\b")
        self.assertIn("\n  steps:\n    - name: Dispatch starchart refresh\n", job)
        self.assertIn("gh workflow run", job)
        steps = job.split("\n  steps:\n", 1)[1]
        self.assertNotIn("permissions:", steps)

        # And the reason, so nobody trims it back out as redundant.
        self.assertIn("does not imply", workflow)
        self.assertIn("403", workflow)

    def test_the_silent_dispatch_claim_is_recorded_as_refuted(self):
        """`workflow_dispatch` being exempt from GITHUB_TOKEN suppression is
        load-bearing for every cut-dispatched caller in the org. It was
        reported as false on 2026-08-21. Leaving that unrecorded means the
        next agent re-derives the doubt and rips out a working trigger, so
        the evidence lives here."""
        workflow = self.read_workflow()

        self.assertIn("portkey-admin-mcp", workflow)
        self.assertIn("github-actions[bot]", workflow)

        # Naming the evidence is not the same as recording the verdict: a
        # rewrite that keeps both source names and reverses the conclusion
        # passes an evidence-only assertion. Flattened for the same reason
        # the tag-trigger test flattens.
        prose = " ".join(
            line.lstrip("#").strip()
            for line in workflow.split("\n")
            if line.startswith("#")
        )
        self.assertIn("That does not hold:", prose)
        self.assertIn(
            "Suppression and a missing scope look similar and are not", prose
        )
        self.assertIn(
            "exception of `workflow_dispatch` and `repository_dispatch`", prose
        )

    def test_the_tag_push_alternative_is_documented_with_its_own_trap(self):
        """A repo that would rather not widen a PAT scope has a second
        working trigger. Naming it without naming the assertion is how the
        dead `release:` trigger survives next to a live tag trigger, since
        the two read as interchangeable."""
        workflow = self.read_workflow()

        self.assertIn('tags: ["v*"]', workflow)
        # Flattened: the comment wraps, and an assertion that a phrase sits
        # on one line pins the line width rather than the claim.
        prose = " ".join(
            line.lstrip("#").strip()
            for line in workflow.split("\n")
            if line.startswith("#")
        )
        self.assertIn("assert BOTH that the tag trigger is present", prose)
        self.assertIn("`release:` is absent", prose)
        self.assertIn("`github.ref_name` is the tag", prose)
        self.assertIn("pass the integration branch name explicitly as `branch`", prose)

    def test_the_embedded_renderer_names_its_source(self):
        """The same renderer exists here and in ops. Hand-copying is how they
        drift, so the block is generated and says so."""
        workflow = self.read_workflow()

        self.assertIn("// BEGIN GENERATED FROM ops scripts/starchart/render-chart.mjs", workflow)
        self.assertIn("// END GENERATED", workflow)
        self.assertIn("splice-into-workflow.mjs", workflow)
        self.assertLess(
            workflow.index("// BEGIN GENERATED"),
            workflow.index("// END GENERATED"),
        )

    def test_too_few_stars_is_a_clean_exit_not_a_failure(self):
        """A young repo having one star is a real state, not a broken build.
        Reporting red there trains people to ignore the signal."""
        workflow = self.read_workflow()

        self.assertIn("if (stars.length < 2)", workflow)
        self.assertIn("process.exit(0)", workflow)
        self.assertNotIn("process.exit(1)", workflow)
        self.assertNotIn("process.exit(2)", workflow)

    def test_embedded_generator_is_valid_javascript(self):
        """This workflow never runs in this repository, so a syntax error in
        the heredoc would first surface in a consumer's scheduled job. Parse
        it here instead."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not available")

        source = self.read_generator()
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "generator.mjs"
            script.write_text(source)
            result = subprocess.run(
                [node, "--check", str(script)],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_api_helper_retries_transient_failures_and_bounds_each_request(self):
        workflow = self.read_workflow()
        for expected in (
            "AbortSignal.timeout(REQUEST_TIMEOUT_MS)",
            "const REQUEST_TIMEOUT_MS = 15000",
            "const MAX_ATTEMPTS = 4",
            "const FETCH_BUDGET_MS = 7 * 60 * 1000",
            "const MAX_BACKOFF_MS = 30000",
        ):
            self.assertIn(expected, workflow)

    def test_generator_recovers_from_a_transient_5xx_or_429(self):
        for status in (502, 429):
            with self.subTest(status=status):
                result = self.run_generator(
                    [self.repo_reply(2), {"status": status}, self.stars_reply()]
                )
                self.assertEqual(result["code"], 0, result["stderr"])
                self.assertEqual(len(result["fetches"]), 3)
                self.assertEqual(len(result["sleeps"]), 1)
                self.assertTrue(result["svgs"])

    def test_generator_waits_out_a_rate_limit(self):
        reply = {"status": 403, "headers": {"retry-after": "7"}}
        result = self.run_generator([self.repo_reply(2), reply, self.stars_reply()])
        self.assertEqual(result["code"], 0, result["stderr"])
        self.assertEqual(result["sleeps"], [7000])

        reset = {
            "status": 403,
            "headers": {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "__SOON__"},
        }
        result = self.run_generator([self.repo_reply(2), reset, self.stars_reply()])
        self.assertEqual(result["code"], 0, result["stderr"])
        self.assertEqual(len(result["sleeps"]), 1)
        self.assertGreater(result["sleeps"][0], 1000)

    def test_generator_backs_off_exponentially_between_attempts(self):
        result = self.run_generator(
            [self.repo_reply(2), {"status": 500}, {"status": 503}, self.stars_reply()]
        )
        self.assertEqual(result["code"], 0, result["stderr"])
        self.assertEqual(result["sleeps"], [1000, 2000])

    def test_generator_aborts_a_hung_request_on_the_deadline(self):
        result = self.run_generator([self.repo_reply(2), {"hang": True}, self.stars_reply()])
        self.assertEqual(result["code"], 0, result["stderr"])
        self.assertEqual(result["timeouts"][0], 15000)
        self.assertEqual(len(result["fetches"]), 3)

    def test_generator_exits_nonzero_when_retries_are_exhausted(self):
        result = self.run_generator([self.repo_reply(2)] + [{"status": 502}] * 4)
        self.assertNotEqual(result["code"], 0)
        self.assertEqual(len(result["fetches"]), 5)
        self.assertIn("stargazers?per_page=100&page=1", result["stderr"])
        self.assertIn("502", result["stderr"])
        self.assertEqual(result["svgs"], [])

    def test_generator_fails_at_once_on_a_permanent_client_error(self):
        for status in (404, 401, 403):
            with self.subTest(status=status):
                result = self.run_generator([{"status": status}])
                self.assertNotEqual(result["code"], 0)
                self.assertEqual(len(result["fetches"]), 1)
                self.assertEqual(result["sleeps"], [])
                self.assertIn(str(status), result["stderr"])
                self.assertIn("https://api.github.com/repos/o/r", result["stderr"])
                self.assertEqual(result["svgs"], [])

    def test_commit_step_rebases_and_retries_a_rejected_push(self):
        step = self.read_workflow().split("Commit the chart only when it actually changed", 1)[1]
        self.assertIn('git push origin "HEAD:$TARGET_BRANCH"', step)
        self.assertRegex(step, r"for attempt in 1 2 3; do")
        # inputs.branch may be fully qualified; the remote-tracking ref may not.
        self.assertIn('short_branch="${TARGET_BRANCH#refs/heads/}"', step)
        self.assertIn('git fetch --depth=50 origin "+refs/heads/$short_branch:refs/remotes/origin/$short_branch"', step)
        self.assertIn('git rebase "origin/$short_branch"', step)
        self.assertNotIn('origin/$TARGET_BRANCH', step)
        self.assertLess(step.index("for attempt in"), step.index("git push origin"))
        self.assertLess(step.index("git rebase"), step.index("could not push the chart"))
        self.assertIn("exit 1", step.split("could not push the chart", 1)[1])

    def test_commit_step_fails_when_git_status_fails(self):
        def setup(repo, git):
            self.write_charts(repo)
            (repo / ".git/index").write_text("not an index")

        result = self.run_commit_step(setup)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("chart unchanged", result.stdout)

    def test_commit_step_fails_when_the_chart_is_gitignored(self):
        for pattern in ("*.svg", "docs/assets/", "docs/", "*-dark.svg"):
            with self.subTest(pattern=pattern):
                def setup(repo, git, pattern=pattern):
                    (repo / ".gitignore").write_text(pattern + "\n")
                    git("add", ".gitignore")
                    git("commit", "-q", "-m", "ignore")
                    self.write_charts(repo)

                result = self.run_commit_step(setup)
                output = result.stdout + result.stderr
                self.assertEqual(1, result.returncode, output)
                self.assertIn("::error::", output)
                self.assertIn("docs/assets/star-history.svg", output)
                self.assertIn("gitignored", output)
                self.assertNotIn("chart unchanged", output)

    def test_commit_step_leaves_a_tracked_chart_in_an_ignored_directory_alone(self):
        def setup(repo, git):
            self.write_charts(repo)
            git("add", "docs")
            git("commit", "-q", "-m", "chart")
            (repo / ".gitignore").write_text("docs/\n")
            git("add", ".gitignore")
            git("commit", "-q", "-m", "ignore")

        result = self.run_commit_step(setup)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("::notice::chart unchanged; nothing to commit", result.stdout)

    @staticmethod
    def write_charts(repo):
        (repo / "docs/assets").mkdir(parents=True, exist_ok=True)
        for name in ("star-history.svg", "star-history-dark.svg"):
            (repo / "docs/assets" / name).write_text("<svg/>\n")

    def run_commit_step(self, setup):
        """Run the real commit step in a throwaway repo with no remote."""
        step = self.read_workflow().split(
            "      - name: Commit the chart only when it actually changed\n", 1
        )[1]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = isolated_env(
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_SYSTEM=os.devnull,
                OUTPUT_PATH="docs/assets/star-history.svg",
                TARGET_BRANCH="dev/v1",
            )

            def git(*args):
                subprocess.run(
                    ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                    cwd=repo, env=env, check=True, capture_output=True,
                )

            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "start")
            setup(repo, git)
            return subprocess.run(
                ["bash", "-c", script], cwd=repo, env=env, capture_output=True, text=True
            )

    @staticmethod
    def repo_reply(count):
        return {"status": 200, "body": {"stargazers_count": count}}

    @staticmethod
    def stars_reply():
        return {
            "status": 200,
            "body": [
                {"starred_at": "2024-01-01T00:00:00Z"},
                {"starred_at": "2024-06-01T00:00:00Z"},
            ],
        }

    def run_generator(self, replies):
        """Run the extracted generator under node with fetch, timers and the
        abort deadline mocked, in a scratch workspace. Returns exit code,
        stderr, and what the mocks saw."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not available")

        soon = str(int(__import__("time").time()) + 5)
        for reply in replies:
            for key, value in reply.get("headers", {}).items():
                if value == "__SOON__":
                    reply["headers"][key] = soon

        preamble = """
const __replies = JSON.parse(process.env.MOCK_REPLIES)
const __log = { fetches: [], sleeps: [], timeouts: [] }
const __realTimeout = AbortSignal.timeout.bind(AbortSignal)
AbortSignal.timeout = (ms) => { __log.timeouts.push(ms); return __realTimeout(40) }
globalThis.setTimeout = (fn, ms) => { __log.sleeps.push(ms); queueMicrotask(fn); return 0 }
Math.random = () => 0
globalThis.fetch = (url, init) => {
  __log.fetches.push(String(url))
  const reply = __replies.shift()
  if (!reply) return Promise.reject(new Error('unexpected extra fetch'))
  if (reply.hang) {
    // AbortSignal.timeout timers are unref'd, so hold the loop open until it fires.
    const keepAlive = setInterval(() => {}, 1000)
    return new Promise((_, reject) =>
      init.signal.addEventListener('abort', () => {
        clearInterval(keepAlive)
        reject(init.signal.reason)
      }))
  }
  const headers = new Headers(reply.headers ?? {})
  return Promise.resolve({
    ok: reply.status >= 200 && reply.status < 300,
    status: reply.status,
    statusText: 'mock',
    headers,
    json: async () => reply.body,
  })
}
process.on('exit', () => process.stdout.write('__LOG__' + JSON.stringify(__log)))
"""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            workspace.mkdir()
            script = Path(tmp) / "generator.mjs"
            script.write_text(preamble + self.read_generator())
            env = {
                "PATH": os.environ.get("PATH", ""),
                "TARGET_REPO": "o/r",
                "OUTPUT_PATH": "out/chart.svg",
                "ACCENT": "#aabbcc",
                "MAX_PAGES": "100",
                "GITHUB_API_TOKEN": "x",
                "GITHUB_WORKSPACE": str(workspace),
                "MOCK_REPLIES": json.dumps(replies),
            }
            proc = subprocess.run(
                [node, str(script)],
                capture_output=True,
                text=True,
                check=False,
                env=env,
                timeout=60,
            )
            svgs = sorted(str(p.name) for p in workspace.rglob("*.svg"))

        self.assertIn("__LOG__", proc.stdout, proc.stderr)
        log = json.loads(proc.stdout.rsplit("__LOG__", 1)[1])
        log.update(code=proc.returncode, stderr=proc.stderr, svgs=svgs)
        return log

    def test_workflow_pins_actions_and_is_run_by_standards_validation(self):
        workflow = self.read_workflow()
        actions = re.findall(r"^\s+uses: ([^\s#]+)", workflow, re.MULTILINE)

        self.assertTrue(actions)
        for action in actions:
            self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$")

        validation = (ROOT / ".github/workflows/standards-validation.yml").read_text()
        self.assertIn("starchart_refresh_contract_test.py", validation)

    def read_workflow(self):
        self.assertTrue(WORKFLOW.is_file(), f"missing workflow: {WORKFLOW}")
        return WORKFLOW.read_text()

    def read_generator(self):
        """Recover the generator exactly as the shell will see it: YAML strips
        the run block's base indentation, so a heredoc body that only looks
        right in the file can still reach node malformed."""
        workflow = self.read_workflow()
        opener = "node --input-type=module - <<'GENERATOR'\n"
        self.assertIn(opener, workflow)

        indent = " " * (len(workflow.split(opener)[0].rsplit("\n", 1)[-1]))
        self.assertTrue(indent, "expected the run block to be indented")

        body = workflow.split(opener, 1)[1].split(f"\n{indent}GENERATOR", 1)[0]
        return "\n".join(
            line[len(indent):] if line.startswith(indent) else line
            for line in body.split("\n")
        )


if __name__ == "__main__":
    unittest.main()
