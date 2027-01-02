"""Sandboxed Plugin / Extension SDK with Manifest Validation & Permissions.

Provides:
- Versioned manifest schema validation (`manifest.json`).
- Capability-based permission enforcement (`PluginContext`, `PermissionDeniedError`)
  with network access OFF by default and explicit user grant/revoke.
- Local plugin discovery from a `plugins/` directory with path-traversal guards.
- Timeout and exception isolation for every plugin command and lifecycle hook.
- Dynamic enable/disable, permission inspection, and hot reload at runtime.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple

logger = logging.getLogger(__name__)

MANIFEST_FILE = "manifest.json"
MANIFEST_SCHEMA_VERSION = "1.0"
PLUGINS_DIR_NAME = "plugins"
PLUGINS_CONFIG_FILE = "jugnu_plugins.json"
DEFAULT_HOOK_TIMEOUT = 2.0
MAX_HTTP_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_HTTP_TIMEOUT = 30.0
ALLOWED_HTTP_SCHEMES: FrozenSet[str] = frozenset({"http", "https"})

KNOWN_PERMISSIONS: FrozenSet[str] = frozenset({
    "filesystem:read",
    "filesystem:write",
    "clipboard:read",
    "clipboard:write",
    "network",
})

# Capabilities that are never auto-granted even without a prompt.
SENSITIVE_PERMISSIONS: FrozenSet[str] = frozenset({
    "network",
    "filesystem:write",
    "clipboard:write",
})

PERMISSION_DESCRIPTIONS: Dict[str, str] = {
    "filesystem:read": "Read files inside this plugin's isolated data directory.",
    "filesystem:write": "Write files inside this plugin's isolated data directory.",
    "clipboard:read": "Read text from the system clipboard.",
    "clipboard:write": "Write text to the system clipboard.",
    "network": "Make outbound network requests (OFF by default).",
}

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


class ManifestValidationError(ValueError):
    """Raised when a plugin manifest fails schema or security validation."""


class PermissionDeniedError(PermissionError):
    """Raised when a plugin attempts to use an undeclared or ungranted capability."""


@dataclass(frozen=True)
class PluginCommand:
    """Metadata describing a slash command declared in a plugin manifest."""

    trigger: str
    description: str = ""
    usage: str = ""


@dataclass(frozen=True)
class PluginManifest:
    """Validated representation of a plugin's `manifest.json`."""

    id: str
    name: str
    version: str
    entrypoint: str
    schema_version: str = MANIFEST_SCHEMA_VERSION
    description: str = ""
    author: str = ""
    permissions: Tuple[str, ...] = ()
    commands: Tuple[PluginCommand, ...] = ()

    @property
    def entrypoint_file(self) -> str:
        return self.entrypoint.split(":", 1)[0].strip()

    @property
    def entrypoint_attr(self) -> str:
        if ":" in self.entrypoint:
            return self.entrypoint.split(":", 1)[1].strip()
        return "create_plugin"


