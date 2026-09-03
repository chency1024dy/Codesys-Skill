import importlib.util
import errno
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"
HANDLERS = SCRIPTS / "bridge" / "handlers"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


install_bridge = load(SCRIPTS / "install_bridge.py", "test_install_bridge")
bridge_cli = load(SCRIPTS / "bridge" / "bridge_cli.py", "test_installer_bridge_cli")
read_device_tree = load(HANDLERS / "read_device_tree.py", "test_read_device_tree")
close_project = load(HANDLERS / "close_project.py", "test_close_project")
exit_ide = load(HANDLERS / "exit_ide.py", "test_exit_ide")


class TreeDocument:
    def __init__(self, text):
        self.text = text

    def replace(self, *args, **kwargs):
        self.text = kwargs.get("new_text", args[0] if args else self.text)


class TreeObject:
    next_guid = 1

    def __init__(self, name, children=None, device=False):
        self.name = name
        self.type = "MockDevice" if device else "MockObject"
        self.guid = "tree-guid-%d" % TreeObject.next_guid
        TreeObject.next_guid += 1
        self.is_device = device
        self.has_textual_declaration = False
        self.has_textual_implementation = False
        self.children = list(children or [])

    def get_name(self, _qualified):
        return self.name

    def get_children(self, _recursive):
        return list(self.children)


class TreeProject:
    def __init__(self, devices):
        self.path = r"C:\test\Tree.project"
        self.dirty = False
        self.active_application = TreeObject("Application")
        self.devices = devices

    def get_children(self, _recursive):
        return list(self.devices)


class ClosedGuardProject:
    def __init__(self, dirty=True):
        self._path = r"C:\test\Lifecycle.project"
        self._dirty = dirty
        self.closed = False
        self.save_calls = 0
        self.close_calls = 0

    def _require_open(self):
        if self.closed:
            raise AssertionError("project state was accessed after close")

    @property
    def path(self):
        self._require_open()
        return self._path

    @property
    def dirty(self):
        self._require_open()
        return self._dirty

    def save(self):
        self._require_open()
        self.save_calls += 1
        self._dirty = False

    def close(self):
        self._require_open()
        self.close_calls += 1
        self.closed = True


