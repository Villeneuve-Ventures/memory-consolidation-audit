"""Exercise the public runner in disposable repositories with synthetic tests."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent
CASE = """import unittest
class Example(unittest.TestCase):
    def test_marker(self):
        pass
"""
TRAP = """from pathlib import Path
Path("unexpected-import").touch()
raise AssertionError("unexpected import")
"""


class RunnerTests(unittest.TestCase):
    """Run the same isolated entry point as CI with an independent Git index."""

    def setUp(self):
        """Stage a minimal checkout with one passing case per required suite."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {"HOME": tmp.name, "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1"}
        self.root = Path(tmp.name) / "repo"
        self.tools = self.root / "tools"
        self.tools.mkdir(parents=True)
        self.git("init", "-q")
        (self.root / ".gitignore").write_text("*\n!/.gitignore\n!/tools/\n")
        for name in ("check_public.py", "run_tests.py"):
            self.add(name, (TOOLS / name).read_text())
        for name in ("public", "launcher", "release", "diagnose"):
            self.add(f"test_{name}.py", CASE)

    def git(self, *args):
        """Run Git without inheriting user configuration or repository overrides."""
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def add(self, name, source):
        """Allow and stage a fixture file, returning its working path."""
        path = self.tools / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(source)
        with (self.root / ".gitignore").open("a") as rules:
            rules.write(f"!/tools/{name}\n")
        self.git("add", "-f", ".gitignore", "tools/" + name)
        return path

    def run_suite(self, success):
        """Check the process outcome and detect unexpected module execution."""
        result = subprocess.run(
            [sys.executable, "-IB", "tools/run_tests.py"], cwd=self.root, env=self.env,
            text=True, capture_output=True, timeout=15, check=False,
        )
        self.assertFalse((self.root / "unexpected-import").exists(), result.stderr)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stderr

    def test_new_module_runs_once_without_recursive_or_untracked_imports(self):
        """Run the fifth module, ignoring private scratch files and nested fixtures."""
        self.add("test_new.py", CASE.replace("pass", "open('ran-once', 'x').close()"))
        self.add("fixtures/diagnose/scripts/test_nested.py", TRAP)
        (self.tools / "test_local.py").write_text(TRAP)
        output = self.run_suite(True)
        self.assertTrue((self.root / "ran-once").is_file())
        self.assertIn("Ran 5 tests", output)

    def test_missing_or_unlisted_module_fails(self):
        """Neither a stale allowlist entry nor a force-staged file may pass."""
        path = self.add("test_new.py", CASE)
        path.unlink()
        self.run_suite(False)
        self.git("add", "-u")
        self.run_suite(False)
        path.write_text(TRAP)
        self.git("add", "-f", "tools/test_new.py")
        rules = self.root / ".gitignore"
        rules.write_text(rules.read_text().replace("!/tools/test_new.py\n", ""))
        self.git("add", ".gitignore")
        self.run_suite(False)

    def test_broken_empty_skipped_or_failed_module_fails(self):
        """No new module can silently pass without providing executable coverage."""
        path = self.add("test_new.py", CASE)
        for source in ("", "import missing_dependency_for_example", "raise SystemExit(0)",
                       CASE.replace("pass", "self.skipTest('skip')"),
                       CASE.replace("pass", "self.fail('failure')"),
                       "from test_public import Example"):
            with self.subTest(source=source):
                path.write_text(source)
                self.git("add", "tools/test_new.py")
                self.run_suite(False)

    def test_no_selected_modules_fails(self):
        """An empty inventory must not produce a successful zero-test run."""
        for path in self.tools.glob("test_*.py"):
            path.unlink()
        rules = self.root / ".gitignore"
        rules.write_text("".join(line for line in rules.read_text().splitlines(True)
                                 if not line.startswith("!/tools/test_")))
        self.git("add", "-u")
        self.assertIn("Missing required suites", self.run_suite(False))

    def test_invalid_filename_cannot_be_omitted(self):
        """A staged test that cannot be imported must fail before executing it."""
        self.add("test_invalid.name.py", TRAP)
        self.assertIn("Invalid module", self.run_suite(False))

    def test_removing_required_suite_and_allowlist_entry_fails(self):
        """Keep baseline coverage even if the inventory changes in lockstep."""
        (self.tools / "test_release.py").unlink()
        rules = self.root / ".gitignore"
        rules.write_text(rules.read_text().replace("!/tools/test_release.py\n", ""))
        self.git("add", "-u")
        self.run_suite(False)

    def test_untracked_import_fails_without_running_it(self):
        """An import from an eligible module must not load a local test helper."""
        (self.tools / "test_private.py").write_text(TRAP)
        self.add("test_new.py", "import test_private\n" + CASE)
        self.run_suite(False)

    def test_import_uses_only_verified_source(self):
        """A module saved after inventory must not supply code for this run."""
        self.add("test_aaa.py", "from pathlib import Path\n"
                 f"Path(__file__).with_name('test_zzz.py').write_text({TRAP!r})\n" + CASE)
        self.add("test_zzz.py", CASE.replace("pass", "open('original', 'x').close()"))
        self.run_suite(True)
        self.assertTrue((self.root / "original").is_file())

    def test_test_method_can_import_public_sibling(self):
        """Keep staged sibling tools importable after discovery."""
        self.add("sibling.py", "value = 42")
        self.add("test_new.py", CASE.replace("pass", "import importlib, sibling\n        self.assertEqual(importlib.reload(sibling).value, 42)"))
        self.run_suite(True)

    def test_function_case_runs(self):
        """Support locally defined functions supplied through load_tests."""
        self.add("test_function.py", """
import unittest
def check():
    open('function-ran', 'x').close()
def load_tests(loader, tests, pattern):
    return unittest.TestSuite([unittest.FunctionTestCase(check)])
""")
        self.run_suite(True)
        self.assertTrue((self.root / "function-ran").exists())

    def test_imported_case_cannot_hide_an_omitted_suite(self):
        """Cross-imports must not mask a module returning only foreign cases."""
        self.add("test_a.py", "from test_b import Other\n" + CASE)
        self.add("test_b.py", CASE.replace("Example", "Other") + """
def load_tests(loader, tests, pattern):
    from test_a import Example
    return loader.loadTestsFromTestCase(Example)
""")
        self.run_suite(False)

    def test_incomplete_or_duplicate_execution_fails(self):
        """A custom case must neither drop nor repeat a discovered test."""
        path = self.add("test_new.py", CASE)
        for runs, reason in ((0, "Missing tests"), (2, "Unexpected tests")):
            with self.subTest(runs=runs):
                path.write_text(CASE + f"""
    def run(self, result):
        for _ in range({runs}):
            super().run(result)
        return result
""")
                self.git("add", "tools/test_new.py")
                self.assertIn(reason, self.run_suite(False))

    def test_substituted_case_fails_even_when_counts_match(self):
        """Another suite's success cannot stand in for a failing case."""
        self.add("test_new.py", CASE.replace("pass", "self.fail()") + """
    def run(self, result):
        import test_public
        return unittest.defaultTestLoader.loadTestsFromModule(test_public).run(result)
""")
        self.assertIn("Missing tests", self.run_suite(False))

    def test_stop_does_not_hide_later_modules(self):
        """A stop after the last case of one module must fail the overall run."""
        self.add("test_aaa.py", CASE + """
    def run(self, result):
        super().run(result)
        result.stop()
        return result
""")
        self.assertIn("Missing tests", self.run_suite(False))

    def test_loader_and_setup_failures_keep_their_tracebacks(self):
        """Let unittest report setup errors and perform module cleanup."""
        path = self.add("test_errors.py", CASE)
        path.write_text(CASE + "\ndef load_tests(*args): raise RuntimeError('loader failed')\n")
        self.git("add", "tools/test_errors.py")
        self.assertIn("RuntimeError: loader failed", self.run_suite(False))
        path.write_text(CASE + """
from pathlib import Path
def setUpModule():
    Path("resource").touch()
def tearDownModule():
    Path("resource").rename("cleaned")
def fail_setup():
    raise RuntimeError("setup failed")
Example.setUpClass = staticmethod(fail_setup)
""")
        self.git("add", "tools/test_errors.py")
        self.assertIn("RuntimeError: setup failed", self.run_suite(False))
        self.assertTrue((self.root / "cleaned").is_file())

    def test_checker_must_be_staged_and_unchanged(self):
        """Never execute a replacement of the inventory checker."""
        checker = self.tools / "check_public.py"
        checker.write_text(TRAP)
        self.run_suite(False)
        self.git("rm", "-q", "--cached", "-f", "tools/check_public.py")
        self.run_suite(False)

    def test_module_cannot_change_later_discovery(self):
        """A load_tests customization belongs to its own module."""
        self.add("test_aaa.py", CASE + """
def load_tests(loader, tests, pattern):
    loader.testMethodPrefix = "test_marker"
    return tests
""")
        self.add("test_later.py", CASE + """
    def test_failure(self):
        self.fail("later failure")
""")
        self.assertIn("later failure", self.run_suite(False))

    def test_same_name_functions_are_distinct(self):
        """Running the same passing lambda twice must not hide the failing one."""
        self.add("test_functions.py", """
import unittest
def load_tests(loader, tests, pattern):
    first = unittest.FunctionTestCase(lambda: None)
    second = unittest.FunctionTestCase(lambda: 1 / 0)
    second.run = first.run
    return unittest.TestSuite([first, second])
""")
        self.assertIn("Missing tests", self.run_suite(False))

    def test_nested_suite_can_check_progress(self):
        """Coverage is final only after the last test has finished."""
        self.add("test_aaa.py", CASE + """
    def run(self, result):
        super().run(result)
        if not result.wasSuccessful():
            result.stop()
        return result
def load_tests(loader, tests, pattern):
    return unittest.TestSuite([unittest.TestSuite(tests)])
""")
        self.run_suite(True)

    def test_callable_identity_does_not_depend_on_equality_or_hashing(self):
        """Equal callable objects can represent different outcomes."""
        source = """
import unittest
class Check:
    __name__ = "check"
    __hash__ = None
    def __init__(self, fail):
        self.fail = fail
    def __eq__(self, other):
        return True
    def __call__(self):
        if self.fail:
            raise AssertionError()
def load_tests(loader, tests, pattern):
    first = unittest.FunctionTestCase(Check(False))
    if Check.__hash__ is None:
        return unittest.TestSuite([first])
    second = unittest.FunctionTestCase(Check(True))
    second.run = first.run
    return unittest.TestSuite([first, second])
"""
        path = self.add("test_callable.py", source)
        with self.subTest(kind="unhashable"):
            self.run_suite(True)
        path.write_text(source.replace("__hash__ = None", "def __hash__(self): return 1"))
        self.git("add", "tools/test_callable.py")
        self.assertIn("Missing tests", self.run_suite(False))

    def test_low_level_suite_cannot_bypass_class_setup(self):
        """Do not silently bypass unittest class fixtures."""
        source = CASE + """
def fail_setup():
    raise RuntimeError("setup failed")
Example.setUpClass = staticmethod(fail_setup)
class Wrapper(unittest.TestSuite):
    def run(self, result):
        return unittest.BaseTestSuite.run(self, result)
class LowLevel(unittest.TestSuite):
    run = unittest.BaseTestSuite.run
def load_tests(loader, tests, pattern):
    return SUITE([Example("test_marker")])
"""
        path = self.add("test_hooks.py", source)
        for kind in ("unittest.BaseTestSuite", "LowLevel", "Wrapper"):
            with self.subTest(kind=kind):
                path.write_text(source.replace("SUITE", kind))
                self.git("add", "tools/test_hooks.py")
                self.assertIn("fixture support", self.run_suite(False))

    def test_standard_suite_dispatch_must_be_intact(self):
        """Detect class and instance overrides, even when the suite type is unchanged."""
        path = self.add("test_override.py", CASE)
        for change in ("unittest.TestSuite.run = staticmethod(unittest.TestSuite.run)",
                       "unittest.TestSuite.run = unittest.BaseTestSuite.run",
                       "tests.run = unittest.BaseTestSuite.run.__get__(tests)",
                       "tests.run = unittest.TestSuite().run"):
            with self.subTest(change=change):
                path.write_text(CASE + f"""
def load_tests(loader, tests, pattern):
    {change}
    return tests
""")
                self.git("add", "tools/test_override.py")
                self.assertIn("fixture support", self.run_suite(False))

    def test_planned_functions_live_through_execution(self):
        """A suite cannot recycle a planned function's identity for another case."""
        self.add("test_lifetime.py", """
import gc
import unittest
import weakref
class CheckLifetime(unittest.FunctionTestCase):
    def run(self, result):
        test = self
        original = weakref.ref(test._testFunc)
        test._testFunc = lambda: None
        gc.collect()
        if original() is None:
            raise AssertionError("lost planned function")
        test._testFunc = original()
        return super().run(result)
def load_tests(loader, tests, pattern):
    return unittest.TestSuite([CheckLifetime(lambda: None)])
""")
        self.run_suite(True)

    def test_shadow_package_is_never_imported(self):
        """A sibling package must not take precedence over the selected test file."""
        self.add("test_new.py", CASE)
        package = self.tools / "test_new"
        package.mkdir()
        (package / "__init__.py").write_text(TRAP)
        self.run_suite(False)

    def test_changed_or_linked_module_is_never_imported(self):
        """Check working and staged identities before any test import."""
        path = self.add("test_new.py", CASE)
        path.write_text(TRAP)
        self.run_suite(False)
        path.unlink()
        (self.root / "target").write_text(CASE)
        path.symlink_to("../target")
        self.run_suite(False)
        self.git("add", "tools/test_new.py")
        self.run_suite(False)