def validate_manifest(raw: Any, plugin_dir: Optional[Path] = None) -> PluginManifest:
    """Validate raw JSON dict against the versioned plugin manifest schema."""
    if not isinstance(raw, dict):
        raise ManifestValidationError("Manifest must be a JSON object.")

    schema_version = str(raw.get("schema_version", MANIFEST_SCHEMA_VERSION)).strip()
    if schema_version != MANIFEST_SCHEMA_VERSION:
        raise ManifestValidationError(
            f"Unsupported manifest schema_version '{schema_version}' (expected '{MANIFEST_SCHEMA_VERSION}')."
        )

    for required in ("id", "name", "version", "entrypoint"):
        val = raw.get(required)
        if not isinstance(val, str) or not val.strip():
            raise ManifestValidationError(f"Missing or invalid required field '{required}'.")

    plugin_id = raw["id"].strip()
    if not _PLUGIN_ID_RE.match(plugin_id):
        raise ManifestValidationError(
            f"Invalid plugin id '{plugin_id}'. Use 2-63 lowercase letters, digits, '-' or '_'."
        )

    name = raw["name"].strip()
    version = raw["version"].strip()
    if not _SEMVER_RE.match(version):
        raise ManifestValidationError(
            f"Invalid version '{version}'. Expected semantic version like '1.0.0'."
        )

    entrypoint = raw["entrypoint"].strip()
    ep_file = entrypoint.split(":", 1)[0].strip()
    if not ep_file or ep_file.startswith(("/", "\\")) or Path(ep_file).is_absolute():
        raise ManifestValidationError(
            f"Invalid entrypoint '{entrypoint}': must be a relative path inside the plugin folder."
        )
    if ".." in Path(ep_file).parts:
        raise ManifestValidationError(
            f"Invalid entrypoint '{entrypoint}': path traversal ('..') is not allowed."
        )
    if plugin_dir is not None:
        resolved_dir = plugin_dir.resolve()
        resolved_ep = (resolved_dir / ep_file).resolve()
        try:
            resolved_ep.relative_to(resolved_dir)
        except ValueError as exc:
            raise ManifestValidationError(
                f"Entrypoint '{entrypoint}' escapes plugin directory."
            ) from exc

    raw_perms = raw.get("permissions", [])
    if not isinstance(raw_perms, list):
        raise ManifestValidationError("Field 'permissions' must be a list of strings.")
    perms: List[str] = []
    for perm in raw_perms:
        if not isinstance(perm, str) or perm.strip() not in KNOWN_PERMISSIONS:
            raise ManifestValidationError(
                f"Unknown permission '{perm}'. Allowed: {sorted(KNOWN_PERMISSIONS)}."
            )
        p = perm.strip()
        if p not in perms:
            perms.append(p)

    raw_cmds = raw.get("commands", [])
    if not isinstance(raw_cmds, list):
        raise ManifestValidationError("Field 'commands' must be a list.")
    commands: List[PluginCommand] = []
    for item in raw_cmds:
        if isinstance(item, str):
            trig = item.strip()
            if not trig:
                continue
            if not trig.startswith("/"):
                trig = "/" + trig
            commands.append(PluginCommand(trigger=trig.lower(), usage=trig.lower()))
        elif isinstance(item, dict):
            trig = str(item.get("trigger", "")).strip()
            if not trig:
                raise ManifestValidationError("Command object must include a non-empty 'trigger'.")
            if not trig.startswith("/"):
                trig = "/" + trig
            commands.append(PluginCommand(
                trigger=trig.lower(),
                description=str(item.get("description", "")).strip(),
                usage=str(item.get("usage", trig)).strip(),
            ))
        else:
            raise ManifestValidationError("Each entry in 'commands' must be a string or object.")

    return PluginManifest(
        id=plugin_id,
        name=name,
        version=version,
        entrypoint=entrypoint,
        schema_version=schema_version,
        description=str(raw.get("description", "")).strip(),
        author=str(raw.get("author", "")).strip(),
        permissions=tuple(perms),
        commands=tuple(commands),
    )


def load_manifest_file(manifest_path: Path) -> PluginManifest:
    """Read and validate a `manifest.json` file."""
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestValidationError(f"Failed to read manifest '{manifest_path}': {exc}") from exc
    return validate_manifest(raw, plugin_dir=manifest_path.parent)


