from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "security-scorecard.yml"

# Names only: Renovate moves the SHAs, and the test checks each one is pinned.
ACTIONS = [
    "actions/checkout",
    "github/codeql-action/upload-sarif",
    "ossf/scorecard-action",
    "step-security/harden-runner",
]


class SecurityScorecardContractTest(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_triggers_exclude_pull_requests(self):
        triggers = self.text.split("\npermissions:", 1)[0]

        for expected in ("  push:\n", "      - main\n", "  branch_protection_rule:\n",
                         "  schedule:\n", "  workflow_dispatch:\n"):
            self.assertIn(expected, triggers)
        self.assertNotIn("pull_request", triggers.replace("branch_protection_rule", ""))
        self.assertNotIn("pull_request_target", self.text)

    def test_permissions_are_empty_at_top_and_minimal_on_the_job(self):
        self.assertRegex(self.text, r"(?m)^permissions: \{\}$")
        job = self.text.split("\njobs:\n", 1)[1]
        for expected in (
            "      actions: read",
            "      contents: read",
            "      security-events: write",
            "      id-token: write",
        ):
            self.assertIn(expected, job)
        self.assertEqual(4, len(re.findall(r"(?m)^      [a-z-]+: (?:read|write)", job)))
        self.assertIn("runs-on: ubuntu-24.04", job)
        self.assertIn("timeout-minutes:", job)
        self.assertIn("concurrency:", self.text)

    def test_only_the_expected_actions_run_and_each_is_pinned(self):
        uses = re.findall(r"(?m)^\s+uses: ([^@\s]+)@[0-9a-f]{40} # v\S+$", self.text)

        self.assertEqual(ACTIONS, sorted(uses))
        self.assertEqual(len(ACTIONS), len(re.findall(r"(?m)^\s+uses:", self.text)))

    def test_job_stays_publishable(self):
        job = self.text.split("\njobs:\n", 1)[1]

        self.assertNotRegex(job, r"(?m)^\s+run:")
        self.assertNotRegex(job, r"(?m)^    env:")
        self.assertNotRegex(job, r"(?m)^    defaults:")
        self.assertNotRegex(self.text, r"(?m)^env:")
        self.assertIn("publish_results: true", job)
        self.assertIn("egress-policy: block", job)
        self.assertIn("persist-credentials: false", job)
        for endpoint in ("api.scorecard.dev:443", "fulcio.sigstore.dev:443",
                         "rekor.sigstore.dev:443", "api.github.com:443"):
            self.assertIn(endpoint, job)


if __name__ == "__main__":
    unittest.main()
