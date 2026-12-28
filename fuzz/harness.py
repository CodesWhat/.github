"""Fuzz logic for the quality-report contract parser and artifact selector.

Everything here takes bytes or a seeded random source and runs without
atheris, so the contract test can drive it deterministically. The fuzz targets
in this directory call these functions from their entry point. A property
violation raises PropertyViolation. The only exceptions a module under test may
raise are its documented ones (ContractError, SelectionError); anything else
propagates unchanged so the fuzzer records it.
"""

import argparse
import atexit
import contextlib
import json
from pathlib import Path
import random
import signal
import sys
import tempfile


FUZZ_DIR = Path(__file__).resolve().parent
ROOT = FUZZ_DIR.parent
MODULE_DIR = ROOT / "quality-report" / "v1"
FIXTURES = ROOT / ".github" / "tests" / "fixtures" / "quality-report" / "v1"
CONTRACT_TEST = ROOT / ".github" / "tests" / "quality_report_contract_test.py"


class PropertyViolation(AssertionError):
    pass


class InputTooSlow(BaseException):
    """Raised by cpu_deadline. A BaseException so that an `except Exception` in
    the module under test cannot swallow it; it is not a SelectionError or a
    PropertyViolation, so it is never read as a refusal or a finding."""


SLOW_INPUT_SECONDS = 3.0
SKIPPED = {"slow": 0}


def _on_cpu_deadline(_signum, _frame):
    raise InputTooSlow()


@contextlib.contextmanager
def cpu_deadline(seconds):
    """Raise InputTooSlow after `seconds` of CPU time spent in this process.

    Uses ITIMER_VIRTUAL and SIGVTALRM because libFuzzer owns SIGALRM for its
    wall-clock -timeout. The timer is always cancelled and the previous handler
    restored, even when the deadline fires while the block is unwinding.
    """
    previous = signal.signal(signal.SIGVTALRM, _on_cpu_deadline)
    try:
        signal.setitimer(signal.ITIMER_VIRTUAL, seconds)
        yield
    finally:
        try:
            signal.setitimer(signal.ITIMER_VIRTUAL, 0)
        finally:
            signal.signal(signal.SIGVTALRM, previous)


def _report_skips():
    if SKIPPED["slow"]:
        print(
            "select_artifacts: skipped {0} slow input(s)".format(SKIPPED["slow"]),
            file=sys.stderr,
        )


atexit.register(_report_skips)


def add_module_paths():
    """Make quality_report and select_artifacts importable by name."""
    path = str(MODULE_DIR)
    if path not in sys.path:
        sys.path.insert(0, path)


def require(condition, message):
    if not condition:
        raise PropertyViolation(message)


class RandomSource(object):
    """Choice source backed by a seeded random.Random."""

    def __init__(self, rng):
        self.rng = rng

    def below(self, limit):
        return self.rng.randrange(limit) if limit > 1 else 0


class ByteSource(object):
    """Choice source that reads fuzzer bytes and returns 0 once they run out."""

    def __init__(self, data):
        self.data = data
        self.position = 0

    def below(self, limit):
        if limit <= 1:
            return 0
        width = 1 if limit <= 256 else 2 if limit <= 65536 else 4
        value = 0
        for _ in range(width):
            value <<= 8
            if self.position < len(self.data):
                value |= self.data[self.position]
                self.position += 1
        return value % limit

    def rest(self):
        return self.data[self.position:]


def chance(source, numerator, denominator):
    return source.below(denominator) < numerator


def pick(source, options):
    return options[source.below(len(options))]


# ---------------------------------------------------------------------------
# Glob grammar shared by the select_artifacts fuzzer and the differential.

COMMON_CHARS = "aabbcx.-_0129"
RARE_CHARS = [
    "A", "Z", " ", "#", "!", ",", "$", "^", "~", "&", "=", "%", "'", '"',
    "é", "é", "ß", "İ", "中", " ", " ",
    "﻿", "\U0001f600", "\U0001d11e", "\U00010000", "\ud800", "\udfff",
]
METACHARS = "*?[]{}()|\\@+!/"
POSIX_CLASSES = [
    "alpha", "digit", "alnum", "upper", "lower", "space", "punct", "word",
    "xdigit", "blank", "cntrl", "graph", "print", "ascii", "bogus",
]
EXTGLOB_TYPES = "!?+*@"
RANGE_BOUNDS = ["-3", "-1", "0", "1", "2", "3", "5", "9", "10", "12",
                "01", "007", "a", "c", "e", "z", "A", "Z"]