class PluginContext:
    """Capability-gated API exposed to a loaded plugin."""

    def __init__(
        self,
        plugin_id: str,
        declared_permissions: FrozenSet[str],
        granted_permissions: FrozenSet[str],
        data_dir: Path,
        clipboard_getter: Optional[Callable[[], str]] = None,
        clipboard_setter: Optional[Callable[[str], None]] = None,
        http_getter: Optional[Callable[[str, float], str]] = None,
    ):
        self.plugin_id = plugin_id
        self.declared_permissions = declared_permissions
        self.granted_permissions = granted_permissions
        self.data_dir = data_dir
        self._clipboard_getter = clipboard_getter
        self._clipboard_setter = clipboard_setter
        self._http_getter = http_getter

    def has_permission(self, permission: str) -> bool:
        return (
            permission in self.declared_permissions
            and permission in self.granted_permissions
        )

    def require_permission(self, permission: str) -> None:
        if permission not in self.declared_permissions:
            raise PermissionDeniedError(
                f"Plugin '{self.plugin_id}' did not declare permission '{permission}' in manifest.json."
            )
        if permission not in self.granted_permissions:
            raise PermissionDeniedError(
                f"Permission '{permission}' is not granted to plugin '{self.plugin_id}'."
            )

    def _safe_path(self, rel_path: str) -> Path:
        candidate = Path(rel_path)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise PermissionDeniedError(
                f"Plugin '{self.plugin_id}' attempted path traversal: '{rel_path}'."
            )
        root = self.data_dir.resolve()
        resolved = (root / candidate).resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise PermissionDeniedError(
                f"Plugin '{self.plugin_id}' attempted access outside its data directory."
            ) from exc
        return resolved

    def read_file(self, rel_path: str) -> str:
        self.require_permission("filesystem:read")
        target = self._safe_path(rel_path)
        return target.read_text(encoding="utf-8")

    def write_file(self, rel_path: str, content: str) -> Path:
        self.require_permission("filesystem:write")
        target = self._safe_path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def read_clipboard(self) -> str:
        self.require_permission("clipboard:read")
        if self._clipboard_getter is None:
            return ""
        return str(self._clipboard_getter())

    def write_clipboard(self, text: str) -> None:
        self.require_permission("clipboard:write")
        if self._clipboard_setter is not None:
            self._clipboard_setter(str(text))

    def http_get(self, url: str, timeout: float = 5.0) -> str:
        self.require_permission("network")
        clean_url = str(url or "").strip()
        if not clean_url or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in clean_url):
            raise ValueError("Invalid URL: empty or contains whitespace/control characters.")
        parsed = urllib.parse.urlparse(clean_url)
        if parsed.scheme.lower() not in ALLOWED_HTTP_SCHEMES or not parsed.netloc:
            raise PermissionDeniedError(
                f"Plugin '{self.plugin_id}' blocked from non-HTTP(S) URL scheme '{parsed.scheme or 'none'}'."
            )
        clamped_timeout = max(0.1, min(float(timeout), MAX_HTTP_TIMEOUT))
        if self._http_getter is not None:
            return str(self._http_getter(clean_url, clamped_timeout))
        with urllib.request.urlopen(clean_url, timeout=clamped_timeout) as resp:  # noqa: S310
            data = resp.read(MAX_HTTP_RESPONSE_BYTES + 1)
            if len(data) > MAX_HTTP_RESPONSE_BYTES:
                raise ValueError(
                    f"HTTP response exceeded maximum allowed size ({MAX_HTTP_RESPONSE_BYTES} bytes)."
                )
            return data.decode("utf-8", errors="replace")


def run_with_isolation(
    func: Callable[..., Any],
    *args: Any,
    timeout: float = DEFAULT_HOOK_TIMEOUT,
    **kwargs: Any,
) -> Tuple[bool, Any, Optional[str]]:
    """Execute a plugin callable in a daemon thread with timeout & exception isolation."""
    outcome: Dict[str, Any] = {"done": False, "result": None, "error": None}

    def _runner() -> None:
        try:
            outcome["result"] = func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            outcome["done"] = True

    worker = threading.Thread(target=_runner, name="jugnu-plugin-sandbox", daemon=True)
    worker.start()
    worker.join(timeout=max(0.01, float(timeout)))

    if not outcome["done"]:
        return False, None, f"TimeoutError: Plugin call exceeded {timeout:.2f}s limit."
    if outcome["error"] is not None:
        return False, None, outcome["error"]
    return True, outcome["result"], None


@dataclass
class LoadedPlugin:
    """Runtime record for a validated, loaded plugin."""

    manifest: PluginManifest
    path: Path
    instance: Any
    context: PluginContext
    error_count: int = 0
    last_error: Optional[str] = None
    _commands: Dict[str, Callable[[str, Dict[str, Any]], str]] = field(default_factory=dict)

    def resolve_command(self, trigger: str) -> Optional[Callable[[str, Dict[str, Any]], str]]:
        trig = trigger.strip().lower()
        if trig in self._commands:
            return self._commands[trig]
        inst_cmds = getattr(self.instance, "commands", None)
        if isinstance(inst_cmds, dict) and trig in inst_cmds:
            entry = inst_cmds[trig]
            if isinstance(entry, dict) and callable(entry.get("handler")):
                return entry["handler"]
            if callable(entry):
                return entry
        return None


