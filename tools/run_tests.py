"""Run the allowlisted top-level test modules in the public Git index."""

from collections import Counter
from functools import partial
import importlib
import importlib.util
from importlib.machinery import PathFinder
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parent
SUITE_TYPE = unittest.TestSuite
SUITE_RUN = vars(SUITE_TYPE)["run"]
REQUIRED = {"test_public", "test_launcher", "test_release", "test_diagnose"}


def _check_origin(path, target=None):
    """Reject invalid names, links and competing packages before source execution."""
    name = path.stem
    if not name.isidentifier() or path.is_symlink() or not path.is_file():
        raise SystemExit(f"Invalid module: {path.name}")
    spec = PathFinder.find_spec(name, [str(TOOLS)])
    if spec is None or spec.origin != str(path) or sys.modules.get(name) is not target:
        raise SystemExit(f"Unexpected import origin: {path.name}")


def _checker():
    """Bootstrap the checker from a regular staged blob, before trusting its inventory."""
    path = TOOLS / "check_public.py"
    _check_origin(path)

    def git(*args):
        """Use the same checkout and replacement policy as the public checker."""
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=TOOLS.parent)

    entry = git("ls-files", "--stage", "--", "tools/check_public.py")
    if not entry.startswith((b"100644 ", b"100755 ")) or not entry.endswith(b" 0\ttools/check_public.py\n"):
        raise SystemExit("Expected a staged public checker")
    source = git("cat-file", "blob", entry.split()[1])
    if source != path.read_bytes():
        raise SystemExit("Unstaged public checker changes")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


class PublicModules:
    """Serve verified test bytes and sibling tools without exposing tools on sys.path.

    Keep the finder active through test execution for late imports. This bounds
    normal imports, not what an explicitly executed test can do.
    """

    def __init__(self):
        """Validate the complete staged inventory before executing any tests."""
        public = _checker()
        self.tests = {}
        self.siblings = {}
        for name, oid in public.public_files().items():
            path = Path(name)
            if path.parent != Path("tools") or path.suffix != ".py":
                continue
            source = TOOLS / path.name
            if not path.match("test_*.py"):
                self.siblings[path.stem] = source
                continue
            _check_origin(source)
            data = public.read_blob(oid)
            if source.read_bytes() != data:
                raise SystemExit(f"Unstaged test changes: {name}")
            self.tests[path.stem] = data
        missing = REQUIRED - self.tests.keys()
        if missing:
            raise SystemExit(f"Missing required suites: {sorted(missing)}")

    def find_spec(self, fullname, path=None, target=None):
        """Resolve top-level imports only. Keep fixture imports under their own controls."""
        if path is not None:
            return None
        if fullname in self.tests:
            return importlib.util.spec_from_file_location(fullname, TOOLS / f"{fullname}.py", loader=self)
        if fullname.startswith("test_"):
            raise ModuleNotFoundError(f"Unlisted test module: {fullname}")
        if fullname in self.siblings:
            source = self.siblings[fullname]
            _check_origin(source, target)
            return importlib.util.spec_from_file_location(fullname, source)
        return None

    def create_module(self, spec):
        """Let Python create and register the module before executing its imports."""
        return None

    def exec_module(self, module):
        """Execute the bytes checked at discovery, never a later file or cached copy."""
        code = compile(self.tests[module.__name__], module.__file__, "exec")
        exec(code, module.__dict__)


def _key(test, owners):
    """Include the defining module even for function cases with short IDs."""
    owner = test._testFunc if isinstance(test, unittest.FunctionTestCase) else type(test)
    # Retain owners so a later allocation cannot recycle a planned identity.
    owners[id(owner)] = owner
    return owner.__module__, test.id(), id(owner)


def _cases(suite, owners):
    """Yield the cases that unittest plans to run, including nested suites."""
    # Compare the class attribute without invoking a replacement descriptor.
    if type(suite) is not SUITE_TYPE or "run" in vars(suite) or vars(SUITE_TYPE).get("run") is not SUITE_RUN:
        raise SystemExit("Expected unittest.TestSuite with fixture support")
    for test in suite:
        if isinstance(test, unittest.BaseTestSuite):
            yield from _cases(test, owners)
        else:
            yield _key(test, owners)


class CoverageResult(unittest.TextTestResult):
    """Compare actual test starts with the inventory after unittest has cleaned up."""

    def __init__(self, *args, expected, owners, **kwargs):
        """Keep the plan separate from the observed starts."""
        super().__init__(*args, **kwargs)
        self.expected = expected
        self.owners = owners
        self.started = Counter()
        self.complete = False

    def stopTestRun(self):
        """Defer coverage checks until every suite has had a chance to run."""
        super().stopTestRun()
        self.complete = True

    def startTest(self, test):
        """Count the actual case, even when a suite changes its selection at runtime."""
        super().startTest(test)
        self.started[_key(test, self.owners)] += 1

    def wasSuccessful(self):
        """Fail on skipped tests and incomplete coverage as well as ordinary failures."""
        return super().wasSuccessful() and (
            not self.complete or (not self.skipped and self.started == self.expected)
        )

    def printErrors(self):
        """Keep original tracebacks and identify missing or unexpected cases."""
        super().printErrors()
        for label, diff in (("Missing", self.expected - self.started),
                            ("Unexpected", self.started - self.expected)):
            if diff:
                names = [f"{module}: {test_id}" for module, test_id, _ in diff]
                self.stream.writeln(f"{label} tests: {names}")


def main():
    """Run every selected suite and return nonzero if any coverage is lost."""
    inventory = PublicModules()
    with patch.object(sys, "meta_path", [inventory, *sys.meta_path]):
        suite = unittest.TestSuite()
        expected = Counter()
        owners = {}
        for name in inventory.tests:
            module = importlib.import_module(name)
            if module.__spec__.loader is not inventory:
                raise SystemExit(f"Unexpected test module: {name}")
            loader = unittest.TestLoader()
            tests = loader.loadTestsFromModule(module)
            if loader.errors:
                raise SystemExit("\n".join(loader.errors))
            cases = list(_cases(tests, owners))
            if not cases or len(cases) != tests.countTestCases():
                raise SystemExit(f"Empty or inconsistent suite: {name}")
            if any(owner != name for owner, _, _ in cases):
                raise SystemExit(f"Foreign test in {name}")
            expected.update(cases)
            suite.addTest(tests)
        result_type = partial(CoverageResult, expected=expected, owners=owners)
        runner = unittest.TextTestRunner(verbosity=2, resultclass=result_type)
        result = runner.run(suite)
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    try:
        status = main()
    except SystemExit as exc:
        # An import or load_tests hook may terminate early, even with status zero.
        raise SystemExit(f"Test run stopped: {exc}") from exc
    sys.exit(status)