def gen_char(source):
    if chance(source, 7, 8):
        return COMMON_CHARS[source.below(len(COMMON_CHARS))]
    return pick(source, RARE_CHARS)


def gen_text(source, maximum):
    return "".join(gen_char(source) for _ in range(source.below(maximum + 1)))


def gen_class(source):
    parts = ["["]
    if chance(source, 1, 5):
        parts.append(pick(source, ["!", "^"]))
    if chance(source, 1, 8):
        parts.append("]")
    for _ in range(1 + source.below(4)):
        kind = source.below(8)
        if kind <= 2:
            parts.append(gen_char(source))
        elif kind == 3:
            parts.append("{0}-{1}".format(gen_char(source), gen_char(source)))
        elif kind == 4:
            parts.append("[:{0}:]".format(pick(source, POSIX_CLASSES)))
        elif kind == 5:
            parts.append("\\" + pick(source, ["]", "-", "\\", "a", "!"]))
        elif kind == 6:
            parts.append(pick(source, ["-", "[", "[:", ":]", "[.a.]", "[=a=]"]))
        else:
            parts.append("{0}-{1}".format(pick(source, "abcxA09"), pick(source, "abcxZ9")))
    if not chance(source, 1, 12):
        parts.append("]")
    return "".join(parts)


def gen_range(source):
    text = "{{{0}..{1}".format(pick(source, RANGE_BOUNDS), pick(source, RANGE_BOUNDS))
    if chance(source, 1, 4):
        text += "..{0}".format(pick(source, ["-2", "0", "1", "2", "3"]))
    return text + "}"


def gen_sequence(source, depth, maximum):
    return "".join(gen_atom(source, depth) for _ in range(source.below(maximum + 1)))


def gen_atom(source, depth):
    kind = source.below(18)
    if kind <= 4:
        return gen_text(source, 3) or "a"
    if kind == 5:
        return "*"
    if kind == 6:
        return "?"
    if kind == 7:
        return gen_class(source)
    if kind == 8 or kind == 9:
        if depth >= 4:
            return "a"
        parts = [gen_sequence(source, depth + 1, 2) for _ in range(1 + source.below(4))]
        return "{" + ",".join(parts) + ("}" if not chance(source, 1, 15) else "")
    if kind == 10:
        return gen_range(source)
    if kind == 11 or kind == 12:
        if depth >= 4:
            return "b"
        parts = [gen_sequence(source, depth + 1, 2) for _ in range(1 + source.below(3))]
        return pick(source, EXTGLOB_TYPES) + "(" + "|".join(parts) + (
            ")" if not chance(source, 1, 15) else ""
        )
    if kind == 13:
        return "\\" + pick(source, METACHARS + "a.,\\" + gen_char(source))
    if kind == 14:
        return pick(source, ["**", "*.", ".*", ".", "..", "*/", "/", "**/"])
    if kind == 15:
        return pick(source, list("[]{}()|!@+,\\") + ["${", "$"])
    if kind == 16:
        return pick(source, [".", "*", "-", "_"]) + gen_char(source)
    return "*" + gen_text(source, 2)


def gen_pattern(source):
    prefix = ""
    roll = source.below(24)
    if roll == 0:
        prefix = "!"
    elif roll == 1:
        prefix = "!!"
    elif roll == 2:
        prefix = "#"
    elif roll <= 4:
        prefix = "."
    body = "".join(gen_atom(source, 0) for _ in range(1 + source.below(5)))
    return prefix + body


def gen_name(source, pattern, allow_slash=True):
    """A name that often resembles the pattern so true matches are common."""
    if chance(source, 3, 5) and pattern:
        parts = []
        text = pattern.lstrip("!#")
        for char in text[:40]:
            if char == "*":
                parts.append(gen_text(source, 3))
            elif char == "?":
                parts.append(gen_char(source))
            elif char in "[]{}()|\\@+!,^":
                if chance(source, 1, 6):
                    parts.append(char)
            elif char == "/":
                continue
            else:
                parts.append(char)
        name = "".join(parts)
        if chance(source, 1, 6) and name:
            cut = source.below(len(name))
            name = name[:cut] + gen_char(source) + name[cut + 1:]
    else:
        name = gen_text(source, 8)
    if allow_slash and chance(source, 1, 40):
        cut = source.below(len(name) + 1)
        name = name[:cut] + "/" + name[cut:]
    return name


LITERAL_FORBIDDEN = set("*?[]{}()|\\/")


