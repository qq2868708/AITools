import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import server


class ProfileTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.profile = {
            "id": "imported", "name": "中文配置", "sourceRoot": str(self.root / "original"),
            "sourceAppData": str(self.root / "roaming"), "tokenProtected": "encrypted",
            "workspace": str(self.root), "baseUrl": "https://example.invalid/v1",
            "model": "test", "wireApi": "responses", "contextWindow": "123456",
        }
        for name, value in {"PROFILES_ROOT": self.root / "profiles", "PROFILES_FILE": self.root / "profiles.json",
                            "DATA_ROOT": self.root, "PROCESSES": {}, "PROCESS_STARTED": {},
                            "PROCESS_STARTED_MONOTONIC": {}, "PROCESS_CONFIRMED": set()}.items():
            scope = patch.object(server, name, value)
            scope.start()
            self.addCleanup(scope.stop)

    def records(self, roaming, parent=100, child=101):
        user_data = str(roaming / "Codex" / "web" / "Codex")
        return [{"ProcessId": parent, "ParentProcessId": 1, "CommandLine": '"app/ChatGPT.exe"'},
                {"ProcessId": child, "ParentProcessId": parent,
                 "CommandLine": f'"app/ChatGPT.exe" --type=crashpad-handler --user-data-dir="{user_data}" /prefetch:4'}]


