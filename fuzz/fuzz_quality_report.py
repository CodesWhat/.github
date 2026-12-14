#!/usr/bin/env python3
"""Atheris target for quality-report/v1/quality_report.py.

The input handling lives in harness.py so it can run without atheris.
"""

import sys

import atheris

import harness

harness.add_module_paths()

with atheris.instrument_imports():
    import quality_report


def test_one_input(data):
    harness.check_quality_report(quality_report, data)


def main():
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
