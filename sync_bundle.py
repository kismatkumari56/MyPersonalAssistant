"""End-to-end encrypted local backup bundle & multi-device snapshot sync.

Builds on vault.py authenticated encryption (PBKDF2-HMAC-SHA256 + HMAC-SHA256)
with SHA-256 manifest checksums, schema versioning, selective store restore,
dry-run previews, and deterministic conflict resolution.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from vault import decrypt_payload, encrypt_payload

SCHEMA_VERSION = 1
STRATEGIES = ("keep_local", "keep_incoming", "merge_by_timestamp")
STORE_FILES: Dict[str, str] = {
    "history": "jugnu_history.json",
    "memory": "memories.json",
    "bookmarks": "bookmarks.json",
    "snippets": "snippets.json",
    "prompts": "prompts_library.json",
    "tasks": "jugnu_tasks.json",
    "settings": "jugnu_settings.json",
}
_TS_KEYS = ("updated_at", "timestamp", "created_at", "modified_at")


def _canonical_bytes(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha256(data: Any) -> str:
    return hashlib.sha256(_canonical_bytes(data)).hexdigest()


def _record_id(item: Any) -> str:
    if isinstance(item, dict):
        for k in ("id", "key", "name", "title"):
            if item.get(k) not in (None, ""):
                return f"{k}:{item[k]}"
    return hashlib.sha256(_canonical_bytes(item)).hexdigest()


def _timestamp(item: Any) -> float:
    if not isinstance(item, dict):
        return 0.0
    for k in _TS_KEYS:
        val = item.get(k)
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str) and val:
            try:
                dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.timestamp()
            except ValueError:
                continue
    return 0.0


def _atomic_write_bytes(path: str, data: bytes) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


def _select_stores(stores: Optional[Iterable[str]]) -> List[str]:
    if not stores:
        return list(STORE_FILES.keys())
    selected = [s.strip().lower() for s in stores if s and s.strip()]
    unknown = [s for s in selected if s not in STORE_FILES]
    if unknown:
        raise ValueError(f"Unknown store(s): {', '.join(unknown)}. Valid: {', '.join(STORE_FILES)}")
    return selected


def _resolve_conflict(local: Any, incoming: Any, strategy: str) -> Tuple[Any, bool]:
    """Return (chosen_value, updated_flag)."""
    if strategy == "keep_local":
        return local, False
    if strategy == "keep_incoming":
        return incoming, True
    # merge_by_timestamp
    if _timestamp(incoming) >= _timestamp(local):
        return incoming, True
    return local, False


def _merge_store_data(local: Any, incoming: Any, strategy: str) -> Tuple[Any, Dict[str, int]]:
    stats = {"added": 0, "updated": 0, "conflicts": 0, "kept": 0}
    if local is None:
        stats["added"] = len(incoming) if isinstance(incoming, (list, dict)) else 1
        return incoming, stats

    if isinstance(local, list) and isinstance(incoming, list):
        merged = list(local)
        index = {_record_id(item): idx for idx, item in enumerate(merged)}
        for item in incoming:
            rid = _record_id(item)
            if rid not in index:
                index[rid] = len(merged)
                merged.append(item)
                stats["added"] += 1
            elif _canonical_bytes(merged[index[rid]]) == _canonical_bytes(item):
                stats["kept"] += 1
            else:
                stats["conflicts"] += 1
                chosen, updated = _resolve_conflict(merged[index[rid]], item, strategy)
                merged[index[rid]] = chosen
                if updated:
                    stats["updated"] += 1
        return merged, stats

    if isinstance(local, dict) and isinstance(incoming, dict):
        merged = dict(local)
        for k, v in incoming.items():
            if k not in merged:
                merged[k] = v
                stats["added"] += 1
            elif _canonical_bytes(merged[k]) == _canonical_bytes(v):
                stats["kept"] += 1
            else:
                stats["conflicts"] += 1
                chosen, updated = _resolve_conflict(merged[k], v, strategy)
                merged[k] = chosen
                if updated:
                    stats["updated"] += 1
        return merged, stats

    if _canonical_bytes(local) == _canonical_bytes(incoming):
        stats["kept"] = 1
        return local, stats
    stats["conflicts"] = 1
    chosen, updated = _resolve_conflict(local, incoming, strategy)
    if updated:
        stats["updated"] = 1
    return chosen, stats


def export_bundle(
    out_path: str,
    passphrase: str,
    stores: Optional[Iterable[str]] = None,
    base_dir: str = ".",
) -> Dict[str, Any]:
    """Export selected local JSON stores into an encrypted, checksummed bundle."""
    if not passphrase or len(passphrase.strip()) < 4:
        raise ValueError("Passphrase must be at least 4 characters long.")
    selected = _select_stores(stores)
    payload_stores: Dict[str, Any] = {}
    manifest: Dict[str, Dict[str, Any]] = {}

    for name in selected:
        path = os.path.join(base_dir, STORE_FILES[name])
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        payload_stores[name] = data
        manifest[name] = {
            "sha256": _sha256(data),
            "count": len(data) if isinstance(data, (list, dict)) else 1,
        }

    bundle = {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "manifest": manifest,
        "stores": payload_stores,
    }
    encrypted = encrypt_payload(_canonical_bytes(bundle), passphrase)
    _atomic_write_bytes(out_path, encrypted)
    return {
        "path": out_path,
        "schema_version": SCHEMA_VERSION,
        "created_at": bundle["created_at"],
        "manifest": manifest,
    }


def verify_bundle(bundle_path: str, passphrase: str) -> Dict[str, Any]:
    """Decrypt and verify schema version and SHA-256 manifest checksums."""
    if not os.path.exists(bundle_path):
        raise FileNotFoundError(f"Backup bundle not found: {bundle_path}")
    with open(bundle_path, "rb") as f:
        raw = f.read()
    decrypted = decrypt_payload(raw, passphrase)
    try:
        bundle = json.loads(decrypted.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Corrupted bundle payload: {exc}") from exc

    if not isinstance(bundle, dict) or bundle.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"Unsupported bundle schema version: {bundle.get('schema_version')!r}")
    manifest = bundle.get("manifest")
    stores = bundle.get("stores")
    if not isinstance(manifest, dict) or not isinstance(stores, dict):
        raise ValueError("Invalid bundle structure: missing manifest or stores.")

    extra_stores = sorted(set(stores.keys()) - set(manifest.keys()))
    if extra_stores:
        raise ValueError(
            f"Manifest integrity error: unmanifested store(s) in payload: {', '.join(extra_stores)}."
        )

    for name, meta in manifest.items():
        if name not in STORE_FILES:
            raise ValueError(f"Manifest integrity error: unknown store '{name}'.")
        if name not in stores:
            raise ValueError(f"Manifest integrity error: store '{name}' missing from payload.")
        expected = meta.get("sha256") if isinstance(meta, dict) else None
        actual = _sha256(stores[name])
        if not isinstance(expected, str) or not expected or not hmac.compare_digest(expected, actual):
            raise ValueError(f"Checksum mismatch for store '{name}'.")
    return bundle


def restore_bundle(
    bundle_path: str,
    passphrase: str,
    stores: Optional[Iterable[str]] = None,
    strategy: str = "merge_by_timestamp",
    base_dir: str = ".",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Verify bundle, preview or apply merge into local JSON stores."""
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown strategy '{strategy}'. Valid: {', '.join(STRATEGIES)}")
    bundle = verify_bundle(bundle_path, passphrase)
    selected = _select_stores(stores)
    per_store: Dict[str, Dict[str, int]] = {}
    totals = {"added": 0, "updated": 0, "conflicts": 0, "kept": 0}
    staged_writes: List[Tuple[str, bytes]] = []

    for name in selected:
        if name not in bundle["stores"]:
            continue
        target = os.path.join(base_dir, STORE_FILES[name])
        local = None
        if os.path.exists(target):
            try:
                with open(target, "r", encoding="utf-8") as f:
                    local = json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(
                    f"Existing local store '{name}' ({STORE_FILES[name]}) is unreadable or invalid JSON: {exc}"
                ) from exc
        merged, stats = _merge_store_data(local, bundle["stores"][name], strategy)
        per_store[name] = stats
        for k in totals:
            totals[k] += stats[k]
        if not dry_run:
            staged_writes.append(
                (target, json.dumps(merged, indent=2, ensure_ascii=False).encode("utf-8"))
            )

    for target, payload_bytes in staged_writes:
        _atomic_write_bytes(target, payload_bytes)

    return {
        "dry_run": dry_run,
        "strategy": strategy,
        "schema_version": bundle["schema_version"],
        "stores": per_store,
        "totals": totals,
    }
