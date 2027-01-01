"""Run the public macOS tests and reject missing or skipped coverage."""

import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def main():
    """Load each suite explicitly and return a failing status for incomplete runs."""
    sys.path.insert(0, str(TOOLS))
    suite = unittest.TestSuite()
    for module in ("test_public", "test_launcher", "test_release", "test_diagnose"):
        tests = unittest.defaultTestLoader.loadTestsFromName(module)
        if not tests.countTestCases():
            raise SystemExit(f"No tests found in {module}")
        suite.addTests(tests)
    expected = suite.countTestCases()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful() or bool(result.skipped) or result.testsRun != expected)


if __name__ == "__main__":
    sys.exit(main())
