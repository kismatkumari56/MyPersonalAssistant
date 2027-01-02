"""Unit tests for sync_bundle.py and CLI /backup handler."""
import json
import os
import pytest

from assistant import handle_backup_command
from sync_bundle import (
    SCHEMA_VERSION,
    STORE_FILES,
    export_bundle,
    restore_bundle,
    verify_bundle,
)
from vault import encrypt_payload


def _write_json(base, name, data):
    path = os.path.join(base, STORE_FILES[name])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


def _read_json(base, name):
    with open(os.path.join(base, STORE_FILES[name]), "r", encoding="utf-8") as f:
        return json.load(f)


def test_export_and_verify_roundtrip(tmp_path):
    base = str(tmp_path / "src")
    os.makedirs(base)
    _write_json(base, "history", [{"id": "c1", "title": "Chat 1", "updated_at": 100}])
    _write_json(base, "settings", {"theme": "dark"})

    out = str(tmp_path / "backup.jgb")
    res = export_bundle(out, "Secret123!", base_dir=base)
    assert res["schema_version"] == SCHEMA_VERSION
    assert set(res["manifest"].keys()) == {"history", "settings"}

    bundle = verify_bundle(out, "Secret123!")
    assert bundle["stores"]["settings"] == {"theme": "dark"}
    assert "Chat 1".encode("utf-8") not in open(out, "rb").read()


def test_wrong_password_and_tampered_archive_leave_local_untouched(tmp_path):
    src, dst = str(tmp_path / "src"), str(tmp_path / "dst")
    os.makedirs(src)
    os.makedirs(dst)
    _write_json(src, "settings", {"theme": "light"})
    local_path = _write_json(dst, "settings", {"theme": "dark"})
    out = str(tmp_path / "backup.jgb")
    export_bundle(out, "RightPass", base_dir=src)

    with pytest.raises(ValueError, match="Incorrect passphrase"):
        restore_bundle(out, "WrongPass", base_dir=dst)
    assert _read_json(dst, "settings") == {"theme": "dark"}

    tampered = bytearray(open(out, "rb").read())
    tampered[-1] ^= 0xFF
    bad = str(tmp_path / "bad.jgb")
    open(bad, "wb").write(tampered)
    with pytest.raises(ValueError, match="Incorrect passphrase or corrupted"):
        restore_bundle(bad, "RightPass", base_dir=dst)
    assert os.path.exists(local_path)
    assert _read_json(dst, "settings") == {"theme": "dark"}


def test_checksum_mismatch_rejected(tmp_path):
    bundle = {
        "schema_version": SCHEMA_VERSION,
        "manifest": {"settings": {"sha256": "0" * 64, "count": 1}},
        "stores": {"settings": {"theme": "dark"}},
    }
    bad = str(tmp_path / "bad_manifest.jgb")
    open(bad, "wb").write(encrypt_payload(json.dumps(bundle).encode("utf-8"), "Pass1234"))
    with pytest.raises(ValueError, match="Checksum mismatch"):
        verify_bundle(bad, "Pass1234")


def test_dry_run_preview_and_merge_strategies(tmp_path):
    src, dst = str(tmp_path / "src"), str(tmp_path / "dst")
    os.makedirs(src)
    os.makedirs(dst)
    _write_json(src, "bookmarks", [
        {"id": "b1", "text": "same", "updated_at": 10},
        {"id": "b2", "text": "incoming-newer", "updated_at": 200},
        {"id": "b3", "text": "incoming-older", "updated_at": 50},
        {"id": "b4", "text": "brand-new", "updated_at": 300},
    ])
    _write_json(dst, "bookmarks", [
        {"id": "b1", "text": "same", "updated_at": 10},
        {"id": "b2", "text": "local-older", "updated_at": 100},
        {"id": "b3", "text": "local-newer", "updated_at": 150},
    ])
    out = str(tmp_path / "b.jgb")
    export_bundle(out, "SyncPass", stores=["bookmarks"], base_dir=src)

    preview = restore_bundle(out, "SyncPass", strategy="merge_by_timestamp", base_dir=dst, dry_run=True)
    assert preview["dry_run"] is True
    assert preview["totals"] == {"added": 1, "updated": 1, "conflicts": 2, "kept": 1}
    assert len(_read_json(dst, "bookmarks")) == 3  # untouched by dry run

    res = restore_bundle(out, "SyncPass", strategy="merge_by_timestamp", base_dir=dst)
    assert res["totals"] == {"added": 1, "updated": 1, "conflicts": 2, "kept": 1}
    by_id = {x["id"]: x["text"] for x in _read_json(dst, "bookmarks")}
    assert by_id == {"b1": "same", "b2": "incoming-newer", "b3": "local-newer", "b4": "brand-new"}

    keep_local = restore_bundle(out, "SyncPass", strategy="keep_local", base_dir=dst, dry_run=True)
    assert keep_local["totals"]["updated"] == 0

    keep_inc = restore_bundle(out, "SyncPass", strategy="keep_incoming", base_dir=dst, dry_run=True)
    assert keep_inc["totals"]["conflicts"] == 1
    assert keep_inc["totals"]["updated"] == 1