def gen_literal(source):
    """A pattern with no glob syntax: it can only match itself."""
    chars = []
    for _ in range(source.below(9)):
        char = gen_char(source)
        if char in LITERAL_FORBIDDEN:
            char = "a"
        chars.append(char)
    text = "".join(chars)
    if text[:1] in ("!", "#"):
        text = "a" + text
    return text


# ---------------------------------------------------------------------------
# select_artifacts

def decode_text(data):
    try:
        return data.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace")


_REFUSED = object()


def check_selection(module, pattern, name):
    """Run one (pattern, name) pair. Returns True, False, or None on refusal."""
    refusal = module.SelectionError
    try:
        first = module.matches(name, pattern)
    except refusal:
        first = _REFUSED
    require(
        first is _REFUSED or first is True or first is False,
        "matches returned a non-boolean: {0!r}".format(first),
    )
    clear = getattr(module._compile_pattern, "cache_clear", None)
    if clear is not None:
        clear()
    try:
        second = module.matches(name, pattern)
    except refusal:
        second = _REFUSED
    require(
        first is second,
        "matches is not deterministic for {0!r} / {1!r}: {2} then {3}".format(
            pattern, name, first, second
        ),
    )
    if first is not _REFUSED:
        try:
            slashed = module.matches("a/" + name, pattern)
        except refusal:
            slashed = _REFUSED
        require(
            slashed is _REFUSED or slashed is False,
            "a name containing / matched: {0!r} / {1!r}".format(pattern, "a/" + name),
        )
        if "/" in name:
            require(
                first is False,
                "a name containing / matched: {0!r} / {1!r}".format(pattern, name),
            )
    return None if first is _REFUSED else first


def check_literal(module, literal):
    refusal = module.SelectionError
    try:
        own = module.matches(literal, literal)
    except refusal:
        raise PropertyViolation(
            "a purely literal pattern was refused: {0!r}".format(literal)
        )
    require(own is True, "a literal pattern does not match itself: {0!r}".format(literal))
    for other in (literal + "x", "x" + literal, literal[:-1] if literal else "x"):
        if other == literal:
            continue
        require(
            module.matches(other, literal) is False,
            "a literal pattern {0!r} matched a different name {1!r}".format(
                literal, other
            ),
        )


def check_select_artifacts(module, data):
    """Fuzz entry for select_artifacts.matches. Only SelectionError may escape."""
    if not data:
        return
    mode = data[0] % 3
    rest = data[1:]
    if mode == 0:
        pattern, _separator, name = decode_text(rest).partition("\x00")
        check_selection(module, pattern, name)
        return
    source = ByteSource(rest)
    if mode == 1:
        pattern = gen_pattern(source)
        name = gen_name(source, pattern)
        check_selection(module, pattern, name)
        return
    literal = gen_literal(source)
    check_literal(module, literal)
    check_selection(module, literal, literal)


def check_select_artifacts_bounded(module, data, seconds=None):
    """check_select_artifacts, skipping an input that burns too much CPU.

    The pattern is a trusted workflow input and minimatch backtracks the same
    way, so a slow pattern is not a finding. Only this target is bounded; a
    hang in quality_report is a real finding.
    """
    limit = SLOW_INPUT_SECONDS if seconds is None else seconds
    try:
        with cpu_deadline(limit):
            check_select_artifacts(module, data)
    except InputTooSlow:
        SKIPPED["slow"] += 1
        print(
            "select_artifacts: skipped a slow input ({0} so far)".format(
                SKIPPED["slow"]
            ),
            file=sys.stderr,
            flush=True,
        )


def seeded_pairs(seed, count, allow_slash=True):
    rng = random.Random(seed)
    source = RandomSource(rng)
    for _ in range(count):
        pattern = gen_pattern(source)
        yield pattern, gen_name(source, pattern, allow_slash)


# ---------------------------------------------------------------------------
# quality_report

ENUM_VALUES = [
    "report", "target-result", "quality-report/v1", "quality-report/v2",
    "mutation", "fuzz", "gremlins", "stryker", "fast-check", "go-fuzz",
    "advisory", "signal", "passed", "failed", "crashed", "flaked",
    "cancelled", "error", "2026-08-13T12:00:00Z", "2026-02-30T00:00:00Z",
    "https://example.test/run", "http://example.test", "0" * 40, "g" * 40,
]
INTERESTING = [
    None, True, False, 0, 1, -1, 2, 100, 101, 2 ** 31, 2 ** 53 - 1, 2 ** 53,
    2 ** 63, 2 ** 64, 10 ** 26, 10 ** 30,
    0.0, 0.5, 99.99, 100.0, 100.01, -0.0, 1e308, 1e-9, "", "x", "a\nb",
    "\ud800", "bad \ud800 x",
    " ", "\U0001f600", "x" * 257, [], {}, [None], {"": None},
]
TEXT_NUMBERS = ["NaN", "Infinity", "-Infinity", "1e999", "-1e999", "1E5"]


