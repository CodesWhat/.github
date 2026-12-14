#!/usr/bin/env python3
"""Atheris target for quality-report/v1/select_artifacts.py.

The input handling lives in harness.py so it can run without atheris.
"""

import sys

import atheris

import harness

harness.add_module_paths()

with atheris.instrument_imports():
    import select_artifacts


def test_one_input(data):
    harness.check_select_artifacts_bounded(select_artifacts, data)


def main():
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
