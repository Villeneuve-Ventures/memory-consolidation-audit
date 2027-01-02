"""Synthetic rule and supporting note for the CLI wording diagnostic."""

import json
from pathlib import Path

V2 = "v2/memory_summary.md"


class LandmarkTests:
    """Provide only the public command's example rule and its evidence."""

    CLI_EXAMPLE = True
    CLI_NOTE = ("Use the authorized update path. This observation is historical. "
                "Recheck the current installation.")

    @classmethod
    def setUpClass(cls):
        """Load the example rule next to this scripts directory."""
        path = Path(__file__).resolve().parents[1] / "references/retention.json"
        cls.spec = json.loads(path.read_text())
