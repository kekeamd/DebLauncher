# Fichier réalisé avec une assistance IA.
"""Tests complets du lanceur DebLauncher (`deblauncher-run`)."""

import ast
import contextlib
import errno
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-run")
HOST_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-host")


def load_script(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def proc(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def fake_process(returncode=0, stderr=b"", wait_error=None):
    process = SimpleNamespace(stderr=io.BytesIO(stderr), wait=mock.Mock())
    if wait_error is not None:
        process.wait.side_effect = wait_error
    else:
        process.wait.return_value = returncode
    return process


class RunnerTestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "data")
        os.makedirs(self.data)
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": self.temp.name,
                "DEBLAUNCHER_DATA_DIR": self.data,
                "LC_ALL": "C",
                "LC_MESSAGES": "",
                "LANG": "",
                "LANGUAGE": "",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.module = load_script("deblauncher_run_unit_test", RUN_SCRIPT)

    def write_state(self, payload):
        with open(
            os.path.join(self.data, "state.json"), "w", encoding="utf-8"
        ) as handle:
            json.dump(payload, handle)

    def write_ref(self, name, pid, start_time, container="deblauncher", app_id="gimp"):
        directory = self.module._refs_dir()
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "pid": pid,
                    "start_time": start_time,
                    "container": container,
                    "app_id": app_id,
                    "created_at": 1,
                },
                handle,
            )
        return path

    def refs_entries(self):
        directory = self.module._refs_dir()
        if not os.path.isdir(directory):
            return []
        return sorted(os.listdir(directory))

    def hold_operation_lock(self):
        path = os.path.join(self.data, "locks", "operation.lock")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    def base_patches(self, stack, parsed=None, running=True):
        if parsed is None:
            parsed = ("deblauncher", "gimp", ["gimp"])
        stack.enter_context(
            mock.patch.object(self.module, "_parse_args", return_value=parsed)
        )
        stack.enter_context(
            mock.patch.object(self.module, "_acquire_lock", return_value=101)
        )
        stack.enter_context(mock.patch.object(self.module, "_release_lock"))
        stack.enter_context(
            mock.patch.object(self.module, "_remove_stale_refs")
        )
        stack.enter_context(
            mock.patch.object(
                self.module, "_container_running", return_value=running
            )
        )
        cancel = stack.enter_context(
            mock.patch.object(self.module, "_cancel_timer")
        )
        arm = stack.enter_context(mock.patch.object(self.module, "_arm_timer"))
        notify = stack.enter_context(mock.patch.object(self.module, "_notify"))
        return cancel, arm, notify


