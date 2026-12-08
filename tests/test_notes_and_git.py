import json
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from sumi.git_ops import git_commit, git_pull, git_push, git_status
from sumi.notes import (
    SubjectPreset,
    create_note,
    format_note_commit_message,
    infer_note_metadata,
    load_presets,
    note_paths,
    render_note_template,
)


class NotesTests(unittest.TestCase):
    def test_load_presets_validates_and_formats_display(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            presets, err = load_presets(root)
            self.assertEqual(presets, [])
            self.assertIn("presets.json", err)

            (root / "presets.json").write_text(
                json.dumps(
                    {
                        "subjects": [
                            {"name": "数学", "slug": "math"},
                            {"name": "線形代数", "slug": "linear-algebra"},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            presets, err = load_presets(root)
            self.assertIsNone(err)
            self.assertEqual([p.display for p in presets], ["数学(math)", "線形代数(linear-algebra)"])

            (root / "presets.json").write_text(
                json.dumps({"subjects": [{"name": "不正", "slug": "../escape"}]}),
                encoding="utf-8",
            )
            presets, err = load_presets(root)
            self.assertEqual(presets, [])
            self.assertIsNotNone(err)

    def test_create_note_creates_directories_and_substitutes_template_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subject = SubjectPreset(name="数学", slug="math")
            day = date(2026, 12, 8)
            template = (
                '#let subject = "{{subject_name}}"\n'
                '#let slug = "{{subject}}"\n'
                '#let date = "{{date}}"\n'
                '#let period = {{period}}\n'
                "= {{subject_display}} — {{date_en}} {{period_ordinal}} ({{period_label}})\n"
            )
            created = create_note(root, subject=subject, period=1, note_date=day, template=template, use_hl=False)
            note_dir, assets_dir, expected_file = note_paths(root, "math", day)
            self.assertEqual(created, expected_file)
            self.assertEqual(created, root / "math" / "2026-12-08" / "math.typ")
            self.assertTrue(note_dir.is_dir())
            self.assertTrue(assets_dir.is_dir())
            text = created.read_text(encoding="utf-8")
            self.assertIn('#let subject = "数学"', text)
            self.assertIn('#let slug = "math"', text)
            self.assertIn('#let date = "2026-12-08"', text)
            self.assertIn("#let period = 1", text)
            self.assertIn("= 数学(math) — December 08 1st (1限)", text)

            with self.assertRaises(FileExistsError):
                create_note(root, subject=subject, period=2, note_date=day, template=template, use_hl=False)

    def test_default_note_template_and_commit_message_format(self):
        subject = SubjectPreset(name="物理", slug="physics")
        body = render_note_template(None, subject=subject, period=2, note_date=date(2026, 12, 8), use_hl=False)
        self.assertIn('#let subject = "物理"', body)
        self.assertIn("#let period = 2", body)
        self.assertIn("= 物理 (2026-12-08 2限)", body)

        self.assertEqual(format_note_commit_message(date(2026, 12, 8), 1), "December 08 1st pd")
        self.assertEqual(format_note_commit_message(date(2026, 1, 3), 2), "January 03 2nd pd")
        self.assertEqual(format_note_commit_message(date(2026, 3, 15), 3), "March 15 3rd pd")
        self.assertEqual(format_note_commit_message(date(2026, 11, 30), 4), "November 30 4th pd")

        inferred_date, inferred_period = infer_note_metadata(
            Path("/proj/math/2026-12-08/math.typ"),
            text="#let period = 3\n",
        )
        self.assertEqual((inferred_date, inferred_period), (date(2026, 12, 8), 3))

        stored_date, stored_period = infer_note_metadata(
            Path("/proj/other.typ"),
            text="",
            stored={"date": "2026-12-08", "period": 4},
        )
        self.assertEqual((stored_date, stored_period), (date(2026, 12, 8), 4))


class GitOpsTests(unittest.TestCase):
    def _git(self, cwd: Path, *args: str):
        subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            check=True,
            capture_output=True,
            text=True,
        )

    def test_non_git_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            status = git_status(Path(tmp))
            self.assertFalse(status.is_repo)
            self.assertTrue(bool(status.error))

    def test_status_commit_push_and_pull_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            repo_a = base / "repo_a"
            repo_b = base / "repo_b"

            remote.mkdir()
            self._git(remote, "init", "--bare")

            self._git(base, "clone", str(remote), str(repo_a))
            self._git(repo_a, "config", "user.name", "Test User")
            self._git(repo_a, "config", "user.email", "test@example.com")

            (repo_a / "math.typ").write_text("= 数学\n", encoding="utf-8")
            status = git_status(repo_a)
            self.assertTrue(status.is_repo)
            self.assertEqual([e.path for e in status.entries], ["math.typ"])

            empty = git_commit(repo_a, "   ")
            self.assertFalse(empty.ok)

            committed = git_commit(repo_a, "December 08 1st pd")
            self.assertTrue(committed.ok, committed.output)
            self.assertEqual(git_status(repo_a).entries, [])

            pushed = git_push(repo_a)
            self.assertTrue(pushed.ok, pushed.output)

            self._git(base, "clone", str(remote), str(repo_b))
            self._git(repo_b, "config", "user.name", "Test User")
            self._git(repo_b, "config", "user.email", "test@example.com")

            (repo_a / "math.typ").write_text("= 数学 2\n", encoding="utf-8")
            self.assertTrue(git_commit(repo_a, "December 08 2nd pd").ok)
            self.assertTrue(git_push(repo_a).ok)

            pulled = git_pull(repo_b)
            self.assertTrue(pulled.ok, pulled.output)
            self.assertEqual((repo_b / "math.typ").read_text(encoding="utf-8"), "= 数学 2\n")


if __name__ == "__main__":
    unittest.main()