def test_cli_handle_backup_command(tmp_path):
    base = str(tmp_path)
    _write_json(base, "tasks", [{"id": "t1", "name": "Backup"}])
    archive = str(tmp_path / "cli.jgb")

    out_exp = handle_backup_command(f'export "{archive}" --stores tasks --password CliPass', base_dir=base)
    assert "Exported 1 store(s)" in out_exp

    out_ver = handle_backup_command(f'verify "{archive}" --password CliPass', base_dir=base)
    assert "Verified" in out_ver

    out_dry = handle_backup_command(
        f'restore "{archive}" --stores tasks --strategy keep_incoming --dry-run --password CliPass',
        base_dir=base,
    )
    assert "Dry-run preview" in out_dry
    assert "+0 added, ~0 updated, !0 conflicts, =1 kept" in out_dry


def test_verify_bundle_rejects_unmanifested_and_unknown_stores(tmp_path):
    from sync_bundle import _sha256

    # Unmanifested extra store in payload
    extra_bundle = {
        "schema_version": SCHEMA_VERSION,
        "manifest": {"settings": {"sha256": _sha256({"theme": "dark"}), "count": 1}},
        "stores": {
            "settings": {"theme": "dark"},
            "bookmarks": [{"id": "sneaky"}],
        },
    }
    p1 = str(tmp_path / "extra.jgb")
    open(p1, "wb").write(encrypt_payload(json.dumps(extra_bundle).encode("utf-8"), "Pass1234"))
    with pytest.raises(ValueError, match="unmanifested store"):
        verify_bundle(p1, "Pass1234")

    # Unknown store name in manifest
    unknown_bundle = {
        "schema_version": SCHEMA_VERSION,
        "manifest": {"../evil": {"sha256": _sha256({}), "count": 0}},
        "stores": {"../evil": {}},
    }
    p2 = str(tmp_path / "unknown.jgb")
    open(p2, "wb").write(encrypt_payload(json.dumps(unknown_bundle).encode("utf-8"), "Pass1234"))
    with pytest.raises(ValueError, match="unknown store"):
        verify_bundle(p2, "Pass1234")


def test_restore_bundle_prevalidates_local_stores_before_writing(tmp_path):
    """A corrupt second local store must not leave the first store partially overwritten."""
    src, dst = str(tmp_path / "src"), str(tmp_path / "dst")
    os.makedirs(src)
    os.makedirs(dst)
    _write_json(src, "history", [{"id": "c1", "title": "New"}])
    _write_json(src, "settings", {"theme": "light"})

    _write_json(dst, "history", [{"id": "c1", "title": "Old"}])
    # Corrupt local settings store
    with open(os.path.join(dst, STORE_FILES["settings"]), "w", encoding="utf-8") as f:
        f.write("{corrupt json")

    bundle_path = str(tmp_path / "bundle.jgb")
    export_bundle(bundle_path, "Pass1234", stores=["history", "settings"], base_dir=src)

    with pytest.raises(ValueError, match="invalid JSON"):
        restore_bundle(bundle_path, "Pass1234", stores=["history", "settings"], base_dir=dst)

    # history must remain untouched because restore staged all reads before writing
    assert _read_json(dst, "history") == [{"id": "c1", "title": "Old"}]
