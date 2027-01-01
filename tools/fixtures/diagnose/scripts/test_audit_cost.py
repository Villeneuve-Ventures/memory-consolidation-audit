"""Allocate an isolated home for each diagnostic capture."""

from pathlib import Path
import tempfile
import unittest

from test_health import HealthFixture


class Costs(unittest.TestCase):
    """Supply the fixture lifecycle used by the diagnostic command."""

    def _fixture(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return HealthFixture(Path(directory.name).resolve())