class ProfileRuntimeTests(ProfileTestCase):
    def test_new_profiles_default_to_original_and_legacy_color_choices_migrate(self):
        profiles = server.normalize_profiles([{"id": "new"}, {"id": "old", "iconKey": "green-yty"}])
        self.assertEqual(profiles[0]["iconKey"], "codex-original")
        self.assertEqual(profiles[1]["iconKey"], "codex-green")

    def test_taskbar_identity_and_preset_are_stable_without_exposing_paths(self):
        profile = {**self.profile, "id": "instance-a", "iconKey": "codex-green"}
        server.save_profiles([profile])
        server.write_profile_files(profile)
        state = server.sanitize_profile(profile)
        self.assertEqual(state["iconLabel"], "绿色")
        self.assertEqual(state["iconColor"], "#27ae60")
        self.assertEqual(state["taskbarAppUserModelId"], server.taskbar_app_user_model_id(profile))
        self.assertNotIn("instance-a", state["taskbarAppUserModelId"])
        persisted = json.loads((server.profile_root("instance-a") / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(persisted["iconKey"], "codex-green")
        self.assertEqual(persisted["taskbarAppUserModelId"], state["taskbarAppUserModelId"])

    def test_taskbar_ids_do_not_collide_for_sanitized_or_truncated_profile_ids(self):
        ids = ["a/b", "a?b", "a-b", "长名字", "x" * 100 + "1", "x" * 100 + "2"]
        app_ids = [server.taskbar_app_user_model_id({"id": value}) for value in ids]
        self.assertEqual(len(set(app_ids)), len(ids))
        self.assertTrue(all(len(value) < 128 for value in app_ids))

    def test_taskbar_watcher_only_spawns_once_and_live_preset_changes_update_its_spec(self):
        child = Mock()
        child.poll.return_value = None
        with patch.object(server, "TASKBAR_PROCESSES", {}), patch.object(server.subprocess, "Popen", return_value=child) as spawn:
            profile = {**self.profile, "iconKey": "codex-green"}
            server.sync_taskbar_profile(profile, [100])
            server.sync_taskbar_profile(profile, [100])
            spawn.assert_called_once()
            profile["iconKey"] = "codex-pink"
            server.sync_taskbar_profile(profile, [100])
            spawn.assert_called_once()
        spec = json.loads((server.profile_root(profile["id"]) / "taskbar.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["label"], "粉色")
        self.assertNotIn("tokenProtected", spec)
        self.assertNotIn("encrypted", json.dumps(spec))

    def test_taskbar_status_only_claims_applied_when_all_processes_match_saved_preset(self):
        profile = {**self.profile, "iconKey": "codex-green"}
        root = server.profile_root(profile["id"])
        root.mkdir(parents=True)
        for pid, key in [(100, "codex-green"), (200, "codex-pink")]:
            (root / f"taskbar-status-{pid}.json").write_text(json.dumps({"status": "applied", "iconKey": key}), encoding="utf-8")
        self.assertEqual(server.taskbar_state(profile, [100, 200])["taskbarStatus"], "waiting")
        self.assertEqual(server.taskbar_state(profile, [100])["taskbarStatus"], "applied")
        self.assertEqual(server.taskbar_state(profile, [300])["taskbarStatus"], "waiting")

    def test_imported_process_scope_excludes_old_copy_and_similar_paths(self):
        roaming = Path(self.profile["sourceAppData"])
        records = (self.records(roaming) + self.records(Path(str(roaming) + "-other"), 200, 201)
                   + self.records(server.profile_root("imported") / "codex-home/appdata/Roaming", 300, 301))
        with patch.object(server, "get_codex_processes", return_value=records):
            self.assertEqual(server.discover_profile_processes(self.profile), [100])
            state = server.sanitize_profile(self.profile)
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["managedPids"], [100])
        self.assertEqual(state["externalPids"], [])

    def test_generated_files_select_original_without_overwriting_it(self):
        original = Path(self.profile["sourceRoot"])
        original.mkdir()
        config = original / "config.toml"
        config.write_text("# original settings\n", encoding="utf-8")
        server.write_profile_files(self.profile)
        persisted = json.loads((server.profile_root("imported") / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(persisted["runtimeHome"], str(original))
        self.assertEqual(persisted["runtimeLocalAppData"], str(Path(self.profile["sourceAppData"]).parent / "Local"))
        self.assertEqual(config.read_text(encoding="utf-8"), "# original settings\n")

    def test_new_profiles_still_use_isolated_home(self):
        profile = {"id": "new"}
        home, roaming, local = server.profile_runtime_paths(profile)
        self.assertEqual(home, server.profile_root("new") / "codex-home")
        with patch.object(server, "get_codex_processes", return_value=self.records(roaming)):
            self.assertEqual(server.discover_profile_processes(profile), [100])

    def test_launch_running_original_is_idempotent(self):
        with patch.object(server, "get_codex_processes", return_value=self.records(Path(self.profile["sourceAppData"]))), \
                patch.object(server, "write_profile_files") as write, patch.object(server.subprocess, "Popen") as spawn:
            self.assertEqual(server.launch_profile(self.profile)["status"], "running")
        spawn.assert_not_called()
        write.assert_not_called()

    def test_stop_original_targets_only_its_process_tree(self):
        with patch.object(server, "load_profiles", return_value=[self.profile]), \
                patch.object(server, "discover_profile_processes", side_effect=[[100], []]), \
                patch.object(server.subprocess, "run") as kill:
            server.stop_profile("imported")
        self.assertEqual(kill.call_args.args[0], ["taskkill.exe", "/PID", "100", "/T", "/F"])
        self.assertTrue((server.profile_root("imported") / "stop.requested").exists())

    def test_stop_failure_is_reported(self):
        with patch.object(server, "load_profiles", return_value=[self.profile]), \
                patch.object(server, "discover_profile_processes", return_value=[100]), \
                patch.object(server.subprocess, "run"):
            with self.assertRaisesRegex(RuntimeError, "100"):
                server.stop_profile("imported")

    def test_startup_timeout_and_client_exit(self):
        process = Mock(pid=42)
        process.poll.return_value = 0
        server.PROCESSES["imported"] = process
        server.PROCESS_STARTED_MONOTONIC["imported"] = time.monotonic()
        with patch.object(server, "discover_profile_processes", return_value=[]):
            self.assertEqual(server.sanitize_profile(self.profile)["status"], "starting")
            server.PROCESS_STARTED_MONOTONIC["imported"] -= 30
            self.assertEqual(server.sanitize_profile(self.profile)["status"], "failed")
            process.poll.return_value = None
            self.assertEqual(server.sanitize_profile(self.profile)["status"], "failed")
            server.PROCESS_CONFIRMED.add("imported")
            self.assertEqual(server.sanitize_profile(self.profile)["status"], "stopped")

    def test_save_retains_imported_model_metadata(self):
        server.save_profiles([self.profile])
        with patch.object(server, "get_codex_processes", return_value=[]):
            saved = server.upsert_profile({"id": "imported", "name": "renamed"})
        self.assertEqual(saved["contextWindow"], "123456")
        self.assertEqual(saved["sourceRoot"], self.profile["sourceRoot"])


class CurrentConfigTests(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.config_path = Path(self.profile["sourceRoot"]) / "config.toml"
        self.config_path.parent.mkdir()
        self.source = '''model_provider = "active"
model = "current-model"
model_reasoning_effort = "high"
model_context_window = 280000
model_auto_compact_token_limit = 240000
[model_providers.inactive]
base_url = "https://stale.invalid"
experimental_bearer_token = "inactive-secret"
[model_providers.active]
base_url = 'https://current.invalid/v1' # Current provider, not first provider
wire_api = "responses"
experimental_bearer_token = "active-secret"
'''
        self.config_path.write_text(self.source, encoding="utf-8-sig")

    def test_state_reads_selected_provider_and_does_not_expose_credentials(self):
        with patch.object(server, "get_codex_processes", return_value=[]):
            state = server.sanitize_profile(self.profile)
        self.assertEqual(state["provider"], "active")
        self.assertEqual(state["baseUrl"], "https://current.invalid/v1")
        self.assertEqual(state["model"], "current-model")
        self.assertEqual(state["contextWindow"], 280000)
        self.assertEqual(state["autoCompactTokenLimit"], 240000)
        self.assertEqual(state["authSource"], "配置文件 Bearer Token")
        self.assertTrue(state["tokenConfigured"])
        self.assertEqual(state["configPath"], str(self.config_path))
        encoded = json.dumps(state)
        for secret in ("active-secret", "inactive-secret", "encrypted"):
            self.assertNotIn(secret, encoded)

    def test_external_file_edits_appear_on_next_refresh_without_reimport(self):
        first = server.runtime_config_state(self.profile)
        self.config_path.write_text(self.source.replace("current.invalid", "changed.invalid"), encoding="utf-8")
        second = server.runtime_config_state(self.profile)
        self.assertNotEqual(first["baseUrl"], second["baseUrl"])
        self.assertEqual(second["baseUrl"], "https://changed.invalid/v1")
        self.assertEqual(self.profile["baseUrl"], "https://example.invalid/v1")

    def test_missing_or_invalid_configuration_never_falls_back_to_saved_values(self):
        for source in ('model_provider = "missing"', 'model = "secret-without-closing-quote'):
            with self.subTest(source=source):
                self.config_path.write_text(source, encoding="utf-8")
                state = server.runtime_config_state(self.profile)
                self.assertTrue(state["configError"])
                self.assertEqual(state["baseUrl"], "")
                self.assertEqual(state["model"], "")
                self.assertNotIn("secret-without", json.dumps(state))
        self.config_path.unlink()
        self.assertTrue(server.runtime_config_state(self.profile)["configError"])

    def test_selected_profile_overrides_root_provider_and_model(self):
        self.config_path.write_text('profile = "chosen"\n' + self.source + '''
[profiles.chosen]
model_provider = "inactive"
model = "profile-model"
''', encoding="utf-8")
        state = server.runtime_config_state(self.profile)
        self.assertEqual(state["provider"], "inactive")
        self.assertEqual(state["model"], "profile-model")
        self.assertEqual(state["baseUrl"], "https://stale.invalid")

    def test_env_auth_does_not_claim_running_process_was_verified(self):
        self.config_path.write_text(self.source.replace('experimental_bearer_token = "active-secret"',
                                                       'env_key = "TOKENAPI_API_KEY"'), encoding="utf-8")
        state = server.runtime_config_state(self.profile)
        self.assertEqual(state["authSource"], "环境变量 TOKENAPI_API_KEY")
        self.assertTrue(state["tokenConfigured"])
        self.assertIn("未核验", state["authStatus"])
        self.config_path.write_text(self.source.replace('experimental_bearer_token = "active-secret"',
                                                       'env_key = "OTHER_API_KEY"'), encoding="utf-8")
        self.assertIsNone(server.runtime_config_state(self.profile)["tokenConfigured"])

    def test_old_builtin_names_do_not_misidentify_provider_but_custom_names_survive(self):
        with patch.object(server, "get_codex_processes", return_value=[]):
            profile = {**self.profile, "id": "import-sub2api", "name": "Sub2API（现有配置）"}
            self.assertEqual(server.sanitize_profile(profile)["name"], "默认实例（.codex）")
            profile["name"] = "我的实例"
            self.assertEqual(server.sanitize_profile(profile)["name"], "我的实例")

    def test_generated_profile_also_reads_its_actual_config_file(self):
        generated = {**self.profile, "id": "generated", "sourceRoot": "", "sourceAppData": ""}
        server.write_profile_files(generated)
        path = server.profile_runtime_paths(generated)[0] / "config.toml"
        path.write_text(self.source, encoding="utf-8")
        self.assertEqual(server.runtime_config_state(generated)["baseUrl"], "https://current.invalid/v1")

    def test_imported_save_rejects_api_changes_and_preserves_original_file(self):
        server.save_profiles([self.profile])
        before = self.config_path.read_bytes()
        for edits in ({"baseUrl": "https://ignored.invalid"}, {"token": "ignored-token"}, {"clearToken": True}):
            with self.subTest(edits=edits), self.assertRaisesRegex(ValueError, "原"):
                server.upsert_profile({"id": "imported", **edits})
        self.assertEqual(self.config_path.read_bytes(), before)
        self.assertEqual(server.load_profiles()[0]["baseUrl"], self.profile["baseUrl"])

    def test_import_uses_selected_provider_for_url_and_credential(self):
        original = self.root / ".codex"
        original.mkdir()
        path = original / "config.toml"
        path.write_text(self.source, encoding="utf-8")
        with patch.object(server, "USER_HOME", self.root), \
                patch.object(server, "protect_token", return_value="protected-active") as protect:
            imported, errors = server.import_existing_profiles()
        self.assertEqual(len(imported), 1)
        self.assertEqual(len(errors), 1)  # No isolated profile in this fixture.
        self.assertEqual(imported[0]["baseUrl"], "https://current.invalid/v1")
        self.assertEqual(imported[0]["tokenProtected"], "protected-active")
        protect.assert_called_once_with("active-secret")
        self.assertEqual(path.read_text(encoding="utf-8"), self.source)


if __name__ == "__main__":
    unittest.main()
