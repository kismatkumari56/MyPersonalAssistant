"""Timestamped local .zip snapshot backup & verified one-click restore manager."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import zipfile
import zlib
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

MANIFEST_NAME = "manifest.json"
MAX_SNAPSHOT_ENTRIES = 64
MAX_SNAPSHOT_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_SAFE_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
DEFAULT_FILES = (
    "jugnu_history.json",
    "jugnu_settings.json",
    "bookmarks.json",
    "memories.json",
    "snippets.json",
    "prompts_library.json",
    "jugnu_tasks.json",
    "personas.json",
    "scratchpad.json",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_safe_member(name: str) -> bool:
    norm = os.path.normpath(name)
    return (
        bool(name)
        and name not in (".", "..")
        and not os.path.isabs(name)
        and not norm.startswith("..")
        and "/" not in name
        and "\\" not in name
    )


def _validate_label(label: str) -> str:
    clean = (label or "").strip()
    if not _SAFE_LABEL_RE.match(clean):
        raise ValueError(
            f"Invalid snapshot label '{label}'. Use 1-64 alphanumeric, '_' or '-' characters."
        )
    return clean


def _read_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo, remaining: int) -> bytes:
    with zf.open(info, "r") as src:
        data = src.read(remaining + 1)
    if len(data) > remaining:
        raise ValueError(
            f"Snapshot archive uncompressed size exceeds limit ({MAX_SNAPSHOT_UNCOMPRESSED_BYTES} bytes)."
        )
    return data


def create_snapshot(
    base_dir: str = ".",
    snapshot_dir: str = "snapshots",
    files: Optional[Iterable[str]] = None,
    label: str = "snapshot",
) -> str:
    """Bundle existing local JSON/data files into a timestamped .zip with SHA-256 manifest."""
    safe_label = _validate_label(label)
    os.makedirs(snapshot_dir, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    zip_path = os.path.join(snapshot_dir, f"{safe_label}_{ts}.zip")
    manifest: Dict[str, Any] = {"created_at": datetime.now(timezone.utc).isoformat(), "files": {}}

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in (files or DEFAULT_FILES):
            if not _is_safe_member(fname):
                continue
            full = os.path.join(base_dir, fname)
            if not os.path.isfile(full):
                continue
            with open(full, "rb") as f:
                data = f.read()
            zf.writestr(fname, data)
            manifest["files"][fname] = {"sha256": _sha256_bytes(data), "size": len(data)}
        zf.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))
    return zip_path


def verify_snapshot(
    zip_path: str,
    max_uncompressed_bytes: int = MAX_SNAPSHOT_UNCOMPRESSED_BYTES,
) -> Dict[str, Any]:
    """Verify snapshot archive structure, safe paths, size bounds, and SHA-256 checksums."""
    if not os.path.isfile(zip_path):
        raise FileNotFoundError(f"Snapshot not found: {zip_path}")
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_SNAPSHOT_ENTRIES:
                raise ValueError(
                    f"Snapshot archive contains too many entries ({len(infos)} > {MAX_SNAPSHOT_ENTRIES})."
                )
            seen: Dict[str, zipfile.ZipInfo] = {}
            total_declared = 0
            for info in infos:
                if info.is_dir() or not _is_safe_member(info.filename):
                    raise ValueError(f"Unsafe entry in snapshot archive: {info.filename!r}")
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError(f"Symlink entries are forbidden in snapshot archive: {info.filename!r}")
                if info.flag_bits & 0x1:
                    raise ValueError(f"Encrypted entries are not supported in snapshots: {info.filename!r}")
                if info.filename in seen:
                    raise ValueError(f"Duplicate entry in snapshot archive: {info.filename!r}")
                total_declared += info.file_size
                if total_declared > max_uncompressed_bytes:
                    raise ValueError(
                        f"Snapshot archive uncompressed size exceeds limit ({max_uncompressed_bytes} bytes)."
                    )
                seen[info.filename] = info

            if MANIFEST_NAME not in seen:
                raise ValueError("Invalid snapshot: missing manifest.json.")

            total_read = 0
            manifest_raw = _read_bounded(zf, seen[MANIFEST_NAME], max_uncompressed_bytes - total_read)
            total_read += len(manifest_raw)
            try:
                manifest = json.loads(manifest_raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Corrupted snapshot manifest: {exc}") from exc

            if not isinstance(manifest, dict):
                raise ValueError("Invalid snapshot manifest: root must be an object.")
            files = manifest.get("files")
            if not isinstance(files, dict):
                raise ValueError("Invalid snapshot manifest: 'files' must be an object.")

            extra_entries = set(seen.keys()) - {MANIFEST_NAME} - set(files.keys())
            if extra_entries:
                raise ValueError(
                    f"Unexpected unmanifested entries in snapshot archive: {sorted(extra_entries)}"
                )

            for fname, meta in files.items():
                if not _is_safe_member(fname):
                    raise ValueError(f"Unsafe path in snapshot manifest: {fname}")
                if fname not in seen:
                    raise ValueError(f"Missing file in snapshot archive: {fname}")
                expected = meta.get("sha256") if isinstance(meta, dict) else None
                data = _read_bounded(zf, seen[fname], max_uncompressed_bytes - total_read)
                total_read += len(data)
                actual = _sha256_bytes(data)
                if not isinstance(expected, str) or not expected or not hmac.compare_digest(expected, actual):
                    raise ValueError(f"Checksum mismatch for '{fname}'.")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError) as exc:
        raise ValueError(f"Corrupted or unsupported snapshot archive: {exc}") from exc
    return manifest


def restore_snapshot(zip_path: str, base_dir: str = ".") -> List[str]:
    """Verify snapshot integrity first, then atomically restore all archived files."""
    manifest = verify_snapshot(zip_path)
    os.makedirs(base_dir, exist_ok=True)
    restored: List[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for fname in manifest["files"]:
            data = zf.read(fname)
            target = os.path.join(base_dir, fname)
            tmp = f"{target}.tmp"
            try:
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, target)
            except BaseException:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                raise
            restored.append(fname)
    return restored


def list_snapshots(snapshot_dir: str = "snapshots") -> List[str]:
    """List .zip snapshots newest-first."""
    if not os.path.isdir(snapshot_dir):
        return []
    paths = [os.path.join(snapshot_dir, n) for n in os.listdir(snapshot_dir) if n.endswith(".zip")]
    return sorted(paths, key=os.path.getmtime, reverse=True)


def prune_snapshots(snapshot_dir: str = "snapshots", keep: int = 5) -> int:
    """Remove oldest snapshots keeping only the latest `keep` archives."""
    removed = 0
    for old in list_snapshots(snapshot_dir)[max(0, keep):]:
        try:
            os.remove(old)
            removed += 1
        except OSError:
            pass
    return removed