def file_snapshot(root):
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project_dir = self.root / "project"
        self.project_dir.mkdir()
        self.project = self.project_dir / "Mock.project"
        self.project.write_bytes(b"mock project")
        self.script_dir = self.root / "ScriptDir"

    def tearDown(self):
        self.temporary.cleanup()

    def execute_installed_wrapper(self, wrapper_text=None):
        """Execute the generated IronPython-compatible wrapper with fakes."""
        events = []
        state = {"held": False}
        expected_mutex_name = install_bridge.ready_mutex_name(self.project)

        class AbandonedMutexException(Exception):
            pass

        class FakeMutex:
            def __init__(self, initially_owned, name):
                if initially_owned or name != expected_mutex_name:
                    raise AssertionError("wrapper used the wrong project mutex")
                events.append("mutex:create")

            def WaitOne(self, timeout_ms):
                if timeout_ms != 5000:
                    raise AssertionError("wrapper used an unexpected timeout")
                state["held"] = True
                events.append("mutex:wait")
                return True

            def ReleaseMutex(self):
                self._release()

            def _release(self):
                if not state["held"]:
                    raise AssertionError("wrapper released an unowned mutex")
                events.append("mutex:release")
                state["held"] = False

            def Dispose(self):
                events.append("mutex:dispose")

        clr_module = types.ModuleType("clr")
        clr_module.AddReference = lambda name: events.append(
            "reference:" + name
        )
        system_module = types.ModuleType("System")
        threading_module = types.ModuleType("System.Threading")
        threading_module.AbandonedMutexException = AbandonedMutexException
        threading_module.Mutex = FakeMutex
        system_module.Threading = threading_module

        marker = object()
        module_names = ("clr", "System", "System.Threading")
        previous_modules = {
            name: sys.modules.get(name, marker) for name in module_names
        }
        sys.modules["clr"] = clr_module
        sys.modules["System"] = system_module
        sys.modules["System.Threading"] = threading_module

        project = types.SimpleNamespace(path=str(self.project))
        namespace = {
            "projects": types.SimpleNamespace(primary=project),
            "unicode": str,
        }

        def fake_execfile(path, global_namespace, local_namespace):
            self.assertTrue(state["held"])
            self.assertIs(global_namespace, namespace)
            self.assertIs(local_namespace, namespace)
            self.assertEqual(
                Path(path),
                self.project_dir / ".codesys-bridge" / "bridge_entry.py",
            )
            events.append("execfile")

        namespace["execfile"] = fake_execfile
        source = install_bridge.WRAPPER_TEXT if wrapper_text is None else wrapper_text
        try:
            exec(
                compile(
                    source,
                    install_bridge.WRAPPER_NAME,
                    "exec",
                ),
                namespace,
                namespace,
            )
        finally:
            for name, previous in previous_modules.items():
                if previous is marker:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = previous
        return events, namespace

    def test_dry_run_creates_no_bridge_gitignore_or_wrapper(self):
        before = file_snapshot(self.root)
        result = install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=True,
        )
        self.assertEqual(result["action"], "created")
        self.assertEqual(result["gitignoreAction"], "created")
        self.assertEqual(file_snapshot(self.root), before)
        self.assertFalse((self.project_dir / ".codesys-bridge").exists())
        self.assertFalse(self.script_dir.exists())

    def test_installer_bundles_data_object_handlers(self):
        self.assertEqual(
            install_bridge.ready_mutex_name(self.project),
            bridge_cli.ready_mutex_name(self.project),
        )
        self.assertIn(
            Path("handlers/data_common.py"),
            install_bridge.BRIDGE_FILES,
        )
        self.assertIn(
            Path("handlers/data_objects.py"),
            install_bridge.BRIDGE_FILES,
        )
        self.assertIn(
            Path("handlers/apply_data_change.py"),
            install_bridge.BRIDGE_FILES,
        )
        for path in (
            "handlers/st_lexer.py",
            "handlers/reference_index.py",
            "handlers/reference_analysis.py",
        ):
            self.assertIn(Path(path), install_bridge.BRIDGE_FILES)

    def test_successful_install_commits_complete_hashed_manifest_last(self):
        writes = []
        original_writer = install_bridge.write_bytes_atomic

        def recording_writer(path, content):
            writes.append(Path(path))
            return original_writer(path, content)

        install_bridge.write_bytes_atomic = recording_writer
        try:
            result = install_bridge.install(
                self.project,
                self.script_dir,
                force=False,
                dry_run=False,
            )
        finally:
            install_bridge.write_bytes_atomic = original_writer

        bridge_dir = self.project_dir / ".codesys-bridge"
        manifest_path = bridge_dir / install_bridge.BUNDLE_MANIFEST_NAME
        self.assertEqual(writes[0], self.script_dir / install_bridge.WRAPPER_NAME)
        self.assertEqual(writes[-1], manifest_path)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(
            manifest["schemaVersion"],
            install_bridge.BUNDLE_MANIFEST_SCHEMA_VERSION,
        )
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(
            manifest["implementationId"],
            install_bridge.BUNDLE_IMPLEMENTATION_ID,
        )
        self.assertEqual(
            manifest["projectPath"],
            install_bridge.normalize_project_path(self.project),
        )
        self.assertEqual(
            manifest["projectFingerprint"],
            hashlib.sha256(
                manifest["projectPath"].encode("utf-8")
            ).hexdigest(),
        )
        self.assertEqual(
            [row["path"] for row in manifest["files"]],
            list(install_bridge.EXPECTED_BUNDLE_FILE_NAMES),
        )
        for row in manifest["files"]:
            installed = bridge_dir.joinpath(*row["path"].split("/"))
            content = installed.read_bytes()
            self.assertEqual(row["size"], len(content))
            self.assertEqual(row["sha256"], hashlib.sha256(content).hexdigest())
        self.assertEqual(result["bundleManifest"]["path"], str(manifest_path))
        self.assertEqual(result["bundleManifest"]["action"], "created")
        self.assertEqual(
            result["bundleManifest"]["fileCount"],
            len(install_bridge.BRIDGE_FILES),
        )

    def test_wrapper_holds_project_mutex_through_validation_and_entry_exec(self):
        install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )

        events, _namespace = self.execute_installed_wrapper()

        self.assertLess(events.index("mutex:wait"), events.index("execfile"))
        self.assertLess(events.index("execfile"), events.index("mutex:release"))
        self.assertEqual(events[-1], "mutex:dispose")

    def test_wrapper_refuses_missing_manifest_and_hash_mismatch(self):
        install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )
        bridge_dir = self.project_dir / ".codesys-bridge"
        manifest_path = bridge_dir / install_bridge.BUNDLE_MANIFEST_NAME
        manifest_content = manifest_path.read_bytes()

        manifest_path.unlink()
        with self.assertRaisesRegex(
            RuntimeError, "bridge_bundle_manifest_missing"
        ):
            self.execute_installed_wrapper()

        manifest_path.write_bytes(manifest_content)
        dispatcher = bridge_dir / "bridge_dispatcher.py"
        content = dispatcher.read_bytes()
        dispatcher.write_bytes(
            (b"X" if content[:1] != b"X" else b"Y") + content[1:]
        )
        with self.assertRaisesRegex(
            RuntimeError, "bridge_bundle_file_hash_mismatch"
        ):
            self.execute_installed_wrapper()

    def test_wrapper_rejects_manifest_from_different_implementation(self):
        install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )
        different_id = "f" * 64
        self.assertNotEqual(
            different_id, install_bridge.BUNDLE_IMPLEMENTATION_ID
        )
        different_wrapper = (
            install_bridge.WRAPPER_TEMPLATE.replace(
                "__EXPECTED_BUNDLE_FILES__",
                repr(install_bridge.EXPECTED_BUNDLE_FILE_NAMES),
            ).replace("__BUNDLE_IMPLEMENTATION_ID__", different_id)
        )

        with self.assertRaisesRegex(
            RuntimeError, "bridge_bundle_implementation_mismatch"
        ):
            self.execute_installed_wrapper(different_wrapper)

    def test_wrapper_upgrade_failure_before_manifest_invalidation_fails_closed(self):
        install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )
        bridge_dir = self.project_dir / ".codesys-bridge"
        manifest_path = bridge_dir / install_bridge.BUNDLE_MANIFEST_NAME
        original_manifest = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )
        different_id = "e" * 64
        different_wrapper = (
            install_bridge.WRAPPER_TEMPLATE.replace(
                "__EXPECTED_BUNDLE_FILES__",
                repr(install_bridge.EXPECTED_BUNDLE_FILE_NAMES),
            ).replace("__BUNDLE_IMPLEMENTATION_ID__", different_id)
        )
        original_wrapper_text = install_bridge.WRAPPER_TEXT
        original_implementation_id = install_bridge.BUNDLE_IMPLEMENTATION_ID
        original_invalidate = install_bridge.invalidate_bundle_manifest
        install_bridge.WRAPPER_TEXT = different_wrapper
        install_bridge.BUNDLE_IMPLEMENTATION_ID = different_id
        install_bridge.invalidate_bundle_manifest = lambda _path: (
            (_ for _ in ()).throw(OSError("injected invalidation failure"))
        )
        try:
            with self.assertRaisesRegex(
                OSError, "injected invalidation failure"
            ):
                install_bridge.install(
                    self.project,
                    self.script_dir,
                    force=True,
                    dry_run=False,
                )
        finally:
            install_bridge.WRAPPER_TEXT = original_wrapper_text
            install_bridge.BUNDLE_IMPLEMENTATION_ID = (
                original_implementation_id
            )
            install_bridge.invalidate_bundle_manifest = original_invalidate

        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8")),
            original_manifest,
        )
        installed_wrapper = (
            self.script_dir / install_bridge.WRAPPER_NAME
        ).read_text(encoding="utf-8")
        with self.assertRaisesRegex(
            RuntimeError, "bridge_bundle_implementation_mismatch"
        ):
            self.execute_installed_wrapper(installed_wrapper)

    def test_process_liveness_errors_fail_closed(self):
        class FakeFunction:
            def __init__(self, result):
                self.result = result

            def __call__(self, *args):
                return self.result

        kernel32 = types.SimpleNamespace(
            OpenProcess=FakeFunction(0),
            CloseHandle=FakeFunction(True),
        )
        with mock.patch.object(install_bridge.os, "name", "nt"), mock.patch.object(
            install_bridge.ctypes,
            "WinDLL",
            create=True,
            return_value=kernel32,
        ), mock.patch.object(
            install_bridge.ctypes,
            "get_last_error",
            create=True,
            return_value=87,
        ):
            self.assertFalse(install_bridge.process_is_alive(12345))

        with mock.patch.object(install_bridge.os, "name", "nt"), mock.patch.object(
            install_bridge.ctypes,
            "WinDLL",
            create=True,
            return_value=kernel32,
        ), mock.patch.object(
            install_bridge.ctypes,
            "get_last_error",
            create=True,
            return_value=5,
        ):
            with self.assertRaises(OSError):
                install_bridge.process_is_alive(12345)

        with mock.patch.object(install_bridge.os, "name", "posix"), mock.patch.object(
            install_bridge.os,
            "kill",
            side_effect=OSError(errno.ESRCH, "missing"),
        ):
            self.assertFalse(install_bridge.process_is_alive(12345))
        with mock.patch.object(install_bridge.os, "name", "posix"), mock.patch.object(
            install_bridge.os,
            "kill",
            side_effect=OSError(errno.EPERM, "denied"),
        ):
            with self.assertRaises(OSError):
                install_bridge.process_is_alive(12345)

    def test_partial_bundle_publish_removes_commit_marker_and_blocks_start(self):
        install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )
        bridge_dir = self.project_dir / ".codesys-bridge"
        manifest_path = bridge_dir / install_bridge.BUNDLE_MANIFEST_NAME
        source_copy = self.root / "bridge-source"
        shutil.copytree(install_bridge.BRIDGE_SOURCE, source_copy)
        changed_entry = (source_copy / "bridge_entry.py")
        changed_entry.write_bytes(changed_entry.read_bytes() + b"\n# update one\n")
        changed_dispatcher = source_copy / "bridge_dispatcher.py"
        changed_dispatcher.write_bytes(
            changed_dispatcher.read_bytes() + b"\n# update two\n"
        )

        original_source = install_bridge.BRIDGE_SOURCE
        original_writer = install_bridge.write_bytes_atomic

        def fail_second_runtime_publish(path, content):
            if Path(path) == bridge_dir / "bridge_dispatcher.py":
                raise OSError("injected publish failure")
            return original_writer(path, content)

        install_bridge.BRIDGE_SOURCE = source_copy
        install_bridge.write_bytes_atomic = fail_second_runtime_publish
        try:
            with self.assertRaisesRegex(OSError, "injected publish failure"):
                install_bridge.install(
                    self.project,
                    self.script_dir,
                    force=True,
                    dry_run=False,
                )
        finally:
            install_bridge.BRIDGE_SOURCE = original_source
            install_bridge.write_bytes_atomic = original_writer

        self.assertEqual(
            (bridge_dir / "bridge_entry.py").read_bytes(),
            changed_entry.read_bytes(),
        )
        self.assertFalse(manifest_path.exists())
        with self.assertRaisesRegex(
            RuntimeError, "bridge_bundle_manifest_missing"
        ):
            self.execute_installed_wrapper()

    def test_repeat_install_is_completely_unchanged(self):
        first = install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )
        self.assertEqual(first["action"], "created")
        before = file_snapshot(self.root)

        second = install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )

        self.assertEqual(second["action"], "unchanged")
        self.assertEqual(second["wrapper"]["action"], "unchanged")
        self.assertEqual(second["gitignoreAction"], "unchanged")
        self.assertTrue(all(row["action"] == "unchanged" for row in second["files"]))
        self.assertEqual(file_snapshot(self.root), before)

    def test_forced_dry_run_does_not_rewrite_existing_files(self):
        install_bridge.install(
            self.project,
            self.script_dir,
            force=False,
            dry_run=False,
        )
        bridge_dir = self.project_dir / ".codesys-bridge"
        installed_handler = bridge_dir / "handlers" / "read_device_tree.py"
        wrapper = self.script_dir / install_bridge.WRAPPER_NAME
        gitignore = bridge_dir / ".gitignore"
        installed_handler.write_bytes(b"user handler\n")
        wrapper.write_bytes(b"user wrapper\n")
        gitignore.write_text("custom-entry\n", encoding="utf-8")
        before = file_snapshot(self.root)

        result = install_bridge.install(
            self.project,
            self.script_dir,
            force=True,
            dry_run=True,
        )

        self.assertEqual(result["action"], "updated")
        self.assertEqual(result["wrapper"]["action"], "updated")
        self.assertEqual(result["gitignoreAction"], "updated")
        self.assertEqual(file_snapshot(self.root), before)

    def test_live_bridge_blocks_upgrade_but_not_dry_run_inspection(self):
        bridge_dir = self.project_dir / ".codesys-bridge"
        bridge_dir.mkdir()
        (bridge_dir / "ready.json").write_text(
            json.dumps({
                "status": "running",
                "codesysPid": 12345,
                "projectPath": str(self.project),
            }),
            encoding="utf-8",
        )
        original = install_bridge.process_is_alive
        install_bridge.process_is_alive = lambda _pid: True
        try:
            inspected = install_bridge.install(
                self.project,
                self.script_dir,
                force=True,
                dry_run=True,
            )
            self.assertTrue(inspected["runtimeGate"]["blocked"])
            self.assertEqual(
                inspected["runtimeGate"]["reason"], "bridge_running"
            )
            with self.assertRaisesRegex(RuntimeError, "bridge_upgrade_blocked"):
                install_bridge.install(
                    self.project,
                    self.script_dir,
                    force=True,
                    dry_run=False,
                )
        finally:
            install_bridge.process_is_alive = original
        self.assertFalse(self.script_dir.exists())

    def test_running_bridge_liveness_probe_error_blocks_upgrade(self):
        bridge_dir = self.project_dir / ".codesys-bridge"
        bridge_dir.mkdir()
        (bridge_dir / "ready.json").write_text(
            json.dumps({
                "status": "running",
                "codesysPid": 12345,
                "projectPath": str(self.project),
            }),
            encoding="utf-8",
        )
        original = install_bridge.process_is_alive
        install_bridge.process_is_alive = lambda _pid: (
            (_ for _ in ()).throw(OSError(5, "access denied"))
        )
        try:
            inspected = install_bridge.install(
                self.project,
                self.script_dir,
                force=True,
                dry_run=True,
            )
            self.assertTrue(inspected["runtimeGate"]["blocked"])
            self.assertEqual(
                inspected["runtimeGate"]["reason"],
                "invalid_running_ready",
            )
            with self.assertRaisesRegex(
                RuntimeError, "invalid_running_ready"
            ):
                install_bridge.install(
                    self.project,
                    self.script_dir,
                    force=True,
                    dry_run=False,
                )
        finally:
            install_bridge.process_is_alive = original

    def test_malformed_running_pid_blocks_without_liveness_probe(self):
        bridge_dir = self.project_dir / ".codesys-bridge"
        bridge_dir.mkdir()
        original = install_bridge.process_is_alive
        install_bridge.process_is_alive = lambda _pid: (_ for _ in ()).throw(
            AssertionError("malformed PID must not reach liveness probe")
        )
        try:
            for invalid_pid in (False, 0, -1, "12345", 12345.0):
                with self.subTest(codesysPid=invalid_pid):
                    (bridge_dir / "ready.json").write_text(
                        json.dumps({
                            "status": "running",
                            "codesysPid": invalid_pid,
                            "projectPath": str(self.project),
                        }),
                        encoding="utf-8",
                    )
                    inspected = install_bridge.install(
                        self.project,
                        self.script_dir,
                        force=True,
                        dry_run=True,
                    )
                    self.assertTrue(inspected["runtimeGate"]["blocked"])
                    self.assertEqual(
                        inspected["runtimeGate"]["reason"],
                        "invalid_running_ready",
                    )
        finally:
            install_bridge.process_is_alive = original

    def test_queued_or_processing_request_blocks_upgrade(self):
        inbox = self.project_dir / ".codesys-bridge" / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "pending.request.json.processing").write_text(
            "{}", encoding="utf-8"
        )
        with self.assertRaisesRegex(RuntimeError, "pending_requests"):
            install_bridge.install(
                self.project,
                self.script_dir,
                force=True,
                dry_run=False,
            )

    def test_unknown_ready_status_fails_closed(self):
        bridge_dir = self.project_dir / ".codesys-bridge"
        bridge_dir.mkdir()
        (bridge_dir / "ready.json").write_text(
            json.dumps({"status": "mystery", "codesysPid": 12345}),
            encoding="utf-8",
        )
        inspected = install_bridge.install(
            self.project,
            self.script_dir,
            force=True,
            dry_run=True,
        )
        self.assertTrue(inspected["runtimeGate"]["blocked"])
        self.assertEqual(
            inspected["runtimeGate"]["reason"], "invalid_ready_status"
        )
        with self.assertRaisesRegex(RuntimeError, "invalid_ready_status"):
            install_bridge.install(
                self.project,
                self.script_dir,
                force=True,
                dry_run=False,
            )

    def test_runtime_gate_is_rechecked_under_ready_mutex_before_publish(self):
        events = []
        gates = iter((
            {"blocked": False, "reason": None},
            {"blocked": True, "reason": "pending_requests"},
        ))
        original_acquire = install_bridge.acquire_ready_mutex
        original_release = install_bridge.release_ready_mutex
        original_inspect = install_bridge.inspect_runtime_gate
        install_bridge.acquire_ready_mutex = lambda _project: (
            events.append("acquire") or "mutex"
        )
        install_bridge.release_ready_mutex = lambda handle: events.append(
            "release:" + handle
        )
        install_bridge.inspect_runtime_gate = lambda _bridge: (
            events.append("inspect") or next(gates)
        )
        try:
            with self.assertRaisesRegex(RuntimeError, "pending_requests"):
                install_bridge.install(
                    self.project,
                    self.script_dir,
                    force=True,
                    dry_run=False,
                )
        finally:
            install_bridge.acquire_ready_mutex = original_acquire
            install_bridge.release_ready_mutex = original_release
            install_bridge.inspect_runtime_gate = original_inspect
        self.assertEqual(
            events, ["acquire", "inspect", "inspect", "release:mutex"]
        )
        self.assertFalse(self.script_dir.exists())


