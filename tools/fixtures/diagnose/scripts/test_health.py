"""Synthetic files the diagnostic protects during SQLite capture."""

from test_study import DATABASES


class HealthFixture:
    """Keep all fixture state inside a caller-owned temporary directory."""

    def __init__(self, home):
        self.home = home
        self.cfg = home
        self.output = home / "output"
        self.ledger = home / "ledger"

    def run_health(self):
        """Prepare the database directories and distinct protected file contents."""
        for name in DATABASES:
            (self.home / name).parent.mkdir(exist_ok=True)
        self.output.write_text("example output")
        self.ledger.write_text("example ledger")