def collect_paths(node, prefix, out):
    out.append(prefix)
    if isinstance(node, dict):
        for key in sorted(node):
            collect_paths(node[key], prefix + (key,), out)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            collect_paths(value, prefix + (index,), out)


def interesting(source):
    return json.loads(json.dumps(pick(source, INTERESTING)))


def mutate_value(source, value):
    kind = source.below(8)
    if kind <= 2:
        return interesting(source)
    if kind == 3:
        return pick(source, ENUM_VALUES)
    if kind == 4 and isinstance(value, bool) is False and isinstance(value, (int, float)):
        return value + pick(source, [-1, 1, 0.5, -0.5])
    if kind == 5 and isinstance(value, list):
        copy = json.loads(json.dumps(value))
        return value + copy if chance(source, 1, 2) else copy[::-1]
    if kind == 6 and isinstance(value, dict):
        copy = dict(value)
        copy[pick(source, [
            "extra", "metrics", "", "kind", "name", "\ud800", "bad \ud800 x",
        ])] = interesting(
            source
        )
        return copy
    if kind == 7 and isinstance(value, str):
        return value + pick(source, ["x", "\n", "/", " ", "\u0000"])
    return pick(source, ENUM_VALUES)


def mutate_document(source, document):
    document = json.loads(json.dumps(document))
    for _ in range(1 + source.below(3)):
        paths = []
        collect_paths(document, (), paths)
        path = paths[source.below(len(paths))]
        if not path:
            document = mutate_value(source, document)
            continue
        parent = document
        for step in path[:-1]:
            parent = parent[step]
        key = path[-1]
        if isinstance(parent, dict) and chance(source, 1, 4):
            del parent[key]
        else:
            parent[key] = mutate_value(source, parent[key])
    return document


def alike_targets(source, document):
    """Two or three valid copies of one target with the same metric set to the
    same extreme value, so that sums of valid targets can overflow."""
    value = pick(source, [1e308, 10 ** 26, 2 ** 53 - 1, 2 ** 52, 10 ** 15])
    metrics = document["target"].get("metrics")
    field = None
    if isinstance(metrics, dict) and metrics:
        field = pick(source, sorted(metrics))
    texts = []
    for index in range(2 + source.below(2)):
        copy = json.loads(json.dumps(document))
        copy["target"]["name"] = "t{0}".format(index)
        if field is not None and isinstance(copy["target"]["metrics"][field], (int, float)):
            copy["target"]["metrics"][field] = value
        texts.append(json.dumps(copy))
    return texts


def mutate_text(source, text):
    if not text or not chance(source, 1, 3):
        return text
    kind = source.below(4)
    cut = source.below(len(text))
    if kind == 0:
        return text[:cut]
    if kind == 1:
        number = pick(source, TEXT_NUMBERS)
        return text[:cut] + number + text[cut + 1:]
    if kind == 2:
        return text.replace('"name"', '"name": "dup", "name"', 1)
    return text[:cut] + pick(source, ['"', "{", "}", "[", ",", "\\u", "\x00"]) + text[cut:]


_BASES = {}


def aggregate_args(directory, output, expected, track, tool):
    return argparse.Namespace(
        input_dir=directory,
        output_dir=output,
        repository="CodesWhat/example",
        ref="refs/heads/main",
        sha="0123456789abcdef0123456789abcdef01234567",
        run_id="1",
        run_attempt=1,
        event="workflow_dispatch",
        run_url="https://github.com/CodesWhat/example/actions/runs/1",
        started_at="2026-08-13T12:00:00Z",
        track=track,
        tool=tool,
        policy="advisory",
        expected_targets=json.dumps(expected),
        report_name="fuzz",
        fail_on_incomplete="true",
        github_output=None,
        github_step_summary=None,
    )