class DeviceTreeTests(unittest.TestCase):
    def test_tree_reports_probed_text_read_and_write_capabilities(self):
        pou = TreeObject("Program")
        pou.has_textual_declaration = True
        pou.textual_declaration = TreeDocument("PROGRAM Program")
        pou.is_textlist = False
        text_list = TreeObject("Texts")
        text_list.is_textlist = True
        device = TreeObject(
            "Device", children=[pou, text_list], device=True
        )
        result = read_device_tree.run(TreeProject([device]), {})
        node = result["devices"][0]["children"][0]
        declaration = node["textCapabilities"]["declaration"]
        implementation = node["textCapabilities"]["implementation"]
        self.assertTrue(declaration["advertised"])
        self.assertTrue(declaration["readable"])
        self.assertTrue(declaration["writable"])
        self.assertIsNone(declaration["error"])
        self.assertFalse(implementation["advertised"])
        self.assertFalse(implementation["readable"])
        self.assertFalse(implementation["writable"])
        self.assertEqual(
            node["textListMarker"],
            {"available": True, "isTextList": False, "error": None},
        )
        self.assertEqual(
            result["devices"][0]["children"][1]["textListMarker"],
            {"available": True, "isTextList": True, "error": None},
        )
        self.assertEqual(
            result["devices"][0]["textListMarker"],
            {"available": False, "isTextList": None, "error": None},
        )

    def test_max_nodes_is_global_across_top_level_devices(self):
        devices = [
            TreeObject("Device%d" % index, device=True)
            for index in range(1, 4)
        ]
        result = read_device_tree.run(
            TreeProject(devices),
            {"maxDepth": 8, "maxNodes": 2},
        )

        self.assertEqual(result["returnedNodeCount"], 2)
        self.assertEqual(result["returnedTopLevelDeviceCount"], 2)
        self.assertEqual(result["omittedTopLevelDeviceCount"], 1)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncationReasons"], ["max_nodes"])
        self.assertEqual(len(result["devices"]), 2)

    def test_nested_limit_marks_the_partial_parent(self):
        children = [TreeObject("Child%d" % index) for index in range(3)]
        project = TreeProject([TreeObject("Device", children, device=True)])
        result = read_device_tree.run(
            project,
            {"maxDepth": 8, "maxNodes": 2},
        )

        self.assertEqual(result["returnedNodeCount"], 2)
        self.assertEqual(len(result["devices"][0]["children"]), 1)
        self.assertEqual(result["devices"][0]["truncated"], "max_nodes")
        self.assertEqual(result["truncationReasons"], ["max_nodes"])

    def test_max_depth_only_reports_real_omitted_descendants(self):
        leaf = TreeObject("Leaf")
        branch = TreeObject("Branch", [leaf])
        result = read_device_tree.run(
            TreeProject([TreeObject("Device", [branch], device=True)]),
            {"maxDepth": 1, "maxNodes": 100},
        )
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncationReasons"], ["max_depth"])
        self.assertEqual(
            result["devices"][0]["children"][0]["truncated"],
            "max_depth",
        )

        no_descendants = read_device_tree.run(
            TreeProject([TreeObject("Device", [TreeObject("Leaf")], device=True)]),
            {"maxDepth": 1, "maxNodes": 100},
        )
        self.assertFalse(no_descendants["truncated"])
        self.assertEqual(no_descendants["truncationReasons"], [])


