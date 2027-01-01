"""Recognize a single fully referenced example instruction in synthetic text."""

import re

INSTRUCTION = re.compile(
    r"- Resolve (?:the )?(?:(?:active|current) )?(?:Codex )?CLI executable, "
    r"symlink and install route before updating, then verify with `codex --version`\."
)


def check_retention(spec, texts):
    """Require both an exact instruction with reference and its supporting note."""
    rule, = spec["rules"]
    path = rule["source"]
    note = texts.get("v2/" + path)
    summary = texts["v2/memory_summary.md"]
    reference = f" {path} [ad-hoc note]"
    if note is None:
        status = "unverified"
    elif (summary.endswith(reference) and INSTRUCTION.fullmatch(summary[:-len(reference)])
          and all(term in note for term in rule["evidence"])):
        status = "present"
    else:
        status = "missing"
    return [{"status": status}]
