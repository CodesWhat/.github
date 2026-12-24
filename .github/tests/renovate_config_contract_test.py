import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class RenovateConfigContractTest(unittest.TestCase):
    def read_config(self):
        with (ROOT / "renovate-config.json").open() as config_file:
            return json.load(config_file)

    def test_gomod_updates_are_tidied(self):
        """Renovate writes the new go.sum hashes and leaves the superseded
        ones in place. `go build` tolerates that, because go.sum only has to
        be sufficient — so the break lands later, in the GoReleaser gate,
        whose `go mod tidy` removes the stale lines and dirties the tree
        against a clean-tree assertion. Measured on sockguard #343, where a
        go-containerregistry 0.21.8 to 0.21.9 bump pulled a transitive
        golang.org/x/net 0.57 to 0.58 and go.sum ended up carrying all four.

        Every Go repo in the org consumes this preset and none sets its own
        `postUpdateOptions`, so removing this reintroduces the failure on
        every future transitive bump, in a job that names neither Renovate
        nor go.sum."""
        config = self.read_config()

        self.assertIn("gomodTidy", config.get("postUpdateOptions", []))

    def test_portwing_lock_maintenance_is_disabled_exactly(self):
        config = self.read_config()

        matches = [
            rule
            for rule in config.get("packageRules", [])
            if rule.get("matchRepositories") == ["CodesWhat/portwing"]
        ]

        self.assertEqual(1, len(matches))
        self.assertEqual(["npm"], matches[0].get("matchManagers"))
        self.assertEqual(["lockFileMaintenance"], matches[0].get("matchUpdateTypes"))
        self.assertIs(matches[0].get("enabled"), False)

    def test_vite_majors_stay_in_the_ecosystem_group(self):
        """separateMajorMinor beats groupName, so left at its default the
        majors leave for their own major-vite-ecosystem PR. Renovate rejects
        it next to matchUpdateTypes."""
        rules = [
            rule
            for rule in self.read_config().get("packageRules", [])
            if rule.get("groupSlug") == "vite-ecosystem"
        ]

        self.assertEqual(1, len(rules))
        self.assertIs(rules[0].get("separateMajorMinor"), False)
        self.assertNotIn("matchUpdateTypes", rules[0])

    def test_release_age_survives_best_practices_npm_rule(self):
        """config:best-practices extends security:minimumReleaseAgeNpm, which
        sets npm to 3 days in a packageRule. A packageRule beats the top-level
        minimumReleaseAge, so the 14-day hold has to be a packageRule too, or
        npm updates go out after 3 days (portwing #588, 2026-12-07)."""
        config = self.read_config()

        self.assertIn("config:best-practices", config.get("extends", []))
        self.assertEqual("14 days", config.get("minimumReleaseAge"))
        holds = [
            rule
            for rule in config.get("packageRules", [])
            if rule.get("minimumReleaseAge") == "14 days"
        ]

        self.assertEqual(1, len(holds))
        hold = holds[0]
        self.assertEqual(
            ["major", "minor", "patch"], sorted(hold.get("matchUpdateTypes", []))
        )
        self.assertEqual("strict", hold.get("internalChecksFilter"))
        unscoped = {
            "matchDatasources",
            "matchManagers",
            "matchPackageNames",
            "matchRepositories",
            "matchDepTypes",
        }
        self.assertFalse(unscoped & hold.keys())
        for rule in config.get("packageRules", []):
            if rule is not hold:
                self.assertNotIn("minimumReleaseAge", rule)
        self.assertEqual(
            "0 days", config["vulnerabilityAlerts"].get("minimumReleaseAge")
        )

    def test_digest_updates_do_not_wait_forever_for_a_timestamp(self):
        """Digest updates often arrive without a release timestamp, and the
        default timestamp-required behaviour then holds them forever under a
        minimumReleaseAge (portwing #556, 2026-12-08). timestamp-optional
        keeps the age check wherever a timestamp exists."""
        config = self.read_config()

        rules = [
            rule
            for rule in config.get("packageRules", [])
            if "minimumReleaseAgeBehaviour" in rule
        ]

        self.assertEqual(1, len(rules))
        self.assertEqual(
            ["digest", "pinDigest"], sorted(rules[0].get("matchUpdateTypes", []))
        )
        self.assertEqual(
            "timestamp-optional", rules[0]["minimumReleaseAgeBehaviour"]
        )
        self.assertNotIn("minimumReleaseAge", rules[0])

    def test_validation_runs_this_contract(self):
        command = "python3 .github/tests/renovate_config_contract_test.py"
        validation = (ROOT / "scripts/validate.sh").read_text()
        workflow = (ROOT / ".github/workflows/standards-validation.yml").read_text()

        self.assertEqual(1, validation.count(command))
        self.assertEqual(1, workflow.count(command))


if __name__ == "__main__":
    unittest.main()