def base_documents(module):
    """Valid documents from the fixtures, with reports built by the real CLI."""
    key = id(module)
    if key in _BASES:
        return _BASES[key]
    documents = []
    for directory in sorted(path for path in FIXTURES.iterdir() if path.is_dir()):
        targets = []
        for path in sorted(directory.rglob("target-result.json")):
            try:
                document = module.load_json_file(path)
                module.validate_target_document(document)
            except module.ContractError:
                continue
            documents.append(document)
            targets.append(document)
        if not targets:
            continue
        names = sorted(document["target"]["name"] for document in targets)
        track = targets[0]["track"]
        tool = targets[0]["tool"]
        for expected in (names, names + ["zz-never-reported"]):
            with tempfile.TemporaryDirectory() as output:
                args = aggregate_args(directory, Path(output), expected, track, tool)
                try:
                    module.command_aggregate(args)
                except module.ContractError:
                    continue
                documents.append(
                    json.loads((Path(output) / "report.json").read_text("utf-8"))
                )
    require(documents, "no fixture documents found under {0}".format(FIXTURES))
    _BASES[key] = documents
    return documents


def check_percentages(metrics, where):
    if not isinstance(metrics, dict):
        return
    for field in ("canonical_score_pct", "tool_score_pct"):
        value = metrics.get(field)
        require(
            value is None or 0 <= value <= 100,
            "{0}.{1} outside 0..100: {2!r}".format(where, field, value),
        )


def check_report_document(module, report):
    completeness = report["completeness"]
    require(
        completeness["reported"] == len(report["targets"]),
        "completeness.reported does not match targets",
    )
    require(
        completeness["complete"]
        == (completeness["expected"] == completeness["reported"] and not report["errors"]),
        "completeness.complete does not match expected, reported and errors",
    )
    require(
        completeness["reported"] <= completeness["expected"],
        "completeness.reported exceeds expected",
    )
    require(
        completeness["reported"] == completeness["expected"] or bool(report["errors"]),
        "targets are missing without an error",
    )
    check_percentages(report["metrics"], "metrics")
    for index, target in enumerate(report["targets"]):
        check_percentages(target.get("metrics"), "targets[{0}].metrics".format(index))
    summary = module.build_summary(report)
    require(summary.endswith("\n"), "summary does not end with a newline")


def check_aggregate(module, texts, source):
    """Aggregate one to three target-result files, however malformed.

    aggregate must return, write report.json (valid, UTF-8 encodable),
    summary.md and its github_output lines, and report honestly.

    A source of None (raw mode) aggregates with the first file's own tool and
    only the names in the files. Otherwise the tool is picked at random and an
    unreported target is sometimes expected.
    """
    names = []
    track, tool = "fuzz", "go-fuzz"
    for index, text in enumerate(texts):
        name = "unnamed-{0}".format(index)
        try:
            document = json.loads(text)
            target = document["target"]
            name = module.require_string(target["name"], "name", max_length=256)
            if index == 0 and document["track"] in module.TRACK_TOOLS:
                track = document["track"]
                tool = (
                    document["tool"] if source is None
                    else pick(source, sorted(module.TRACK_TOOLS[track]))
                )
        except (ValueError, KeyError, TypeError, RecursionError):
            pass
        names.append(name)
    expected = sorted(set(names))
    if source is not None and chance(source, 1, 3):
        expected.append("zz-extra-target")
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        for index, text in enumerate(texts):
            folder = base / "in" / "quality-result-{0}".format(index)
            folder.mkdir(parents=True)
            (folder / "target-result.json").write_bytes(
                text.encode("utf-8", "surrogatepass")
            )
        args = aggregate_args(base / "in", base / "out", expected, track, tool)
        args.github_output = base / "github-output"
        args.github_step_summary = base / "step-summary"
        code = module.command_aggregate(args)
        report_text = (base / "out" / "report.json").read_text(encoding="utf-8")
        summary = (base / "out" / "summary.md").read_text(encoding="utf-8")
        outputs = args.github_output.read_text(encoding="utf-8")
        step_summary = args.github_step_summary.read_text(encoding="utf-8")
    report = json.loads(report_text)
    module.validate_report(report)
    json.dumps(report, ensure_ascii=False).encode("utf-8")
    require(
        report["completeness"]["expected"] == len(expected),
        "completeness.expected does not match the expected targets",
    )
    check_report_document(module, report)
    require(summary == module.build_summary(report), "summary.md is not the full summary")
    require(step_summary == summary, "the step summary differs from summary.md")
    require(summary.startswith("# fuzz\n") and "\n## Targets\n" in summary, "summary is partial")
    if report["errors"]:
        require("## Contract errors" in summary, "summary lacks the contract errors")
    require(
        all(
            "{0}=".format(key) in outputs
            for key in (
                "report_artifact_name", "completeness", "expected_targets",
                "reported_targets", "outcome", "canonical_score_pct",
            )
        ),
        "github_output lines are missing",
    )
    healthy = report["completeness"]["complete"] and report["outcome"] == "passed"
    require(
        code == (0 if healthy else 1),
        "aggregate exit code {0} disagrees with the report".format(code),
    )


