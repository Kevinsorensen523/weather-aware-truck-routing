"""Version and commit shown in /api/health/."""
from __future__ import annotations

from config.version import read_commit, read_version

SHA = "0123456789abcdef0123456789abcdef01234567"


def test_version_file(tmp_path):
    path = tmp_path / "VERSION"
    path.write_text("1.4.2\n")
    assert read_version(path) == "1.4.2"
    assert read_version(tmp_path / "missing") == "dev"


def test_commit_from_env_wins(tmp_path):
    assert read_commit(tmp_path, {"APP_COMMIT": "ABCDEF1234"}) == "abcdef1"


def test_commit_from_detached_head(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text(SHA + "\n")
    assert read_commit(tmp_path, {}) == "0123456"


def test_commit_from_branch_ref_and_packed_refs(tmp_path):
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "packed-refs").write_text(f"# pack-refs\n{SHA} refs/heads/main\n")
    assert read_commit(tmp_path, {}) == "0123456"
    (git / "refs" / "heads" / "main").write_text("f" * 40)
    assert read_commit(tmp_path, {}) == "fffffff"


def test_commit_unknown_without_git(tmp_path):
    assert read_commit(tmp_path, {}) == "unknown"
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("garbage")
    assert read_commit(tmp_path, {}) == "unknown"
