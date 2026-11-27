"""Actual cross-process HWND tests; only disposable test windows are modified."""
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import server


@unittest.skipUnless(os.name == "nt" and os.environ.get("CODEX_LAUNCHER_INTEGRATION") == "1", "opt-in Windows integration")
class TaskbarWindowsTests(unittest.TestCase):
    def until(self, check, label):
        deadline = time.monotonic() + 15
        last = None
        while time.monotonic() < deadline:
            try:
                last = check()
                if last:
                    return last
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(.15)
        self.fail(f"Timed out waiting for {label}; last value={last}")

    def test_two_processes_live_preset_change_and_new_window(self):
        windows_ps = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
        clean_env = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
        with tempfile.TemporaryDirectory(prefix="codex-taskbar-test-") as directory:
            root = Path(directory)
            processes = []
            watchers = {}
            profiles = []
            try:
                with patch.multiple(server, DATA_ROOT=root, PROFILES_ROOT=root / "profiles", TASKBAR_PROCESSES=watchers):
                    for index, preset in enumerate(("codex-green", "codex-pink")):
                        probe_root = root / str(index)
                        probe_root.mkdir()
                        process = subprocess.Popen([windows_ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                                    str(server.ROOT / "test-taskbar-probe.ps1"), "-Root", str(probe_root)],
                                                   env=clean_env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                                   creationflags=subprocess.CREATE_NO_WINDOW)
                        processes.append(process)
                        profile = {"id": str(index), "name": "Taskbar probe", "iconKey": preset}
                        profiles.append(profile)
                        self.until(lambda: (probe_root / "probe-report.json").exists(), "probe HWND")
                        server.sync_taskbar_profile(profile, [process.pid])
                        def applied():
                            watcher = watchers[(profile["id"], process.pid)]
                            if watcher.poll() is not None:
                                raise RuntimeError((server.profile_root(profile["id"]) / f"taskbar-watcher-{process.pid}.log").read_text(encoding="utf-8", errors="replace"))
                            state = server.taskbar_state(profile, [process.pid])["taskbarStatus"]
                            if state == "error":
                                detail = (server.profile_root(profile["id"]) / f"taskbar-status-{process.pid}.json").read_text(encoding="utf-8")
                                raise RuntimeError(detail)
                            return state == "applied"
                        self.until(applied, "cross-process taskbar update")

                    def report(index):
                        return json.loads((root / str(index) / "probe-report.json").read_text(encoding="utf-8"))

                    for index, profile in enumerate(profiles):
                        app_id = server.taskbar_app_user_model_id(profile)
                        self.until(lambda: report(index)[0]["appId"] == app_id and report(index)[0]["icon"] != 0, "native identity and icon readback")
                    self.assertNotEqual(report(0)[0]["appId"], report(1)[0]["appId"])
                    self.assertNotEqual(report(0)[0]["icon"], report(1)[0]["icon"])

                    original = report(0)[0]
                    profiles[0]["iconKey"] = "codex-original"
                    server.sync_taskbar_profile(profiles[0], [processes[0].pid])
                    self.until(lambda: server.taskbar_state(profiles[0], [processes[0].pid])["taskbarStatus"] == "applied", "live preset update")
                    self.until(lambda: report(0)[0]["icon"] != original["icon"], "changed HWND icon")
                    self.assertEqual(report(0)[0]["appId"], original["appId"])

                    (root / "0" / "new-window").touch()
                    self.until(lambda: len(report(0)) == 2 and all(item["appId"] == original["appId"] and item["icon"] == report(0)[0]["icon"] for item in report(0)), "new window adoption")
                    self.assertEqual(len(watchers), 2, "preset updates must reuse the running watcher")
            finally:
                for process in [*watchers.values(), *processes]:
                    if process.poll() is None:
                        process.terminate()
                    process.wait(timeout=5)
                    if process.stderr:
                        error = process.stderr.read().decode(errors="replace")
                        process.stderr.close()
                        if error:
                            print(error)


if __name__ == "__main__":
    unittest.main()