class ParseArgsTest(RunnerTestBase):
    def test_unknown_argument_is_rejected(self):
        with mock.patch.object(self.module, "_notify") as notify, \
             contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(self.module._parse_args(["--inconnu"]))
        self.assertIn("Argument inconnu : --inconnu", err.getvalue())
        self.assertFalse(notify.called)

    def test_missing_option_values_are_rejected(self):
        for argv in (
            ["--container"],
            ["--app-id"],
            ["--container", "deblauncher", "--app-id"],
        ):
            with self.subTest(argv=argv):
                with mock.patch.object(self.module, "_notify"), \
                     contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertIsNone(self.module._parse_args(argv))
                self.assertIn("Argument inconnu", err.getvalue())

    def test_invalid_app_id_and_container_are_rejected(self):
        cases = [
            ["--container", "deblauncher-1", "--app-id", "gimp", "--", "gimp"],
            ["--container", "deblauncher\n", "--app-id", "gimp", "--", "gimp"],
            ["--container", "../evil", "--app-id", "gimp", "--", "gimp"],
            ["--container", "deblauncher", "--app-id", "GIMP", "--", "gimp"],
            ["--container", "deblauncher", "--app-id", "gimp\n", "--", "gimp"],
            ["--container", "deblauncher", "--app-id", "Bad/App", "--", "gimp"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                with mock.patch.object(self.module, "_notify") as notify:
                    self.assertIsNone(self.module._parse_args(argv))
                self.assertTrue(notify.called)

    def test_missing_command_and_nul_are_rejected(self):
        cases = [
            ["--container", "deblauncher", "--app-id", "gimp"],
            ["--container", "deblauncher", "--app-id", "gimp", "--"],
            ["--container", "deblauncher", "--app-id", "gimp", "--", "a\x00b"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                with mock.patch.object(self.module, "_notify") as notify:
                    self.assertIsNone(self.module._parse_args(argv))
                self.assertTrue(notify.called)

    def test_arguments_after_separator_are_preserved(self):
        parsed = self.module._parse_args(
            [
                "--container", "deblauncher",
                "--app-id", "gimp",
                "--", "--container", "autre", "-x", "a b", "", "%U",
            ]
        )
        self.assertEqual(
            parsed,
            (
                "deblauncher",
                "gimp",
                ["--container", "autre", "-x", "a b", "", "%U"],
            ),
        )


class IdleSecondsAndOperationTest(RunnerTestBase):
    def test_idle_seconds_bounds(self):
        self.assertEqual(self.module._idle_seconds(), 120)
        for value, expected in (
            (-5, 30),
            (0, 30),
            (5, 30),
            (30, 30),
            (120, 120),
            (3600, 3600),
            (99999, 3600),
        ):
            with self.subTest(value=value):
                self.write_state({"settings": {"container_idle_stop_seconds": value}})
                self.assertEqual(self.module._idle_seconds(), expected)

    def test_idle_seconds_ignores_invalid_values(self):
        for payload in (
            {"settings": {"container_idle_stop_seconds": True}},
            {"settings": {"container_idle_stop_seconds": False}},
            {"settings": {"container_idle_stop_seconds": 45.0}},
            {"settings": {"container_idle_stop_seconds": "45"}},
            {"settings": {}},
            {"settings": None},
            [],
        ):
            with self.subTest(payload=payload):
                self.write_state(payload)
                self.assertEqual(self.module._idle_seconds(), 120)
        with open(
            os.path.join(self.data, "state.json"), "w", encoding="utf-8"
        ) as handle:
            handle.write("{")
        self.assertEqual(self.module._idle_seconds(), 120)

    def test_cleanup_journal_without_lock_allows_launch(self):
        self.write_state(
            {
                "apps": [{"id": "gimp", "package_name": "gimp"}],
                "pending_operation": {
                    "type": "uninstall",
                    "container_name": "deblauncher",
                    "package_name": "gimp",
                    "step": "cleanup",
                },
            }
        )
        self.assertFalse(
            self.module._operation_blocks_launch("deblauncher", "gimp")
        )

    def test_active_operation_in_same_container_blocks_launch(self):
        fd = self.hold_operation_lock()
        try:
            self.write_state(
                {
                    "pending_operation": {
                        "type": "update",
                        "container_name": "deblauncher-2",
                    }
                }
            )
            self.assertFalse(
                self.module._operation_blocks_launch("deblauncher", "gimp")
            )
            self.assertTrue(
                self.module._operation_blocks_launch("deblauncher-2", "gimp")
            )
            self.write_state({"pending_operation": {"type": "remove_all"}})
            self.assertTrue(
                self.module._operation_blocks_launch("deblauncher", "gimp")
            )
            self.assertTrue(
                self.module._operation_blocks_launch("deblauncher-2", "gimp")
            )
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_interrupted_update_of_other_app_allows_launch(self):
        self.write_state(
            {
                "apps": [
                    {"id": "gimp", "package_name": "gimp"},
                    {"id": "obsidian", "package_name": "obsidian"},
                ],
                "pending_operation": {
                    "type": "update",
                    "container_name": "deblauncher",
                    "package_name": "obsidian",
                    "step": "updating",
                },
            }
        )
        self.assertFalse(
            self.module._operation_blocks_launch("deblauncher", "gimp")
        )
        self.assertTrue(
            self.module._operation_blocks_launch("deblauncher", "obsidian")
        )

    def test_operation_blocks_launch_handles_invalid_json(self):
        with open(
            os.path.join(self.data, "state.json"), "w", encoding="utf-8"
        ) as handle:
            handle.write("{")
        self.assertFalse(
            self.module._operation_blocks_launch("deblauncher", "gimp")
        )

    def test_abort_if_operation_notifies(self):
        with mock.patch.object(
            self.module, "_operation_blocks_launch", return_value=True
        ), mock.patch.object(self.module, "_notify") as notify:
            self.assertTrue(self.module._abort_if_operation("deblauncher", "gimp"))
        notify.assert_called_once_with(
            "An operation is in progress on this container or this application, try again later."
        )
        with mock.patch.object(
            self.module, "_operation_blocks_launch", return_value=False
        ), mock.patch.object(self.module, "_notify") as notify:
            self.assertFalse(self.module._abort_if_operation("deblauncher", "gimp"))
        self.assertFalse(notify.called)


class ContainerRunningTest(RunnerTestBase):
    def test_container_running_reads_podman_state(self):
        with mock.patch.object(self.module.subprocess, "run") as run:
            run.return_value = proc(
                0, json.dumps([{"State": {"Running": True}}]), ""
            )
            self.assertTrue(self.module._container_running("deblauncher"))
            run.assert_called_once_with(
                ["podman", "inspect", "deblauncher"],
                stdout=self.module.subprocess.PIPE,
                stderr=self.module.subprocess.DEVNULL,
                text=True,
                timeout=15,
            )
            run.return_value = proc(
                0, json.dumps([{"State": {"Running": False}}]), ""
            )
            self.assertFalse(self.module._container_running("deblauncher"))

    def test_container_running_treats_errors_as_stopped(self):
        cases = [
            mock.Mock(return_value=proc(1, "", "")),
            mock.Mock(return_value=proc(0, "{", "")),
            mock.Mock(return_value=proc(0, "[]", "")),
            mock.Mock(return_value=proc(0, json.dumps([{"State": {}}]), "")),
            mock.Mock(side_effect=FileNotFoundError("podman")),
            mock.Mock(side_effect=self.module.subprocess.TimeoutExpired("podman", 15)),
        ]
        for run in cases:
            with self.subTest(run=run):
                with mock.patch.object(self.module.subprocess, "run", run):
                    self.assertFalse(self.module._container_running("deblauncher"))


class TimerHelpersTest(RunnerTestBase):
    def test_cancel_timer_uses_pattern_and_tolerates_errors(self):
        with mock.patch.object(self.module.subprocess, "run") as run:
            self.module._cancel_timer("deblauncher-2")
            run.assert_called_once_with(
                [
                    "systemctl", "--user", "stop",
                    "deblauncher-idle-deblauncher-2--*.timer",
                ],
                stdout=self.module.subprocess.DEVNULL,
                stderr=self.module.subprocess.DEVNULL,
                timeout=15,
            )
        for error in (
            OSError("absent"),
            self.module.subprocess.TimeoutExpired("systemctl", 15),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(
                    self.module.subprocess, "run", side_effect=error
                ) as run:
                    self.module._cancel_timer("deblauncher")
                self.assertTrue(run.called)

    def test_arm_timer_skips_missing_host_script(self):
        with mock.patch.object(self.module.os.path, "exists", return_value=False), \
             mock.patch.object(self.module.subprocess, "run") as run:
            self.module._arm_timer("deblauncher")
        self.assertFalse(run.called)

    def test_arm_timer_reads_state_seconds(self):
        self.write_state({"settings": {"container_idle_stop_seconds": 45}})
        with mock.patch.object(self.module.os.path, "exists", return_value=True), \
             mock.patch.object(self.module.subprocess, "run") as run:
            self.module._arm_timer("deblauncher")
        argv = run.call_args[0][0]
        self.assertEqual(argv, [HOST_SCRIPT, "arm-idle-timer"])
        self.assertEqual(
            json.loads(run.call_args[1]["input"]),
            {"container": "deblauncher", "seconds": 45},
        )
        self.assertEqual(run.call_args[1]["timeout"], 30)
        self.assertIs(run.call_args[1]["stdout"], self.module.subprocess.DEVNULL)
        self.assertIs(run.call_args[1]["stderr"], self.module.subprocess.DEVNULL)
        self.assertTrue(run.call_args[1]["text"])

    def test_arm_timer_ignores_subprocess_errors(self):
        for error in (
            OSError("absent"),
            self.module.subprocess.TimeoutExpired("host", 30),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(self.module.os.path, "exists", return_value=True), \
                     mock.patch.object(self.module.subprocess, "run", side_effect=error):
                    self.module._arm_timer("deblauncher")


class ReferencesTest(RunnerTestBase):
    def test_remove_stale_refs_cleans_stale_entries_and_keeps_active(self):
        def start_time(pid):
            return {4242: "100", 4243: "0"}.get(pid)

        active = self.write_ref("4242-100.json", 4242, "100")
        changed = self.write_ref("4243-100.json", 4243, "100")
        dead = self.write_ref("9999-100.json", 9999, "100")
        bad = os.path.join(self.module._refs_dir(), "bad.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("{")
        temporary = os.path.join(self.module._refs_dir(), "x.tmp")
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write("x")
        notes = os.path.join(self.module._refs_dir(), "notes.txt")
        with open(notes, "w", encoding="utf-8") as handle:
            handle.write("x")
        with mock.patch.object(
            self.module, "_process_start_time", side_effect=start_time
        ):
            self.module._remove_stale_refs()
        self.assertTrue(os.path.exists(active))
        self.assertTrue(os.path.exists(notes))
        for path in (changed, dead, bad, temporary):
            self.assertFalse(os.path.exists(path))

    def test_active_refs_returns_valid_and_ignores_unreadable(self):
        def start_time(pid):
            return {4242: "100", 4243: "200"}.get(pid)

        first = self.write_ref("4242-100.json", 4242, "100", app_id="gimp")
        second = self.write_ref("4243-200.json", 4243, "200", app_id="inkscape")
        bad = os.path.join(self.module._refs_dir(), "bad.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("{")
        notes = os.path.join(self.module._refs_dir(), "notes.txt")
        with open(notes, "w", encoding="utf-8") as handle:
            handle.write("x")
        with mock.patch.object(
            self.module, "_process_start_time", side_effect=start_time
        ):
            refs = self.module._active_refs()
        self.assertEqual(
            {item["app_id"] for item in refs},
            {"gimp", "inkscape"},
        )
        self.assertEqual(len(refs), 2)
        self.assertTrue(os.path.exists(first))
        self.assertTrue(os.path.exists(second))
        self.assertFalse(os.path.exists(bad))
        self.assertTrue(os.path.exists(notes))


class LockAndNotifyTest(RunnerTestBase):
    def test_acquire_and_release_lock(self):
        path = os.path.join(self.data, "locks", "container-deblauncher.lock")
        first = self.module._acquire_lock(path, 0.5)
        self.assertIsNotNone(first)
        self.assertTrue(os.path.exists(path))
        self.module._release_lock(first)
        second = self.module._acquire_lock(path, 0.5)
        self.assertIsNotNone(second)
        self.module._release_lock(second)

    def test_acquire_lock_waits_then_succeeds(self):
        path = os.path.join(self.data, "locks", "container-deblauncher.lock")
        busy = OSError(errno.EAGAIN, "occupé")
        with mock.patch.object(
            self.module.fcntl, "flock", side_effect=[busy, None]
        ) as flock, mock.patch.object(self.module.time, "sleep") as sleep, \
             mock.patch.object(
                 self.module.time, "monotonic", side_effect=[0.0, 0.0]
             ):
            fd = self.module._acquire_lock(path, 1.0)
        self.assertIsNotNone(fd)
        try:
            self.assertEqual(flock.call_count, 2)
            sleep.assert_called_once_with(0.1)
        finally:
            os.close(fd)

    def test_acquire_lock_notifies_once_after_wait_notice(self):
        path = os.path.join(self.data, "locks", "container-deblauncher.lock")
        busy = OSError(errno.EAGAIN, "occupé")
        on_wait = mock.Mock()
        with mock.patch.object(
            self.module.fcntl, "flock", side_effect=[busy, busy, None]
        ), mock.patch.object(self.module.time, "sleep"), \
             mock.patch.object(
                 self.module.time, "monotonic", side_effect=[0.0, 0.0, 3.0]
             ):
            fd = self.module._acquire_lock(
                path, 10.0, on_wait=on_wait, wait_notice=2.0
            )
        self.assertIsNotNone(fd)
        try:
            on_wait.assert_called_once_with()
        finally:
            os.close(fd)

    def test_acquire_lock_times_out_when_held(self):
        path = os.path.join(self.data, "locks", "container-deblauncher.lock")
        first = self.module._acquire_lock(path, 0.1)
        self.assertIsNotNone(first)
        try:
            with mock.patch.object(self.module.time, "sleep") as sleep:
                second = self.module._acquire_lock(path, 0.0)
            self.assertIsNone(second)
            self.assertFalse(sleep.called)
        finally:
            self.module._release_lock(first)

    def test_acquire_lock_reraises_unexpected_flock_error(self):
        path = os.path.join(self.data, "locks", "container-deblauncher.lock")
        error = OSError(errno.EINVAL, "invalide")
        with mock.patch.object(self.module.fcntl, "flock", side_effect=error):
            with self.assertRaises(OSError):
                self.module._acquire_lock(path, 1.0)

    def test_release_lock_none_and_fd(self):
        with mock.patch.object(self.module.fcntl, "flock") as flock, \
             mock.patch.object(self.module.os, "close") as close:
            self.module._release_lock(None)
            self.assertFalse(flock.called)
            self.assertFalse(close.called)
            self.module._release_lock(12)
            flock.assert_called_once_with(12, fcntl.LOCK_UN)
            close.assert_called_once_with(12)

    def test_notify_uses_notify_send_when_present(self):
        with mock.patch.object(
            self.module.shutil, "which", return_value="/usr/bin/notify-send"
        ), mock.patch.object(self.module.subprocess, "run") as run, \
             contextlib.redirect_stderr(io.StringIO()) as err:
            run.return_value = proc(0, "", "")
            self.module._notify("message de test")
        self.assertEqual(err.getvalue(), "")
        run.assert_called_once_with(
            [
                "/usr/bin/notify-send",
                "--app-name",
                "DebLauncher",
                "DebLauncher",
                "message de test",
            ],
            stdout=self.module.subprocess.DEVNULL,
            stderr=self.module.subprocess.DEVNULL,
            timeout=10,
        )

    def test_notify_falls_back_to_stderr_when_absent_or_failing(self):
        with mock.patch.object(self.module.shutil, "which", return_value=None), \
             mock.patch.object(self.module.subprocess, "run") as run, \
             contextlib.redirect_stderr(io.StringIO()) as err:
            self.module._notify("message absent")
        self.assertIn("message absent", err.getvalue())
        self.assertFalse(run.called)
        for error in (
            OSError("échec"),
            self.module.subprocess.TimeoutExpired("notify-send", 10),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(
                    self.module.shutil, "which", return_value="/usr/bin/notify-send"
                ), mock.patch.object(
                    self.module.subprocess, "run", side_effect=error
                ), contextlib.redirect_stderr(io.StringIO()) as err:
                    self.module._notify("message échec")
                self.assertIn("message échec", err.getvalue())

    def test_notify_falls_back_to_stderr_when_notify_send_returns_nonzero(self):
        with mock.patch.object(
            self.module.shutil, "which", return_value="/usr/bin/notify-send"
        ), mock.patch.object(
            self.module.subprocess, "run", return_value=proc(1, "", "échec")
        ) as run, contextlib.redirect_stderr(io.StringIO()) as err:
            self.module._notify("message code retour")
        self.assertTrue(run.called)
        self.assertIn("message code retour", err.getvalue())


class RunnerMessagesTest(RunnerTestBase):
    def test_every_notify_message_exists_in_french_messages(self):
        with open(RUN_SCRIPT, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        messages = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Name) or node.func.id != "_t":
                continue
            if not node.args:
                continue
            literal = node.args[0]
            if isinstance(literal, ast.Constant) and isinstance(literal.value, str):
                messages.add(literal.value)
        self.assertTrue(messages)
        self.assertEqual(messages, set(self.module.FRENCH_MESSAGES))

    def test_language_selection(self):
        cases = [
            ({"LANG": "fr_FR.UTF-8"}, True, "Le conteneur est occupé, réessayez dans un instant."),
            ({"LANG": "en_US.UTF-8"}, False, "The container is busy, try again shortly."),
            ({"LANG": "en_US.UTF-8", "LANGUAGE": "fr:en"}, True, "Le conteneur est occupé, réessayez dans un instant."),
            ({"LANG": "fr_FR.UTF-8", "LC_ALL": "C"}, False, "The container is busy, try again shortly."),
            ({"LANGUAGE": "fr"}, False, "The container is busy, try again shortly."),
        ]
        for env, expected_french, expected_message in cases:
            values = {
                "LC_ALL": "",
                "LC_MESSAGES": "",
                "LANG": "",
                "LANGUAGE": "",
            }
            values.update(env)
            with self.subTest(env=env), mock.patch.dict(os.environ, values):
                self.assertEqual(
                    self.module._lang_is_french(), expected_french
                )
                self.assertEqual(
                    self.module._t("The container is busy, try again shortly."),
                    expected_message,
                )

    def test_abort_notifies_in_french_with_french_locale(self):
        with mock.patch.dict(
            os.environ,
            {"LC_ALL": "", "LC_MESSAGES": "", "LANG": "fr_FR.UTF-8", "LANGUAGE": ""},
        ), mock.patch.object(
            self.module, "_operation_blocks_launch", return_value=True
        ), mock.patch.object(self.module, "_notify") as notify:
            self.assertTrue(self.module._abort_if_operation("deblauncher", "gimp"))
        notify.assert_called_once_with(
            "Une opération est en cours sur ce conteneur ou cette application, réessayez plus tard."
        )


class MainTest(RunnerTestBase):
    def test_invalid_arguments_return_2_and_notify(self):
        with mock.patch.object(self.module, "_notify") as notify:
            code = self.module.main(
                [
                    "deblauncher-run",
                    "--container", "deblauncher-1",
                    "--app-id", "gimp",
                    "--", "gimp",
                ]
            )
        self.assertEqual(code, 2)
        notify.assert_called_once_with(
            "Invalid launcher: invalid container name."
        )
        self.assertEqual(self.refs_entries(), [])
        with mock.patch.object(self.module, "_notify") as notify:
            code = self.module.main(
                ["deblauncher-run", "--app-id", "gimp", "--", "gimp"]
            )
        self.assertEqual(code, 2)
        notify.assert_called_once_with(
            "Invalid launcher: missing container name."
        )

    def test_busy_lock_returns_1_without_launch(self):
        lock_path = os.path.join(
            self.module._locks_dir(), "container-deblauncher.lock"
        )
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with mock.patch.object(
                self.module, "_parse_args",
                return_value=("deblauncher", "gimp", ["gimp"]),
            ), mock.patch.object(self.module, "LAUNCH_LOCK_TIMEOUT", 0.0), \
                 mock.patch.object(self.module, "_notify") as notify, \
                 mock.patch.object(self.module.subprocess, "run") as run:
                code = self.module.main(["deblauncher-run"])
            self.assertEqual(code, 1)
            notify.assert_called_once_with(
                "The container is busy, try again shortly."
            )
            self.assertFalse(run.called)
            self.assertEqual(self.refs_entries(), [])
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_launch_waits_past_ref_timeout_for_container_lock(self):
        self.assertGreater(self.module.LAUNCH_LOCK_TIMEOUT, 120)
        lock_path = os.path.join(
            self.module._locks_dir(), "container-deblauncher.lock"
        )
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def release_later():
            time.sleep(0.15)
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

        releaser = threading.Thread(target=release_later)
        releaser.start()
        try:
            with mock.patch.object(
                self.module, "_parse_args",
                return_value=("deblauncher", "gimp", ["gimp"]),
            ), mock.patch.object(self.module, "REF_LOCK_TIMEOUT", 0.05), \
                 mock.patch.object(self.module, "_remove_stale_refs"), \
                 mock.patch.object(
                     self.module, "_abort_if_operation", return_value=False
                 ), \
                 mock.patch.object(
                     self.module, "_container_running", return_value=True
                 ), \
                 mock.patch.object(self.module, "_cancel_timer"), \
                 mock.patch.object(self.module, "_arm_timer"), \
                 mock.patch.object(self.module, "_notify") as notify, \
                 mock.patch.object(
                     self.module.subprocess, "Popen",
                     return_value=fake_process(0),
                 ):
                code = self.module.main(["deblauncher-run"])
            self.assertEqual(code, 0)
            self.assertFalse(
                any(
                    call.args
                    and call.args[0] == "The container is busy, try again shortly."
                    for call in notify.call_args_list
                )
            )
        finally:
            releaser.join()
            self.assertEqual(self.refs_entries(), [])

    def test_operation_in_progress_returns_1_without_ref_or_launch(self):
        self.write_state(
            {
                "pending_operation": {
                    "type": "update",
                    "container_name": "deblauncher",
                }
            }
        )
        with contextlib.ExitStack() as stack:
            cancel, arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(
                    self.module, "_operation_lock_held", return_value=True
                )
            )
            running = stack.enter_context(
                mock.patch.object(self.module, "_container_running")
            )
            stack.enter_context(
                mock.patch.object(self.module, "_add_ref")
            )
            run = stack.enter_context(
                mock.patch.object(self.module.subprocess, "run")
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 1)
        self.assertTrue(notify.called)
        self.assertFalse(cancel.called)
        self.assertFalse(arm.called)
        self.assertFalse(running.called)
        self.assertFalse(run.called)
        self.assertEqual(self.refs_entries(), [])

    def test_add_ref_failure_returns_1_without_timer_or_launch(self):
        for error in (None, PermissionError("refus"), OSError("disque plein")):
            with self.subTest(error=type(error).__name__ if error else "None"):
                with contextlib.ExitStack() as stack:
                    cancel, arm, notify = self.base_patches(stack)
                    stack.enter_context(
                        mock.patch.object(
                            self.module, "_abort_if_operation", return_value=False
                        )
                    )
                    if error is None:
                        stack.enter_context(
                            mock.patch.object(self.module, "_add_ref", return_value=None)
                        )
                    else:
                        stack.enter_context(
                            mock.patch.object(self.module, "_add_ref", side_effect=error)
                        )
                    running = stack.enter_context(
                        mock.patch.object(self.module, "_container_running")
                    )
                    run = stack.enter_context(
                        mock.patch.object(self.module.subprocess, "run")
                    )
                    code = self.module.main(["deblauncher-run"])
                self.assertEqual(code, 1)
                notify.assert_called_once_with(
                    "Cannot record the application launch."
                )
                self.assertFalse(cancel.called)
                self.assertFalse(arm.called)
                self.assertFalse(running.called)
                self.assertFalse(run.called)
                self.assertEqual(self.refs_entries(), [])

    def test_cancel_timer_precedes_launch_and_return_code_is_propagated(self):
        events = []

        def cancel(container):
            events.append(("cancel", container))

        def arm(container):
            events.append(("arm", container))

        def popen(argv, **kwargs):
            events.append(("run", list(argv)))
            return fake_process(7)

        with contextlib.ExitStack() as stack:
            cancel_mock, arm_mock, notify = self.base_patches(stack)
            cancel_mock.side_effect = cancel
            arm_mock.side_effect = arm
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            run_mock = stack.enter_context(
                mock.patch.object(self.module.subprocess, "Popen", side_effect=popen)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 7)
        self.assertEqual(
            events,
            [
                ("cancel", "deblauncher"),
                ("run", ["distrobox", "enter", "deblauncher", "--", "gimp"]),
                ("arm", "deblauncher"),
            ],
        )
        self.assertEqual(run_mock.call_count, 1)
        self.assertFalse(notify.called)
        self.assertEqual(self.refs_entries(), [])

    def test_stopped_container_is_started_before_launch(self):
        events = []

        def cancel(container):
            events.append(("cancel", container))

        def start_run(argv, **kwargs):
            events.append(("run", list(argv), kwargs))
            return proc(0, "", "")

        def popen(argv, **kwargs):
            events.append(("run", list(argv), kwargs))
            return fake_process(0)

        with contextlib.ExitStack() as stack:
            cancel_mock, arm_mock, _notify = self.base_patches(
                stack, running=False
            )
            cancel_mock.side_effect = cancel
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(self.module.subprocess, "run", side_effect=start_run)
            )
            stack.enter_context(
                mock.patch.object(self.module.subprocess, "Popen", side_effect=popen)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertEqual(events[0], ("cancel", "deblauncher"))
        self.assertEqual(
            events[1][1],
            ["distrobox", "enter", "deblauncher", "--", "true"],
        )
        self.assertEqual(events[1][2]["timeout"], 180)
        self.assertEqual(
            events[2][1],
            ["distrobox", "enter", "deblauncher", "--", "gimp"],
        )
        self.assertTrue(arm_mock.called)
        self.assertEqual(self.refs_entries(), [])

    def test_container_start_failure_removes_ref_and_notifies(self):
        with contextlib.ExitStack() as stack:
            cancel, arm, notify = self.base_patches(stack, running=False)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            run = stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "run",
                    return_value=proc(1, "", "Erreur de démarrage"),
                )
            )
            code = self.module.main(["deblauncher-run"])
            self.assertEqual(code, 1)
            self.assertEqual(run.call_count, 1)
            self.assertTrue(cancel.called)
            self.assertFalse(arm.called)
            notify.assert_called_once_with(
                "Cannot start the container.\n"
                "Technical details: Erreur de démarrage"
            )
            self.assertEqual(self.refs_entries(), [])

    def test_short_application_failure_notifies(self):
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[10.0, 13.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(3),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 3)
        notify.assert_called_once_with(
            "The application closed unexpectedly (code 3)."
        )
        self.assertEqual(self.refs_entries(), [])

    def test_launch_oserror_and_keyboard_interrupt_return_1(self):
        for error, expect_notify in (
            (OSError("absent"), True),
            (KeyboardInterrupt(), False),
        ):
            with self.subTest(error=type(error).__name__):
                with contextlib.ExitStack() as stack:
                    _cancel, arm, notify = self.base_patches(stack)
                    stack.enter_context(
                        mock.patch.object(
                            self.module, "_abort_if_operation", return_value=False
                        )
                    )
                    stack.enter_context(
                        mock.patch.object(
                            self.module.time, "monotonic", side_effect=[100.0, 110.0]
                        )
                    )
                    stack.enter_context(
                        mock.patch.object(
                            self.module.subprocess, "Popen", side_effect=error
                        )
                    )
                    code = self.module.main(["deblauncher-run"])
                self.assertEqual(code, 1)
                self.assertEqual(bool(notify.called), expect_notify)
                if expect_notify:
                    notify.assert_called_once_with(
                        "Cannot launch the application.\n"
                        "Technical details: absent"
                    )
                self.assertTrue(arm.called)
                self.assertEqual(self.refs_entries(), [])

    def test_short_launch_failure_notifies_only_once(self):
        for error, expect_notify in (
            (OSError("absent"), True),
            (KeyboardInterrupt(), False),
        ):
            with self.subTest(error=type(error).__name__):
                with contextlib.ExitStack() as stack:
                    _cancel, arm, notify = self.base_patches(stack)
                    stack.enter_context(
                        mock.patch.object(
                            self.module, "_abort_if_operation", return_value=False
                        )
                    )
                    stack.enter_context(
                        mock.patch.object(
                            self.module.time, "monotonic", side_effect=[10.0, 11.0]
                        )
                    )
                    stack.enter_context(
                        mock.patch.object(
                            self.module.subprocess, "Popen", side_effect=error
                        )
                    )
                    code = self.module.main(["deblauncher-run"])
                self.assertEqual(code, 1)
                if expect_notify:
                    notify.assert_called_once_with(
                        "Cannot launch the application.\n"
                        "Technical details: absent"
                    )
                else:
                    self.assertFalse(notify.called)
                self.assertTrue(arm.called)
                self.assertEqual(self.refs_entries(), [])

    def test_other_reference_prevents_timer_rearm(self):
        actual_start = self.module._process_start_time(os.getpid())
        self.assertIsNotNone(actual_start)

        def start_time(pid):
            if pid == 4242:
                return "100"
            if pid == os.getpid():
                return actual_start
            return None

        other = self.write_ref(
            "4242-100.json", 4242, "100", container="deblauncher", app_id="other"
        )
        with contextlib.ExitStack() as stack:
            _cancel, arm, _notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(
                    self.module, "_process_start_time", side_effect=start_time
                )
            )
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(0),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(arm.called)
        self.assertTrue(os.path.exists(other))
        self.assertEqual(self.refs_entries(), ["4242-100.json"])

    def test_other_container_reference_does_not_prevent_timer_rearm(self):
        actual_start = self.module._process_start_time(os.getpid())
        self.assertIsNotNone(actual_start)

        def start_time(pid):
            if pid == 4242:
                return "100"
            if pid == os.getpid():
                return actual_start
            return None

        other = self.write_ref(
            "4242-100.json", 4242, "100", container="deblauncher-2", app_id="other"
        )
        with contextlib.ExitStack() as stack:
            _cancel, arm, _notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(
                    self.module, "_process_start_time", side_effect=start_time
                )
            )
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(0),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertTrue(arm.called)
        self.assertTrue(os.path.exists(other))
        self.assertEqual(self.refs_entries(), ["4242-100.json"])

    def test_cleanup_journal_without_lock_launches_and_arms_timer(self):
        self.write_state(
            {
                "apps": [{"id": "gimp", "package_name": "gimp"}],
                "pending_operation": {
                    "type": "uninstall",
                    "container_name": "deblauncher",
                    "package_name": "gimp",
                    "step": "cleanup",
                },
            }
        )
        with contextlib.ExitStack() as stack:
            _cancel, arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_operation_lock_held", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(0),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(notify.called)
        self.assertTrue(arm.called)
        self.assertEqual(self.refs_entries(), [])

    def test_active_operation_refuses_launch_in_same_container(self):
        self.write_state(
            {
                "apps": [{"id": "gimp", "package_name": "gimp"}],
                "pending_operation": {
                    "type": "update",
                    "container_name": "deblauncher",
                    "package_name": "other",
                    "step": "updating",
                },
            }
        )
        fd = self.hold_operation_lock()
        try:
            with contextlib.ExitStack() as stack:
                _cancel, arm, notify = self.base_patches(stack)
                running = stack.enter_context(
                    mock.patch.object(self.module, "_container_running")
                )
                run = stack.enter_context(
                    mock.patch.object(self.module.subprocess, "run")
                )
                code = self.module.main(["deblauncher-run"])
            self.assertEqual(code, 1)
            self.assertTrue(notify.called)
            self.assertEqual(
                notify.call_args[0][0],
                "An operation is in progress on this container or this application, try again later.",
            )
            self.assertFalse(arm.called)
            self.assertFalse(running.called)
            self.assertFalse(run.called)
            self.assertEqual(self.refs_entries(), [])
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_interrupted_update_of_other_app_allows_launch(self):
        self.write_state(
            {
                "apps": [
                    {"id": "gimp", "package_name": "gimp"},
                    {"id": "obsidian", "package_name": "obsidian"},
                ],
                "pending_operation": {
                    "type": "update",
                    "container_name": "deblauncher",
                    "package_name": "obsidian",
                    "step": "updating",
                },
            }
        )
        with contextlib.ExitStack() as stack:
            _cancel, arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            run = stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(0),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(notify.called)
        self.assertTrue(run.called)
        self.assertTrue(arm.called)
        self.assertEqual(self.refs_entries(), [])

    def test_pending_operation_after_close_prevents_timer_rearm(self):
        def popen(argv, **kwargs):
            self.write_state(
                {
                    "apps": [{"id": "gimp", "package_name": "gimp"}],
                    "pending_operation": {
                        "type": "uninstall",
                        "container_name": "deblauncher",
                        "package_name": "gimp",
                        "step": "uninstalling",
                    },
                }
            )
            return fake_process(0)

        with contextlib.ExitStack() as stack:
            _cancel, arm, _notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(self.module.subprocess, "Popen", side_effect=popen)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(arm.called)
        self.assertEqual(self.refs_entries(), [])

    def test_reference_removed_even_if_final_lock_unavailable(self):
        with contextlib.ExitStack() as stack:
            _cancel, arm, _notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(
                    self.module, "_acquire_lock", side_effect=[101, None]
                )
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(0),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(arm.called)
        self.assertEqual(self.refs_entries(), [])


class LaunchErrorMessagesTest(RunnerTestBase):
    def test_lock_wait_notifies_busy_application_message(self):
        def acquire(path, timeout, on_wait=None, wait_notice=2.0):
            if on_wait is not None:
                on_wait()
            return 101

        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_acquire_lock", side_effect=acquire)
            )
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[100.0, 110.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "Popen",
                    return_value=fake_process(0),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        notify.assert_called_once_with(
            "The container is busy, the application will start next."
        )

    def test_container_start_exception_contains_technical_details(self):
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack, running=False)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "run", side_effect=OSError("panne")
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 1)
        notify.assert_called_once_with(
            "Cannot start the container.\nTechnical details: panne"
        )

    def test_container_start_detail_is_cut_to_200_characters(self):
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack, running=False)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess, "run",
                    return_value=proc(1, "", "x" * 250),
                )
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 1)
        notify.assert_called_once_with(
            "Cannot start the container.\nTechnical details: " + "x" * 200
        )

    def test_missing_library_notifies_even_after_five_seconds(self):
        stderr = (
            b"/opt/Freebuff/freebuff: error while loading shared libraries: "
            b"libasound.so.2: cannot open shared object file: "
            b"No such file or directory\n"
        )
        capture = SimpleNamespace(buffer=io.BytesIO())
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[10.0, 40.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess,
                    "Popen",
                    return_value=fake_process(127, stderr),
                )
            )
            stack.enter_context(
                mock.patch.object(self.module.sys, "stderr", capture)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 127)
        notify.assert_called_once_with(
            "The application cannot start: the library libasound.so.2 "
            "is missing from the container."
        )

    def test_short_failure_contains_last_error_line(self):
        capture = SimpleNamespace(buffer=io.BytesIO())
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[10.0, 12.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess,
                    "Popen",
                    return_value=fake_process(
                        1, "première ligne\nboom\n".encode("utf-8")
                    ),
                )
            )
            stack.enter_context(
                mock.patch.object(self.module.sys, "stderr", capture)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 1)
        notify.assert_called_once_with(
            "The application closed unexpectedly (code 1).\n"
            "Technical details: boom"
        )

    def test_success_does_not_notify_and_stderr_is_copied(self):
        stderr = b"ligne 1\nligne 2\n"
        capture = SimpleNamespace(buffer=io.BytesIO())
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[10.0, 12.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess,
                    "Popen",
                    return_value=fake_process(0, stderr),
                )
            )
            stack.enter_context(
                mock.patch.object(self.module.sys, "stderr", capture)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(notify.called)
        self.assertEqual(capture.buffer.getvalue(), stderr)

    def test_missing_library_line_with_zero_code_does_not_notify(self):
        stderr = (
            b"error while loading shared libraries: libasound.so.2: "
            b"cannot open shared object file\n"
        )
        capture = SimpleNamespace(buffer=io.BytesIO())
        with contextlib.ExitStack() as stack:
            _cancel, _arm, notify = self.base_patches(stack)
            stack.enter_context(
                mock.patch.object(self.module, "_abort_if_operation", return_value=False)
            )
            stack.enter_context(
                mock.patch.object(self.module.time, "monotonic", side_effect=[10.0, 12.0])
            )
            stack.enter_context(
                mock.patch.object(
                    self.module.subprocess,
                    "Popen",
                    return_value=fake_process(0, stderr),
                )
            )
            stack.enter_context(
                mock.patch.object(self.module.sys, "stderr", capture)
            )
            code = self.module.main(["deblauncher-run"])
        self.assertEqual(code, 0)
        self.assertFalse(notify.called)

    def test_new_messages_are_translated_in_french(self):
        with mock.patch.dict(
            os.environ,
            {
                "LC_ALL": "",
                "LC_MESSAGES": "",
                "LANG": "fr_FR.UTF-8",
                "LANGUAGE": "",
            },
        ):
            self.assertEqual(
                self.module._t(
                    "The application cannot start: the library %s is missing from the container."
                )
                % "libasound.so.2",
                "L'application ne peut pas démarrer : la bibliothèque "
                "libasound.so.2 manque dans le conteneur.",
            )
            self.assertEqual(
                self.module._t(
                    "The container is busy, the application will start next."
                ),
                "Le conteneur est occupé, l'application démarrera ensuite.",
            )
            self.assertEqual(
                self.module._t("Cannot start the container."),
                "Impossible de démarrer le conteneur.",
            )
            self.assertEqual(
                self.module._t("Cannot launch the application."),
                "Impossible de lancer l'application.",
            )
            self.assertEqual(self.module._t("Technical details:"), "Détails techniques :")
            with mock.patch.object(self.module, "_notify") as notify:
                self.module._notify_failure(
                    self.module._t("Cannot start the container."), "panne"
                )
            notify.assert_called_once_with(
                "Impossible de démarrer le conteneur.\n"
                "Détails techniques : panne"
            )
            with mock.patch.object(self.module, "_notify") as notify:
                self.module._notify_failure(
                    self.module._t("Cannot launch the application."), "panne"
                )
            notify.assert_called_once_with(
                "Impossible de lancer l'application.\n"
                "Détails techniques : panne"
            )


if __name__ == "__main__":
    unittest.main()