class LifecycleHandlerTests(unittest.TestCase):
    def assert_json_safe_after_close(self, result):
        encoded = json.dumps(result, sort_keys=True)
        self.assertIn('"projectClosed": true', encoded)

    def test_close_saves_by_default_and_never_reads_closed_project(self):
        project = ClosedGuardProject(dirty=True)
        result = close_project.run(project, {})

        self.assertTrue(project.closed)
        self.assertEqual(project.save_calls, 1)
        self.assertEqual(project.close_calls, 1)
        self.assertTrue(result["projectDirtyBefore"])
        self.assertFalse(result["projectDirtyAfterSave"])
        self.assertIsNone(result["projectDirtyAfter"])
        self.assertEqual(result["_bridgeAction"], "stop_bridge")
        self.assert_json_safe_after_close(result)

    def test_close_no_save_preserves_pre_close_dirty_snapshot(self):
        project = ClosedGuardProject(dirty=True)
        result = close_project.run(project, {"save": False})

        self.assertEqual(project.save_calls, 0)
        self.assertTrue(result["projectDirtyAfterSave"])
        self.assertFalse(result["saveRequested"])
        self.assert_json_safe_after_close(result)

    def test_exit_saves_then_returns_serializable_deferred_exit_action(self):
        project = ClosedGuardProject(dirty=True)
        result = exit_ide.run(project, {})

        self.assertTrue(project.closed)
        self.assertEqual(project.save_calls, 1)
        self.assertTrue(result["ideExitRequested"])
        self.assertEqual(result["_bridgeAction"], "exit_ide")
        self.assertIsNone(result["projectDirtyAfter"])
        self.assert_json_safe_after_close(result)


if __name__ == "__main__":
    unittest.main()
