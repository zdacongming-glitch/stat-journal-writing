"""Exercise records in isolated manuscript repositories, never real user state."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("writing_records", SCRIPTS / "writing_records.py")
records = importlib.util.module_from_spec(spec)
spec.loader.exec_module(records)


class WritingRecordsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project = self.root / "论文 with spaces"
        self.project.mkdir()
        # Bound fixture traversal even when tests run inside another Git tree.
        # This empty marker is not an initialized repository; Git cases init it.
        (self.project / ".git").mkdir()
        self.manuscript = self.project / "main.tex"
        self.manuscript.write_text("A fictional manuscript.\n", encoding="utf-8")
        self.config = self.root / "personal" / "records.json"
        self.draft = self.root / "draft.md"
        self.addCleanup(self.temporary.cleanup)

    def call(self, command, *arguments, config=None):
        argv = [command, "--config", str(config or self.config)]
        if command != "configure" or "--scope" not in arguments or arguments[arguments.index("--scope") + 1] == "project":
            argv += ["--manuscript", str(self.manuscript)]
        return records.execute(records.parser().parse_args(argv + list(arguments)))

    def identify(self, name="alice", config=None):
        return self.call("configure", "--scope", "user", "--collaborator-id", name, "--name", "协作者", config=config)

    def initialize(self):
        self.identify()
        return self.call("init")

    def append(self, info, text="\n## W-20261121-abcdef12｜A fictional issue\n\nSpecific revision.\n"):
        self.draft.write_text(Path(info["path"]).read_text(encoding="utf-8") + text, encoding="utf-8")
        return self.call("save", "--input-file", str(self.draft), "--expected-sha256", info["sha256"])

    def git(self, *arguments):
        result = subprocess.run(["git", "-C", str(self.project), *arguments], capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            self.fail(result.stderr or result.stdout)
        return result.stdout.strip()

    def init_git(self):
        if not shutil.which("git"):
            self.skipTest("Git not installed")
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture Author")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")

    def test_status_is_read_only_and_needs_confirmed_identity(self):
        info = self.call("status")
        self.assertTrue(info["enabled"])
        self.assertTrue(info["identity_required"])
        self.assertFalse(self.config.exists())
        with self.assertRaisesRegex(ValueError, "Confirm"):
            self.call("init")
        self.assertFalse((self.project / "writing-records").exists())

    def test_flat_layout_unicode_metadata_and_idempotent_init(self):
        info = self.initialize()
        path = Path(info["path"])
        self.assertEqual(path, self.project / "writing-records" / "alice.md")
        original = path.read_bytes()
        header = records.read_header(original.decode("utf-8"))
        self.assertEqual(header["manuscript"], "../main.tex")
        self.assertEqual(header["collaborator_name"], "协作者")
        self.assertNotIn(str(self.project), original.decode("utf-8"))
        self.assertEqual(self.call("init")["sha256"], info["sha256"])
        self.assertEqual(path.read_bytes(), original)

    def test_save_retains_prior_entries_and_draft(self):
        info = self.initialize()
        updated = self.append(info)
        self.assertNotEqual(updated["sha256"], info["sha256"])
        self.assertTrue(self.draft.exists())
        self.assertIn("Specific revision", Path(updated["path"]).read_text(encoding="utf-8"))
        self.assertEqual(self.call("init")["sha256"], updated["sha256"])

    def test_stale_hash_does_not_overwrite_concurrent_edit(self):
        info = self.initialize()
        path = Path(info["path"])
        self.draft.write_bytes(path.read_bytes() + b"\nMy draft\n")
        path.write_bytes(path.read_bytes() + b"\nAnother task changed this\n")
        changed = path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "changed since reading"):
            self.call("save", "--input-file", str(self.draft), "--expected-sha256", info["sha256"])
        self.assertEqual(path.read_bytes(), changed)
        self.assertTrue(self.draft.exists())

    def test_lock_collision_does_not_modify_record(self):
        info = self.initialize()
        path = Path(info["path"])
        with records.lock(path, self.config):
            with self.assertRaisesRegex(RuntimeError, "lock"):
                self.call("init")
        self.assertEqual(records.digest(path.read_bytes()), info["sha256"])

    def test_failed_replace_preserves_record_and_draft(self):
        info = self.initialize()
        with patch.object(records.os, "replace", side_effect=PermissionError("fixture failure")):
            with self.assertRaises(PermissionError):
                self.append(info)
        path = Path(info["path"])
        self.assertEqual(records.digest(path.read_bytes()), info["sha256"])
        self.assertTrue(self.draft.exists())
        self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_different_personal_configs_share_the_same_record_lock(self):
        info = self.initialize()
        other_config = self.root / "other-device" / "settings.json"
        self.identify("alice", config=other_config)
        with records.lock(Path(info["path"]), self.config):
            with self.assertRaisesRegex(RuntimeError, "lock"):
                self.call("init", config=other_config)
        self.assertEqual(records.digest(Path(info["path"]).read_bytes()), info["sha256"])

    def test_malformed_settings_are_not_overwritten(self):
        self.identify()
        config = json.loads(self.config.read_text(encoding="utf-8"))
        config["projects"] = {str(self.project): {"record_dir": 17}}
        self.config.write_text(json.dumps(config), encoding="utf-8")
        original = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, "record_dir"):
            self.call("init")
        self.assertEqual(self.config.read_bytes(), original)

    def test_read_only_record_is_not_replaced(self):
        info = self.initialize()
        path = Path(info["path"])
        path.chmod(stat.S_IREAD)
        try:
            with self.assertRaises(PermissionError):
                self.append(info)
            self.assertEqual(records.digest(path.read_bytes()), info["sha256"])
        finally:
            path.chmod(stat.S_IREAD | stat.S_IWRITE)

    def test_turn_off_does_not_create_settings_or_records(self):
        self.assertFalse(self.call("init", "--recording", "off")["enabled"])
        self.assertFalse(self.config.exists())
        self.assertFalse((self.project / "writing-records").exists())
        self.assertTrue(self.call("status")["enabled"])

    def test_switch_precedence_and_disabled_save(self):
        info = self.initialize()
        self.call("configure", "--scope", "user", "--enabled", "off")
        self.assertFalse(self.call("status")["enabled"])
        self.call("configure", "--scope", "project", "--enabled", "on")
        self.assertTrue(self.call("status")["enabled"])
        self.assertFalse(self.call("status", "--recording", "off")["enabled"])
        self.call("configure", "--scope", "project", "--enabled", "off")
        self.assertTrue(self.call("status", "--recording", "on")["enabled"])
        self.assertFalse(self.call("status")["enabled"])
        result = self.call("save", "--input-file", str(self.root / "absent.md"), "--expected-sha256", "unused")
        self.assertFalse(result["enabled"])
        self.assertEqual(records.digest(Path(info["path"]).read_bytes()), info["sha256"])

    def test_two_collaborators_and_independent_settings(self):
        alice = self.initialize()
        bob_config = self.root / "bob" / "settings.json"
        self.identify("bob", config=bob_config)
        bob = self.call("init", config=bob_config)
        self.assertNotEqual(alice["path"], bob["path"])
        self.call("configure", "--scope", "project", "--enabled", "off")
        self.assertTrue(self.call("status", config=bob_config)["enabled"])
        self.assertEqual(records.digest(Path(bob["path"]).read_bytes()), bob["sha256"])

    def test_same_id_on_new_installation_reuses_record(self):
        info = self.initialize()
        updated = self.append(info)
        other_config = self.root / "other-device" / "settings.json"
        self.identify("alice", config=other_config)
        self.assertEqual(self.call("init", config=other_config)["sha256"], updated["sha256"])
        self.assertEqual(len(list((self.project / "writing-records").glob("*.md"))), 1)

    def test_ownership_mismatch_and_candidate_change_rejected(self):
        info = self.initialize()
        path = Path(info["path"])
        original = path.read_text(encoding="utf-8")
        self.draft.write_text(original.replace('collaborator_id: "alice"', 'collaborator_id: "bob"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ownership"):
            self.call("save", "--input-file", str(self.draft), "--expected-sha256", info["sha256"])
        path.write_bytes(self.draft.read_bytes())
        with self.assertRaisesRegex(ValueError, "another collaborator"):
            self.call("init")

    def test_existing_conflict_or_unstructured_file_not_overwritten(self):
        info = self.initialize()
        path = Path(info["path"])
        original = path.read_bytes()
        for damaged in (original + b"\n<<<<<<< HEAD\nconflict\n", b"An existing unrelated note\n"):
            path.write_bytes(damaged)
            with self.assertRaises(ValueError):
                self.call("init")
            self.assertEqual(path.read_bytes(), damaged)

    def test_invalid_identity_and_path_escape_rejected(self):
        for value in ("../bob", "ALICE", "con", "a/b", "", "a" * 49):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.identify(value)
        with self.assertRaisesRegex(ValueError, "child"):
            self.call("configure", "--scope", "project", "--record-dir", "../outside")
        with self.assertRaisesRegex(ValueError, "hidden"):
            self.call("configure", "--scope", "project", "--record-dir", ".git/notes")

    def test_custom_location_and_renamed_manuscript(self):
        self.identify()
        self.call("configure", "--scope", "project", "--record-dir", "editorial-notes")
        info = self.call("init")
        self.assertEqual(Path(info["path"]), self.project / "editorial-notes" / "alice.md")
        renamed = self.project / "renamed.tex"
        self.manuscript.rename(renamed)
        self.manuscript = renamed
        self.assertEqual(self.call("init")["sha256"], info["sha256"])

    def test_records_and_settings_cannot_enter_skill_tree(self):
        (self.project / "SKILL.md").write_text("fixture skill", encoding="utf-8")
        (self.project / "scripts").mkdir()
        with self.assertRaisesRegex(ValueError, "skill tree"):
            self.call("status")
        with self.assertRaisesRegex(ValueError, "skill tree"):
            self.identify(config=self.project / "personal.json")

    def test_project_configuration_cannot_be_shared_in_manuscript_repo(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            self.call("configure", "--scope", "project", "--enabled", "off", config=self.project / "personal.json")
        (self.project / ".git").mkdir(exist_ok=True)
        sub = self.project / "sections"
        sub.mkdir()
        self.manuscript = sub / "main.tex"
        self.manuscript.write_text("Nested manuscript", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "repository"):
            self.call("configure", "--scope", "project", "--enabled", "off", config=self.project / "personal.json")

    def test_symlink_directory_is_rejected(self):
        target = self.root / "outside"
        target.mkdir()
        try:
            (self.project / "writing-records").symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        self.identify()
        with self.assertRaisesRegex(ValueError, "Linked"):
            self.call("init")
        self.assertEqual(list(target.iterdir()), [])

    def test_git_allowlist_only_tracks_direct_markdown(self):
        self.init_git()
        ignore = self.project / ".gitignore"
        ignore.write_text("/*\n!/.gitignore\n!/main.tex\n", encoding="utf-8")
        info = self.initialize()
        self.assertEqual(info["git_tracking"], "ignored")
        with ignore.open("a", encoding="utf-8") as handle:
            handle.write("!/writing-records/\n/writing-records/**\n!/writing-records/*.md\n")
        self.assertEqual(self.call("status")["git_tracking"], "trackable")
        directory = Path(info["path"]).parent
        (directory / "scratch.tmp").write_text("private", encoding="utf-8")
        (directory / "nested").mkdir()
        (directory / "nested" / "other.md").write_text("not tracked", encoding="utf-8")
        (directory / "nested.md").mkdir()
        (directory / "nested.md" / "scratch.txt").write_text("not tracked", encoding="utf-8")
        self.assertEqual(records.tracking(directory / "scratch.tmp", self.project), "ignored")
        self.assertEqual(records.tracking(directory / "nested" / "other.md", self.project), "ignored")
        self.assertEqual(records.tracking(directory / "nested.md" / "scratch.txt", self.project), "ignored")
        self.git("add", "--", ".gitignore", "main.tex", "writing-records/alice.md")
        self.assertIn("writing-records/alice.md", self.git("diff", "--cached", "--name-only"))

    def test_different_collaborators_merge_without_shared_file_conflict(self):
        self.init_git()
        self.git("add", "main.tex")
        self.git("commit", "-m", "Fixture baseline")
        self.git("checkout", "-b", "alice-edits")
        self.initialize()
        self.git("add", "writing-records/alice.md")
        self.git("commit", "-m", "Alice record")
        self.git("checkout", "main")
        self.git("checkout", "-b", "bob-edits")
        self.identify("bob")
        self.call("init")
        self.git("add", "writing-records/bob.md")
        self.git("commit", "-m", "Bob record")
        self.git("merge", "--no-edit", "alice-edits")
        self.assertTrue((self.project / "writing-records" / "alice.md").is_file())
        self.assertTrue((self.project / "writing-records" / "bob.md").is_file())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_cli_failure_and_disabled_init_have_machine_readable_output(self):
        argv = [sys.executable, str(SCRIPTS / "writing_records.py"), "init", "--config", str(self.config), "--manuscript", str(self.manuscript)]
        failure = subprocess.run(argv, capture_output=True, encoding="utf-8")
        self.assertEqual(failure.returncode, 1)
        self.assertIn("error", json.loads(failure.stdout))
        disabled = subprocess.run(argv + ["--recording", "off"], capture_output=True, encoding="utf-8")
        self.assertEqual(disabled.returncode, 0)
        self.assertFalse(json.loads(disabled.stdout)["enabled"])

    def test_publish_and_community_selection_exclude_manuscript_record(self):
        import sync_resources
        import collaborate
        info = self.initialize()
        selected = sync_resources.managed_files(SCRIPTS.parent)
        self.assertTrue(all(not (SCRIPTS.parent / p).resolve().is_relative_to(self.project) for p in selected))
        self.assertNotIn(Path(info["path"]), selected)
        with self.assertRaises(RuntimeError):
            collaborate.selected_files(SCRIPTS.parent, [str(Path(info["path"]))])


if __name__ == "__main__":
    unittest.main()
