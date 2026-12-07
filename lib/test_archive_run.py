"""Unit tests for lib/archive_run.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

LIB_DIR = Path(__file__).resolve().parent
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from archive_run import archive_run  # noqa: E402


def test_archive_run_moves_directory_three_arg_cli(tmp_path: Path) -> None:
    local_dir = tmp_path / "scratch" / "run-001"
    local_dir.mkdir(parents=True)
    (local_dir / "transcript.log").write_text("hello world\n", encoding="utf-8")
    (local_dir / "score.json").write_text('{"score": 0.95}\n', encoding="utf-8")
    archive_root = tmp_path / "archive-disk"

    proc = subprocess.run(
        [
            sys.executable,
            str(LIB_DIR / "archive_run.py"),
            "lossy-dna",
            "run-001",
            str(local_dir),
            "--archive-root",
            str(archive_root),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    dest = Path(proc.stdout.strip())
    assert dest == archive_root / "lossy-dna" / "run-001"
    assert not local_dir.exists()
    assert (dest / "transcript.log").read_text(encoding="utf-8") == "hello world\n"
    assert (dest / "score.json").exists()


def test_archive_run_two_arg_cli_with_benchmark_flag(tmp_path: Path) -> None:
    local_dir = tmp_path / "scratch" / "run-002"
    local_dir.mkdir(parents=True)
    (local_dir / "artifact.txt").write_text("ok\n", encoding="utf-8")
    archive_root = tmp_path / "archive-disk"

    proc = subprocess.run(
        [
            sys.executable,
            str(LIB_DIR / "archive_run.py"),
            "run-002",
            str(local_dir),
            "--benchmark-id",
            "ircv3",
            "--archive-root",
            str(archive_root),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    dest = Path(proc.stdout.strip())
    assert dest == archive_root / "ircv3" / "run-002"
    assert not local_dir.exists()
    assert (dest / "artifact.txt").read_text(encoding="utf-8") == "ok\n"


def test_archive_run_two_arg_default_benchmark_and_copy(tmp_path: Path) -> None:
    local_dir = tmp_path / "scratch" / "run-003"
    local_dir.mkdir(parents=True)
    (local_dir / "data.txt").write_text("keep\n", encoding="utf-8")
    archive_root = tmp_path / "archive-disk"

    dest = archive_run(
        run_id="run-003",
        local_dir=local_dir,
        archive_root=archive_root,
        copy_only=True,
    )
    assert dest == archive_root / "unclassified" / "run-003"
    assert local_dir.exists()
    assert (dest / "data.txt").read_text(encoding="utf-8") == "keep\n"


def test_archive_run_rejects_traversal_and_existing_dest(tmp_path: Path) -> None:
    local_dir = tmp_path / "scratch" / "run-004"
    local_dir.mkdir(parents=True)
    archive_root = tmp_path / "archive-disk"

    with pytest.raises(ValueError):
        archive_run("../evil", local_dir, benchmark_id="ircv3", archive_root=archive_root)

    dest = archive_root / "ircv3" / "run-004"
    dest.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        archive_run("run-004", local_dir, benchmark_id="ircv3", archive_root=archive_root)