class PluginLoader:
    """Discovers, validates, sandboxes, and manages local JUGNU plugins."""

    def __init__(
        self,
        plugins_dir: Optional[Path | str] = None,
        data_dir: Optional[Path | str] = None,
        hook_timeout: float = DEFAULT_HOOK_TIMEOUT,
        permission_prompt: Optional[Callable[[PluginManifest, List[str]], bool]] = None,
        clipboard_getter: Optional[Callable[[], str]] = None,
        clipboard_setter: Optional[Callable[[str], None]] = None,
        http_getter: Optional[Callable[[str, float], str]] = None,
    ):
        base_dir = Path(data_dir) if data_dir is not None else Path.cwd()
        self.data_dir = base_dir
        self.plugins_dir = Path(plugins_dir) if plugins_dir is not None else (base_dir / PLUGINS_DIR_NAME)
        self.plugin_data_root = self.data_dir / ".plugin_data"
        self.config_file = self.data_dir / PLUGINS_CONFIG_FILE
        self.hook_timeout = max(0.05, float(hook_timeout))
        self.permission_prompt = permission_prompt
        self._clipboard_getter = clipboard_getter
        self._clipboard_setter = clipboard_setter
        self._http_getter = http_getter

        self.plugins: Dict[str, LoadedPlugin] = {}
        self.errors: Dict[str, str] = {}
        self._enabled_map: Dict[str, bool] = {}
        self._grants_map: Dict[str, List[str]] = {}
        self._load_generation = 0

        self._load_config()

    # ------------------------------------------------------------------
    # Config persistence
    # ------------------------------------------------------------------

    def _load_config(self) -> None:
        if not self.config_file.exists():
            return
        try:
            raw = json.loads(self.config_file.read_text(encoding="utf-8"))
            if isinstance(raw.get("enabled"), dict):
                self._enabled_map = {str(k): bool(v) for k, v in raw["enabled"].items()}
            if isinstance(raw.get("permissions"), dict):
                self._grants_map = {
                    str(k): [str(p) for p in v if str(p) in KNOWN_PERMISSIONS]
                    for k, v in raw["permissions"].items()
                    if isinstance(v, list)
                }
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to load plugin config %s: %s", self.config_file, exc)

    def _save_config(self) -> None:
        try:
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_file.with_suffix(".tmp")
            payload = {
                "enabled": self._enabled_map,
                "permissions": self._grants_map,
            }
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp, self.config_file)
        except OSError as exc:
            logger.error("Failed to save plugin config %s: %s", self.config_file, exc)

    # ------------------------------------------------------------------
    # Discovery & loading
    # ------------------------------------------------------------------

    def discover(self) -> List[LoadedPlugin]:
        """Discover and load all valid plugins under `self.plugins_dir`."""
        self.plugins.clear()
        self.errors.clear()
        if not self.plugins_dir.exists() or not self.plugins_dir.is_dir():
            return []

        loaded: List[LoadedPlugin] = []
        for entry in sorted(self.plugins_dir.iterdir()):
            if not entry.is_dir():
                continue
            manifest_path = entry / MANIFEST_FILE
            if not manifest_path.exists():
                continue
            try:
                plugin = self._load_plugin_dir(entry, manifest_path)
            except Exception as exc:  # noqa: BLE001
                self.errors[entry.name] = str(exc)
                logger.warning("Skipping invalid plugin '%s': %s", entry.name, exc)
                continue
            self.plugins[plugin.manifest.id] = plugin
            loaded.append(plugin)
        self._save_config()
        return loaded

    def reload(self) -> List[LoadedPlugin]:
        """Hot-reload all plugins from disk, preserving enable/permission choices."""
        self._load_generation += 1
        return self.discover()

    def _resolve_grants(self, manifest: PluginManifest) -> FrozenSet[str]:
        declared = list(manifest.permissions)
        if not declared:
            return frozenset()

        stored = set(self._grants_map.get(manifest.id, []))
        # Only keep permissions that are still declared.
        granted = stored & set(declared)
        pending = [p for p in declared if p not in granted]

        if pending and self.permission_prompt is not None:
            try:
                approved = bool(self.permission_prompt(manifest, pending))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Permission prompt failed for '%s': %s", manifest.id, exc)
                approved = False
            if approved:
                granted.update(pending)
                self._grants_map[manifest.id] = sorted(granted)
        # Network and all unapproved permissions stay OFF by default.
        return frozenset(granted)

    def _make_context(self, manifest: PluginManifest, granted: FrozenSet[str]) -> PluginContext:
        return PluginContext(
            plugin_id=manifest.id,
            declared_permissions=frozenset(manifest.permissions),
            granted_permissions=granted,
            data_dir=self.plugin_data_root / manifest.id,
            clipboard_getter=self._clipboard_getter,
            clipboard_setter=self._clipboard_setter,
            http_getter=self._http_getter,
        )

    def _load_plugin_dir(self, plugin_dir: Path, manifest_path: Path) -> LoadedPlugin:
        manifest = load_manifest_file(manifest_path)
        ep_path = (plugin_dir / manifest.entrypoint_file).resolve()
        if not ep_path.exists():
            raise ManifestValidationError(
                f"Entrypoint file '{manifest.entrypoint_file}' not found in '{plugin_dir.name}'."
            )

        mod_name = f"_jugnu_plugin_{manifest.id}_{self._load_generation}"
        spec = importlib.util.spec_from_file_location(mod_name, str(ep_path))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Could not create module spec for '{ep_path}'.")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        attr = getattr(module, manifest.entrypoint_attr, None)
        if attr is None:
            raise AttributeError(
                f"Entrypoint attribute '{manifest.entrypoint_attr}' not found in '{manifest.entrypoint_file}'."
            )

        granted = self._resolve_grants(manifest)
        context = self._make_context(manifest, granted)

        ok, instance, err = run_with_isolation(
            lambda: attr(context) if callable(attr) else attr,
            timeout=self.hook_timeout,
        )
        if not ok:
            raise RuntimeError(f"Plugin initialization failed: {err}")

        if manifest.id not in self._enabled_map:
            self._enabled_map[manifest.id] = True

        loaded = LoadedPlugin(
            manifest=manifest,
            path=plugin_dir,
            instance=instance,
            context=context,
        )

        # Allow simple plugins exposing `handle_command(trigger, args, ctx)` or `commands` dict.
        inst_cmds = getattr(instance, "commands", None)
        if isinstance(inst_cmds, dict):
            for trig, meta in inst_cmds.items():
                norm = trig.strip().lower()
                if not norm.startswith("/"):
                    norm = "/" + norm
                if isinstance(meta, dict) and callable(meta.get("handler")):
                    loaded._commands[norm] = meta["handler"]
                elif callable(meta):
                    loaded._commands[norm] = meta
        return loaded

    # ------------------------------------------------------------------
    # Runtime enable / disable / permissions
    # ------------------------------------------------------------------

    def is_enabled(self, plugin_id: str) -> bool:
        return bool(self._enabled_map.get(plugin_id, True))

    def enable_plugin(self, plugin_id: str) -> bool:
        if plugin_id not in self.plugins:
            return False
        self._enabled_map[plugin_id] = True
        self._save_config()
        return True

    def disable_plugin(self, plugin_id: str) -> bool:
        if plugin_id not in self.plugins:
            return False
        self._enabled_map[plugin_id] = False
        self._save_config()
        return True

    def inspect_permissions(self, plugin_id: str) -> Dict[str, Any]:
        plugin = self.plugins.get(plugin_id)
        if plugin is None:
            return {}
        granted = plugin.context.granted_permissions
        return {
            "id": plugin.manifest.id,
            "name": plugin.manifest.name,
            "declared": list(plugin.manifest.permissions),
            "granted": sorted(granted),
            "details": [
                {
                    "permission": perm,
                    "granted": perm in granted,
                    "sensitive": perm in SENSITIVE_PERMISSIONS,
                    "description": PERMISSION_DESCRIPTIONS.get(perm, ""),
                }
                for perm in plugin.manifest.permissions
            ],
        }

    def grant_permission(self, plugin_id: str, permission: str) -> bool:
        plugin = self.plugins.get(plugin_id)
        if plugin is None or permission not in plugin.manifest.permissions:
            return False
        updated = set(plugin.context.granted_permissions)
        updated.add(permission)
        plugin.context.granted_permissions = frozenset(updated)
        self._grants_map[plugin_id] = sorted(updated)
        self._save_config()
        return True

    def revoke_permission(self, plugin_id: str, permission: str) -> bool:
        plugin = self.plugins.get(plugin_id)
        if plugin is None or permission not in KNOWN_PERMISSIONS:
            return False
        updated = set(plugin.context.granted_permissions)
        updated.discard(permission)
        plugin.context.granted_permissions = frozenset(updated)
        self._grants_map[plugin_id] = sorted(updated)
        self._save_config()
        return True

    def list_plugins(self) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        for pid, plugin in self.plugins.items():
            m = plugin.manifest
            result.append({
                "id": m.id,
                "name": m.name,
                "version": m.version,
                "description": m.description,
                "author": m.author,
                "enabled": self.is_enabled(pid),
                "permissions": list(m.permissions),
                "granted_permissions": sorted(plugin.context.granted_permissions),
                "commands": [c.trigger for c in m.commands] or sorted(plugin._commands.keys()),
                "error_count": plugin.error_count,
                "last_error": plugin.last_error,
            })
        return result

    def list_errors(self) -> Dict[str, str]:
        return dict(self.errors)

    def get_available_slash_commands(self) -> List[Dict[str, str]]:
        cmds: List[Dict[str, str]] = []
        for pid, plugin in self.plugins.items():
            if not self.is_enabled(pid):
                continue
            for cmd in plugin.manifest.commands:
                cmds.append({
                    "command": cmd.trigger,
                    "description": cmd.description or plugin.manifest.description,
                    "usage": cmd.usage or cmd.trigger,
                    "plugin": plugin.manifest.name,
                })
        return sorted(cmds, key=lambda c: c["command"])

    # ------------------------------------------------------------------
    # Isolated execution
    # ------------------------------------------------------------------

    def handle_command(self, text: str, context: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """Dispatch a slash command to an enabled plugin with timeout & crash isolation."""
        trimmed = (text or "").strip()
        if not trimmed.startswith("/"):
            return None
        parts = trimmed.split(maxsplit=1)
        trigger = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        for pid, plugin in self.plugins.items():
            if not self.is_enabled(pid):
                continue
            handler = plugin.resolve_command(trigger)
            if handler is None:
                continue
            ok, res, err = run_with_isolation(
                handler, args, context or {}, timeout=self.hook_timeout
            )
            if not ok:
                plugin.error_count += 1
                plugin.last_error = err
                logger.warning("Plugin '%s' command '%s' isolated error: %s", pid, trigger, err)
                return f"❌ Plugin `{plugin.manifest.name}` error executing `{trigger}`: {err}"
            return "" if res is None else str(res)
        return None

    def dispatch_hook(self, hook_name: str, *args: Any, **kwargs: Any) -> Dict[str, Tuple[bool, Any, Optional[str]]]:
        """Invoke a lifecycle hook on every enabled plugin with timeout & crash isolation."""
        results: Dict[str, Tuple[bool, Any, Optional[str]]] = {}
        for pid, plugin in self.plugins.items():
            if not self.is_enabled(pid):
                continue
            hook = getattr(plugin.instance, hook_name, None)
            if not callable(hook):
                continue
            ok, val, err = run_with_isolation(hook, *args, timeout=self.hook_timeout, **kwargs)
            if not ok:
                plugin.error_count += 1
                plugin.last_error = err
                logger.warning("Plugin '%s' hook '%s' isolated error: %s", pid, hook_name, err)
            results[pid] = (ok, val, err)
        return results


_default_loader: Optional[PluginLoader] = None


def get_plugin_loader(
    plugins_dir: Optional[Path | str] = None,
    data_dir: Optional[Path | str] = None,
) -> PluginLoader:
    global _default_loader
    if _default_loader is None or (data_dir and Path(data_dir) != _default_loader.data_dir):
        _default_loader = PluginLoader(plugins_dir=plugins_dir, data_dir=data_dir)
        _default_loader.discover()
    return _default_loader
