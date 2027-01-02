"""Unit tests for snapshot_manager.py: create, verify, tamper rejection, restore, and prune."""
import json
import os
import time
import zipfile
import pytest

from snapshot_manager import (
    MANIFEST_NAME,
    create_snapshot,
    list_snapshots,
    prune_snapshots,
    restore_snapshot,
    verify_snapshot,
)


def test_create_verify_and_restore_roundtrip(tmp_path):
    src = tmp_path / "src"
    snaps = tmp_path / "snaps"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "jugnu_history.json").write_text(json.dumps([{"id": "c1"}]), encoding="utf-8")
    (src / "bookmarks.json").write_text(json.dumps([{"id": "b1"}]), encoding="utf-8")

    zp = create_snapshot(base_dir=str(src), snapshot_dir=str(snaps))
    assert os.path.isfile(zp)

    manifest = verify_snapshot(zp)
    assert set(manifest["files"].keys()) == {"jugnu_history.json", "bookmarks.json"}

    restored = restore_snapshot(zp, base_dir=str(dst))
    assert set(restored) == {"jugnu_history.json", "bookmarks.json"}
    assert json.loads((dst / "jugnu_history.json").read_text(encoding="utf-8")) == [{"id": "c1"}]


def test_tampered_snapshot_rejected_before_modifying_local(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "bookmarks.json").write_text('["new"]', encoding="utf-8")
    (dst / "bookmarks.json").write_text('["local"]', encoding="utf-8")

    bad = tmp_path / "tampered.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("bookmarks.json", '["evil"]')
        zf.writestr(MANIFEST_NAME, json.dumps({"files": {"bookmarks.json": {"sha256": "0" * 64}}}))

    with pytest.raises(ValueError, match="Checksum mismatch"):
        restore_snapshot(str(bad), base_dir=str(dst))
    assert (dst / "bookmarks.json").read_text(encoding="utf-8") == '["local"]'


def test_list_and_prune_snapshots(tmp_path):
    src = tmp_path / "src"
    snaps = tmp_path / "snaps"
    src.mkdir()
    (src / "bookmarks.json").write_text("[]", encoding="utf-8")

    for _ in range(4):
        create_snapshot(base_dir=str(src), snapshot_dir=str(snaps))
        time.sleep(0.02)

    assert len(list_snapshots(str(snaps))) == 4
    removed = prune_snapshots(str(snaps), keep=2)
    assert removed == 2
    assert len(list_snapshots(str(snaps))) == 2


def test_create_snapshot_rejects_path_traversal_label(tmp_path):
    src = tmp_path / "src"
    snaps = tmp_path / "snaps"
    src.mkdir()
    (src / "bookmarks.json").write_text("[]", encoding="utf-8")

    for bad_label in ("../escape", "sub/dir", "..\\evil", "", "bad label!"):
        with pytest.raises(ValueError, match="Invalid snapshot label"):
            create_snapshot(base_dir=str(src), snapshot_dir=str(snaps), label=bad_label)


def test_verify_snapshot_rejects_symlinks_traversal_unmanifested_and_oversized(tmp_path):
    # 1. Symlink entry
    sym_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        info = zipfile.ZipInfo("bookmarks.json")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
        zf.writestr(MANIFEST_NAME, json.dumps({"files": {}}))
    with pytest.raises(ValueError, match="Symlink entries"):
        verify_snapshot(str(sym_zip))

    # 2. Traversal entry
    trav_zip = tmp_path / "trav.zip"
    with zipfile.ZipFile(trav_zip, "w") as zf:
        zf.writestr("../evil.json", "{}")
        zf.writestr(MANIFEST_NAME, json.dumps({"files": {}}))
    with pytest.raises(ValueError, match="Unsafe entry"):
        verify_snapshot(str(trav_zip))

    # 3. Unexpected unmanifested extra entry
    extra_zip = tmp_path / "extra.zip"
    with zipfile.ZipFile(extra_zip, "w") as zf:
        zf.writestr("sneaky.json", "{}")
        zf.writestr(MANIFEST_NAME, json.dumps({"files": {}}))
    with pytest.raises(ValueError, match="Unexpected unmanifested"):
        verify_snapshot(str(extra_zip))

    # 4. Oversized uncompressed payload (zip-bomb guard)
    big_zip = tmp_path / "big.zip"
    payload = b"A" * 4096
    import hashlib
    with zipfile.ZipFile(big_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bookmarks.json", payload)
        zf.writestr(
            MANIFEST_NAME,
            json.dumps({"files": {"bookmarks.json": {"sha256": hashlib.sha256(payload).hexdigest()}}}),
        )
    with pytest.raises(ValueError, match="exceeds limit"):
        verify_snapshot(str(big_zip), max_uncompressed_bytes=1024)

    # 5. Corrupt zip raises ValueError cleanly
    corrupt = tmp_path / "corrupt.zip"
    corrupt.write_bytes(b"not a zip file")
    with pytest.raises(ValueError, match="Corrupted or unsupported"):
        verify_snapshot(str(corrupt))
