"""Tests for the Core identity file."""
import os
import stat
import uuid

from app.node.core_identity import load_core_id


def test_core_id_created_once(tmp_path):
    first = load_core_id(tmp_path)
    assert str(uuid.UUID(first)) == first
    assert load_core_id(tmp_path) == first


def test_core_id_survives_restart(tmp_path):
    (tmp_path / "core_id").write_text("0b9c1c1e-5f0a-4f55-9d57-0a1b2c3d4e5f\n")
    assert load_core_id(tmp_path) == "0b9c1c1e-5f0a-4f55-9d57-0a1b2c3d4e5f"


def test_core_id_file_mode_600(tmp_path):
    load_core_id(tmp_path)
    assert stat.S_IMODE(os.stat(tmp_path / "core_id").st_mode) == 0o600


def test_core_id_creates_missing_folder(tmp_path):
    folder = tmp_path / "data"
    assert load_core_id(folder)
    assert (folder / "core_id").is_file()


def test_core_id_error_names_setting_and_path(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    try:
        load_core_id(blocker / "data")
    except RuntimeError as error:
        assert "WIRESPLOIT_DATA_DIR" in str(error)
        assert str(blocker / "data") in str(error)
    else:
        raise AssertionError("expected RuntimeError")
