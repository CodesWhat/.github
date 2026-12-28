#!/usr/bin/env python3
"""Compare select_artifacts.matches with minimatch 10.2.6 on seeded pairs.

Patterns and names come from the same grammar the Atheris target uses. One
long-lived node process answers batches of pairs. A SelectionError is an
allowed refusal and is counted. Any accepted pattern where the booleans differ,
or where the port returns something that is not a boolean, is a failure, printed
with the seed, pattern and name. Pairs that hang or throw in either
implementation are skipped and counted, and the run fails if the refusal share
is so large that it could have gone vacuous.
"""

import argparse
import json
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time

import harness

harness.add_module_paths()

import select_artifacts  # noqa: E402

NODE_SCRIPT = Path(__file__).resolve().parent / "minimatch_batch.js"
EXPECTED_MINIMATCH = "10.2.6"


class PairTimeout(Exception):
    pass


class Minimatch(object):
    """A long-lived node process that evaluates batches of pairs."""

    def __init__(self, node):
        self.node = node
        self.process = None
        self.lines = None
        self.start()

    def start(self):
        self.process = subprocess.Popen(
            [self.node, str(NODE_SCRIPT)],
            cwd=str(NODE_SCRIPT.parent),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self.lines = queue.Queue()
        threading.Thread(
            target=self.pump, args=(self.process, self.lines), daemon=True
        ).start()

    @staticmethod
    def pump(process, lines):
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
        if self.process is not None:
            self.process.wait()

    def restart(self):
        self.stop()
        self.start()

    def run(self, pairs, timeout):
        """Return a list of True, False or None, or None on timeout or crash."""
        try:
            self.process.stdin.write(json.dumps(pairs) + "\n")
            self.process.stdin.flush()
            line = self.lines.get(timeout=timeout)
        except (queue.Empty, BrokenPipeError, OSError):
            self.restart()
            return None
        if line is None:
            self.restart()
            return None
        results = json.loads(line)
        if len(results) != len(pairs):
            raise RuntimeError("minimatch returned the wrong number of results")
        return results


def installed_version(node):
    script = "console.log(require('minimatch/package.json').version)"
    result = subprocess.run(
        [node, "-e", script],
        cwd=str(NODE_SCRIPT.parent),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def on_alarm(_signal, _frame):
    raise PairTimeout()


def python_result(pattern, name, limit):
    """True or False, "refused", or "slow" when the port exceeds limit seconds."""
    signal.setitimer(signal.ITIMER_REAL, limit)
    try:
        return select_artifacts.matches(name, pattern)
    except select_artifacts.SelectionError:
        return "refused"
    except PairTimeout:
        return "slow"
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def run(seed, pairs, batch_size, batch_timeout, pair_limit, node, allow_slash,
        deadline=None):
    stats = {
        "seed": seed,
        "pairs": 0,
        "refused": 0,
        "slow_python": 0,
        "node_error": 0,
        "node_hang": 0,
        "compared": 0,
        "matched": 0,
        "mismatches": [],
        "truncated": False,
    }
    signal.signal(signal.SIGALRM, on_alarm)
    minimatch = Minimatch(node)
    try:
        generator = harness.seeded_pairs(seed, pairs, allow_slash)
        while stats["pairs"] < pairs:
            if deadline is not None and time.monotonic() > deadline:
                stats["truncated"] = True
                break
            batch = []
            for pattern, name in generator:
                batch.append((pattern, name))
                if len(batch) == batch_size:
                    break
            if not batch:
                break
            stats["pairs"] += len(batch)
            ours = [python_result(p, n, pair_limit) for p, n in batch]
            comparable = [i for i, value in enumerate(ours) if isinstance(value, bool)]
            stats["refused"] += sum(1 for value in ours if value == "refused")
            stats["slow_python"] += sum(1 for value in ours if value == "slow")
            for (pattern, name), value in zip(batch, ours):
                if not isinstance(value, bool) and value not in ("refused", "slow"):
                    stats["mismatches"].append(
                        {
                            "seed": seed,
                            "pattern": pattern,
                            "name": name,
                            "port": repr(value),
                            "minimatch": None,
                        }
                    )
            theirs = {}
            if comparable:
                sent = [list(batch[i]) for i in comparable]
                results = minimatch.run(sent, batch_timeout)
                if results is None:
                    # Isolate the hanging pair by retrying one at a time.
                    for index in comparable:
                        single = minimatch.run([list(batch[index])], pair_limit)
                        if single is None:
                            stats["node_hang"] += 1
                        else:
                            theirs[index] = single[0]
                else:
                    theirs = dict(zip(comparable, results))
            for index in comparable:
                if index not in theirs:
                    continue
                if theirs[index] is None:
                    stats["node_error"] += 1
                    continue
                stats["compared"] += 1
                stats["matched"] += 1 if ours[index] else 0
                if theirs[index] != ours[index]:
                    pattern, name = batch[index]
                    stats["mismatches"].append(
                        {
                            "seed": seed,
                            "pattern": pattern,
                            "name": name,
                            "port": ours[index],
                            "minimatch": theirs[index],
                        }
                    )
    finally:
        minimatch.stop()
    return stats


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--pairs", type=int, default=20000)
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--batch-timeout", type=float, default=20.0)
    parser.add_argument("--pair-limit", type=float, default=5.0)
    parser.add_argument("--max-refusal-share", type=float, default=0.25)
    parser.add_argument("--max-skip-share", type=float, default=0.05)
    parser.add_argument("--min-match-share", type=float, default=0.02)
    parser.add_argument("--node", default="node")
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=None,
        help="stop early after this long; the run reports how many pairs it did",
    )
    parser.add_argument(
        "--slash-names",
        action="store_true",
        help="also generate names containing '/', which GitHub forbids in "
        "artifact names and which the port never matches by design",
    )
    args = parser.parse_args(argv)

    version = installed_version(args.node)
    if version != EXPECTED_MINIMATCH:
        print(
            "differential: expected minimatch {0}, found {1}".format(
                EXPECTED_MINIMATCH, version
            ),
            file=sys.stderr,
        )
        return 2

    print("differential: seed={0} pairs={1} minimatch={2}".format(
        args.seed, args.pairs, version
    ), flush=True)
    started = time.monotonic()
    stats = run(
        args.seed,
        args.pairs,
        args.batch_size,
        args.batch_timeout,
        args.pair_limit,
        args.node,
        args.slash_names,
        None if args.max_seconds is None else started + args.max_seconds,
    )
    total = max(stats["pairs"], 1)
    skipped = stats["slow_python"] + stats["node_error"] + stats["node_hang"]
    refusal_share = stats["refused"] / total
    skip_share = skipped / total
    match_share = stats["matched"] / max(stats["compared"], 1)
    print(
        "differential: pairs={pairs} compared={compared} true={matched} "
        "refused={refused} slow_python={slow_python} node_error={node_error} "
        "node_hang={node_hang} mismatches={mm} seconds={sec:.1f}".format(
            mm=len(stats["mismatches"]), sec=time.monotonic() - started, **stats
        )
    )
    print(
        "differential: refusal_share={0:.3f} skip_share={1:.3f} "
        "true_share={2:.3f}".format(refusal_share, skip_share, match_share)
    )
    failed = False
    for mismatch in stats["mismatches"][:20]:
        print("MISMATCH " + json.dumps(mismatch, ensure_ascii=True))
        failed = True
    if stats["mismatches"]:
        failed = True
    if stats["truncated"]:
        print("differential: stopped at the time limit after {0} of {1} pairs".format(
            stats["pairs"], args.pairs))
    elif stats["pairs"] != args.pairs:
        print("differential: ran {0} of {1} pairs".format(stats["pairs"], args.pairs))
        failed = True
    if refusal_share > args.max_refusal_share:
        print("differential: refusal share {0:.3f} exceeds {1}".format(
            refusal_share, args.max_refusal_share))
        failed = True
    if skip_share > args.max_skip_share:
        print("differential: skip share {0:.3f} exceeds {1}".format(
            skip_share, args.max_skip_share))
        failed = True
    if match_share < args.min_match_share:
        print("differential: true share {0:.3f} is below {1}".format(
            match_share, args.min_match_share))
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
