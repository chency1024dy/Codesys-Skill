import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "codesys_project.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location("test_codesys_project_module", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


codesys_project = load_module()


def metadata(executable, cache_used=False):
    return {
        "schemaVersion": codesys_project.SCHEMA_VERSION,
        "exePath": str(executable),
        "displayName": "CODESYS Mock",
        "displayVersion": "3.5.99.0",
        "fileVersion": None,
        "profile": None,
        "culture": None,
        "discoverySource": "Test",
        "cacheUsed": cache_used,
    }


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project_dir = self.root / "project"
        self.project_dir.mkdir()
        self.project = self.project_dir / "Cell.project"
        self.project.write_bytes(b"mock project")
        self.install_dir = self.root / "CODESYS Mock" / "Common"
        self.install_dir.mkdir(parents=True)
        self.executable = self.install_dir / "CODESYS.exe"
        self.executable.write_bytes(b"mock executable")

    def tearDown(self):
        self.temporary.cleanup()


class WindowLifecycleTests(ProjectFixture):
    def test_same_project_window_returns_already_open_without_launch(self):
        existing = {
            "pid": 1234,
            "windowHandle": 5678,
            "title": "Cell.project - CODESYS V3.5",
        }
        with mock.patch.object(
            codesys_project,
            "find_project_windows",
            return_value=[existing],
        ), mock.patch.object(codesys_project.subprocess, "Popen") as popen:
            result = codesys_project.open_project(
                self.project,
                metadata(self.executable, cache_used=True),
                culture=None,
                wait_seconds=1,
                dry_run=False,
            )

        self.assertEqual(result["action"], "already_open")
        self.assertEqual(result["window"], existing)
        popen.assert_not_called()

    def test_multiple_titles_require_an_exact_project_filename(self):
        matches = codesys_project.window_title_matches_project
        self.assertFalse(matches("NotCell.project - CODESYS V3.5", self.project))
        self.assertFalse(matches("Cell.project.bak - CODESYS V3.5", self.project))
        self.assertFalse(matches("Cell.project - Another IDE", self.project))
        self.assertFalse(matches("Cell.project - CODESYSControl", self.project))
        self.assertTrue(matches("Cell.project - CODESYS V3.5", self.project))
        self.assertTrue(matches("*Cell.project [modified] - CODESYS", self.project))
        self.assertTrue(matches(r"C:\projects\Cell.project - CODESYS", self.project))

    def test_open_waits_past_an_empty_window_scan_then_succeeds(self):
        opened = {
            "pid": 4321,
            "windowHandle": 8765,
            "title": "Cell.project - CODESYS",
        }
        launcher = mock.Mock(pid=2468)
        launcher.poll.return_value = None
        with mock.patch.object(
            codesys_project,
            "find_project_windows",
            side_effect=[[], [opened]],
        ), mock.patch.object(
            codesys_project.subprocess,
            "Popen",
            return_value=launcher,
        ) as popen, mock.patch.object(codesys_project.time, "sleep"):
            result = codesys_project.open_project(
                self.project,
                metadata(self.executable),
                culture="en-US",
                wait_seconds=1,
                dry_run=False,
            )

        self.assertEqual(result["action"], "opened")
        self.assertEqual(result["launcherPid"], 2468)
        self.assertEqual(result["window"], opened)
        popen.assert_called_once_with(
            [
                str(self.executable),
                "--culture=en-US",
                "--project=%s" % self.project,
            ],
            cwd=str(self.project.parent),
        )

    def test_launcher_exit_before_window_is_reported(self):
        launcher = mock.Mock(pid=2468, returncode=17)
        launcher.poll.return_value = 17
        with mock.patch.object(
            codesys_project,
            "find_project_windows",
            side_effect=[[], []],
        ), mock.patch.object(
            codesys_project.subprocess,
            "Popen",
            return_value=launcher,
        ), mock.patch.object(codesys_project.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "exit code 17"):
                codesys_project.open_project(
                    self.project,
                    metadata(self.executable),
                    culture=None,
                    wait_seconds=1,
                    dry_run=False,
                )


class ExecutableSelectionTests(ProjectFixture):
    def test_invalid_cached_executable_falls_back_to_discovery(self):
        cache_path = self.project_dir / codesys_project.CACHE_NAME
        cache_path.write_text(
            json.dumps({
                "schemaVersion": codesys_project.SCHEMA_VERSION,
                "exePath": str(self.root / "missing" / "CODESYS.exe"),
            }),
            encoding="utf-8",
        )
        discovered = metadata(self.executable)
        with mock.patch.object(
            codesys_project,
            "discover_executable",
            return_value=discovered,
        ) as discover:
            result = codesys_project.choose_metadata(
                self.project,
                explicit_path=None,
                refresh=False,
            )

        self.assertEqual(result, discovered)
        discover.assert_called_once_with(None)

    def test_valid_cache_is_used_without_discovery(self):
        codesys_project.save_cache(self.project, metadata(self.executable))
        with mock.patch.object(codesys_project, "discover_executable") as discover:
            result = codesys_project.choose_metadata(
                self.project,
                explicit_path=None,
                refresh=False,
            )

        self.assertTrue(result["cacheUsed"])
        self.assertEqual(Path(result["exePath"]), self.executable.resolve())
        discover.assert_not_called()

    def test_explicit_executable_ignores_a_valid_cache(self):
        codesys_project.save_cache(self.project, metadata(self.executable))
        explicit_dir = self.root / "Explicit" / "Common"
        explicit_dir.mkdir(parents=True)
        explicit = explicit_dir / "CODESYS.exe"
        explicit.write_bytes(b"explicit executable")

        result = codesys_project.choose_metadata(
            self.project,
            explicit_path=explicit,
            refresh=False,
        )

        self.assertFalse(result["cacheUsed"])
        self.assertEqual(result["discoverySource"], "ExplicitPath")
        self.assertEqual(Path(result["exePath"]), explicit.resolve())

    def test_refresh_ignores_a_valid_cache(self):
        codesys_project.save_cache(self.project, metadata(self.executable))
        refreshed = dict(metadata(self.executable), discoverySource="Refreshed")
        with mock.patch.object(
            codesys_project,
            "discover_executable",
            return_value=refreshed,
        ) as discover:
            result = codesys_project.choose_metadata(
                self.project,
                explicit_path=None,
                refresh=True,
            )

        self.assertEqual(result["discoverySource"], "Refreshed")
        discover.assert_called_once_with(None)


if __name__ == "__main__":
    unittest.main()
