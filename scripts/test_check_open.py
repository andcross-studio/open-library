"""check_open's file walk: a linked worktree's `.git` pointer file is not repo content."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location("check_open", Path(__file__).with_name("check_open.py"))
check_open = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_open)


class IterRepoFiles(unittest.TestCase):
    def test_skips_git_pointer_file_and_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").write_text("gitdir: /somewhere/local/.git/worktrees/x\n")
            (root / "sub" / ".git").mkdir(parents=True)
            (root / "sub" / ".git" / "config").write_text("x")
            (root / "README.md").write_text("hi")
            names = sorted(p.relative_to(root).as_posix() for p in check_open.iter_repo_files(root))
            self.assertEqual(names, ["README.md"])


if __name__ == "__main__":
    unittest.main()