def check_target_document(module, document, source):
    """An accepted target-result must aggregate cleanly and report honestly."""
    check_percentages(document["target"].get("metrics"), "target.metrics")
    check_aggregate(module, [json.dumps(document)], source)


def check_validated(module, document, source):
    if document["kind"] == "target-result":
        check_target_document(module, document, source)
    else:
        check_report_document(module, document)


def check_text(module, text, source):
    try:
        document = module.load_json_text(text, "fuzz")
        module.validate_document(document)
    except module.ContractError:
        return
    check_validated(module, document, source)


def check_expected_targets(module, text):
    try:
        targets = module.parse_expected_targets(text)
    except module.ContractError:
        return
    require(targets, "parse_expected_targets accepted an empty list")
    require(len(targets) == len(set(targets)), "duplicate expected targets accepted")
    for target in targets:
        require(
            isinstance(target, str) and target and len(target) <= 256
            and "\n" not in target and "\r" not in target,
            "invalid expected target accepted: {0!r}".format(target),
        )


def check_quality_report(module, data):
    """Fuzz entry for quality_report. Only ContractError may escape."""
    if not data:
        return
    mode = data[0] % 3
    rest = data[1:]
    source = ByteSource(rest)
    if mode == 0:
        check_text(module, decode_text(rest), None)
        return
    if mode == 1:
        check_expected_targets(module, decode_text(rest))
        return
    bases = base_documents(module)
    if chance(source, 1, 4):
        reports = [document for document in bases if document["kind"] == "report"]
        document = mutate_document(source, reports[source.below(len(reports))])
        check_text(module, mutate_text(source, json.dumps(document)), source)
    else:
        targets = [document for document in bases if document["kind"] == "target-result"]
        if chance(source, 1, 6):
            texts = alike_targets(source, targets[source.below(len(targets))])
        else:
            texts = []
            for index in range(1 + source.below(3)):
                document = targets[source.below(len(targets))]
                if index == 0 or chance(source, 1, 2):
                    document = mutate_document(source, document)
                texts.append(mutate_text(source, json.dumps(document)))
        check_aggregate(module, texts, source)
    check_expected_targets(module, mutate_text(source, json.dumps(
        [pick(source, ["a", "b/c", "x" * 257, "", 1, None, "bad \ud800 x"])
         for _ in range(source.below(4))]
    )))


def seeded_inputs(seed, count, size=96):
    rng = random.Random(seed)
    for _ in range(count):
        yield bytes(rng.randrange(256) for _ in range(rng.randrange(size)))


# ---------------------------------------------------------------------------
# Seed corpus

def match_table():
    """Rows (pattern, name, expected) of the contract test's minimatch table."""
    import ast

    tree = ast.parse(CONTRACT_TEST.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "rows"
        ):
            return ast.literal_eval(node.value)
    raise PropertyViolation("minimatch table not found in {0}".format(CONTRACT_TEST))


def write_corpus(target, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    entries = []
    if target == "quality-report":
        for path in sorted(FIXTURES.rglob("target-result.*")):
            entries.append(b"\x00" + path.read_bytes())
        for names in (["a"], ["a", "b"], ["internal/x/FuzzY"], []):
            entries.append(b"\x01" + json.dumps(names).encode())
        for seed in range(24):
            entries.append(b"\x02" + bytes(random.Random(seed).randrange(256) for _ in range(64)))
    elif target == "select-artifacts":
        for pattern, name, _expected in match_table():
            entries.append(b"\x00" + pattern.encode() + b"\x00" + name.encode())
        for seed in range(24):
            entries.append(b"\x01" + bytes(random.Random(seed).randrange(256) for _ in range(96)))
        for seed in range(8):
            entries.append(b"\x02" + bytes(random.Random(seed).randrange(256) for _ in range(12)))
    else:
        raise ValueError("unknown corpus target: {0}".format(target))
    for index, entry in enumerate(entries):
        (directory / "seed-{0:03d}".format(index)).write_bytes(entry)
    return len(entries)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write a seed corpus.")
    parser.add_argument("target", choices=("quality-report", "select-artifacts"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    print("wrote {0} seeds".format(write_corpus(args.target, args.directory)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
