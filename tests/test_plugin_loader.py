"""Comprehensive tests for the Sandboxed Plugin/Extension SDK (Issue #169)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from plugin_loader import (
    ManifestValidationError,
    PermissionDeniedError,
    PluginContext,
    PluginLoader,
    run_with_isolation,
    validate_manifest,
)


def _write_plugin(base_dir: Path, folder: str, manifest: dict, code: str) -> Path:
    pdir = base_dir / folder
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    ep_file = manifest.get("entrypoint", "plugin.py").split(":", 1)[0]
    (pdir / ep_file).write_text(code, encoding="utf-8")
    return pdir


# ---------------------------------------------------------------------------
# Manifest validation tests
# ---------------------------------------------------------------------------

def test_validate_manifest_valid():
    manifest = validate_manifest({
        "schema_version": "1.0",
        "id": "my_plugin-1",
        "name": "My Plugin",
        "version": "1.2.3",
        "entrypoint": "plugin.py:create_plugin",
        "permissions": ["filesystem:read", "clipboard:write"],
        "commands": [{"trigger": "hello", "description": "Say hi"}],
    })
    assert manifest.id == "my_plugin-1"
    assert manifest.permissions == ("filesystem:read", "clipboard:write")
    assert manifest.commands[0].trigger == "/hello"
    assert manifest.entrypoint_file == "plugin.py"
    assert manifest.entrypoint_attr == "create_plugin"


@pytest.mark.parametrize("bad_manifest,match", [
    ({"schema_version": "2.0", "id": "ok_id", "name": "X", "version": "1.0.0", "entrypoint": "p.py"}, "schema_version"),
    ({"id": "ok_id", "name": "X", "version": "1.0.0"}, "entrypoint"),
    ({"id": "Bad ID!", "name": "X", "version": "1.0.0", "entrypoint": "p.py"}, "Invalid plugin id"),
    ({"id": "ok_id", "name": "X", "version": "v1", "entrypoint": "p.py"}, "Invalid version"),
    ({"id": "ok_id", "name": "X", "version": "1.0.0", "entrypoint": "../evil.py"}, "path traversal"),
    ({"id": "ok_id", "name": "X", "version": "1.0.0", "entrypoint": "/abs/evil.py"}, "relative path"),
    ({"id": "ok_id", "name": "X", "version": "1.0.0", "entrypoint": "p.py", "permissions": ["root"]}, "Unknown permission"),
])
def test_validate_manifest_rejects_invalid(bad_manifest, match):
    with pytest.raises(ManifestValidationError, match=match):
        validate_manifest(bad_manifest)


# ---------------------------------------------------------------------------
# Example plugin discovery & execution
# ---------------------------------------------------------------------------

def test_shipped_word_stats_example_plugin(tmp_path):
    repo_plugins = Path(__file__).resolve().parent.parent / "plugins"
    loader = PluginLoader(plugins_dir=repo_plugins, data_dir=tmp_path)
    loaded = loader.discover()
    ids = [p.manifest.id for p in loaded]
    assert "word_stats" in ids
    assert loader.list_errors() == {}

    reply = loader.handle_command("/wordstats hello world from jugnu")
    assert reply is not None
    assert "4 word(s)" in reply
    assert loader.inspect_permissions("word_stats")["declared"] == []


# ---------------------------------------------------------------------------
# Capability-based permissions & sandbox context
# ---------------------------------------------------------------------------

def test_plugin_context_blocks_undeclared_and_ungranted_permissions(tmp_path):
    ctx = PluginContext(
        plugin_id="demo",
        declared_permissions=frozenset({"filesystem:read", "network"}),
        granted_permissions=frozenset({"filesystem:read"}),  # network NOT granted
        data_dir=tmp_path / "demo_data",
    )

    with pytest.raises(PermissionDeniedError, match="not granted"):
        ctx.http_get("https://example.com")

    with pytest.raises(PermissionDeniedError, match="did not declare"):
        ctx.write_file("note.txt", "blocked")

    with pytest.raises(PermissionDeniedError, match="did not declare"):
        ctx.read_clipboard()

    with pytest.raises(PermissionDeniedError, match="path traversal"):
        ctx.read_file("../secret.txt")


def test_network_permission_is_off_by_default_and_grantable(tmp_path):
    plugins_dir = tmp_path / "plugins"
    _write_plugin(
        plugins_dir,
        "net_demo",
        {
            "id": "net_demo",
            "name": "Net Demo",
            "version": "1.0.0",
            "entrypoint": "plugin.py:create_plugin",
            "permissions": ["network"],
            "commands": ["/fetch"],
        },
        """
class NetPlugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.commands = {"/fetch": self.fetch}

    def fetch(self, args, context):
        return self.ctx.http_get("https://example.test/data")

def create_plugin(ctx):
    return NetPlugin(ctx)
""",
    )

    loader = PluginLoader(
        plugins_dir=plugins_dir,
        data_dir=tmp_path,
        http_getter=lambda url, _t: f"OK:{url}",
    )
    loader.discover()

    # Denied by default without explicit user grant.
    res = loader.handle_command("/fetch")
    assert res is not None and "PermissionDeniedError" in res

    # Explicitly grant at runtime.
    assert loader.grant_permission("net_demo", "network") is True
    assert loader.handle_command("/fetch") == "OK:https://example.test/data"

    # Revoking blocks immediately.
    assert loader.revoke_permission("net_demo", "network") is True
    res2 = loader.handle_command("/fetch")
    assert res2 is not None and "PermissionDeniedError" in res2


def test_permission_prompt_approval_persists_across_reload(tmp_path):
    plugins_dir = tmp_path / "plugins"
    clipboard = {"text": "copied value"}
    _write_plugin(
        plugins_dir,
        "clip_demo",
        {
            "id": "clip_demo",
            "name": "Clip Demo",
            "version": "1.0.0",
            "entrypoint": "plugin.py:create_plugin",
            "permissions": ["clipboard:read", "clipboard:write"],
            "commands": ["/clip"],
        },
        """
class ClipPlugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.commands = {"/clip": self.clip}

    def clip(self, args, context):
        if args:
            self.ctx.write_clipboard(args)
            return "written"
        return self.ctx.read_clipboard()

def create_plugin(ctx):
    return ClipPlugin(ctx)
""",
    )

    prompt_calls = []

    def approve_prompt(manifest, pending):
        prompt_calls.append((manifest.id, list(pending)))
        return True

    loader = PluginLoader(
        plugins_dir=plugins_dir,
        data_dir=tmp_path,
        permission_prompt=approve_prompt,
        clipboard_getter=lambda: clipboard["text"],
        clipboard_setter=lambda val: clipboard.__setitem__("text", val),
    )
    loader.discover()
    assert len(prompt_calls) == 1
    assert loader.handle_command("/clip") == "copied value"
    assert loader.handle_command("/clip updated") == "written"
    assert clipboard["text"] == "updated"

    # Reload should reuse persisted grants without re-prompting.
    loader.reload()
    assert len(prompt_calls) == 1


# ---------------------------------------------------------------------------
# Crash isolation, timeout isolation, enable/disable, and bad manifests
# ---------------------------------------------------------------------------

def test_exception_and_timeout_isolation(tmp_path):
    plugins_dir = tmp_path / "plugins"
    _write_plugin(
        plugins_dir,
        "buggy",
        {
            "id": "buggy",
            "name": "Buggy Plugin",
            "version": "1.0.0",
            "entrypoint": "plugin.py:create_plugin",
            "commands": ["/boom", "/hang"],
        },
        """
import time

class Buggy:
    def __init__(self, ctx):
        self.commands = {"/boom": self.boom, "/hang": self.hang}

    def boom(self, args, ctx):
        raise RuntimeError("kaboom")

    def hang(self, args, ctx):
        time.sleep(2.0)
        return "too late"

    def on_chat_created(self, chat_id):
        raise ValueError("hook failed")

def create_plugin(ctx):
    return Buggy(ctx)
""",
    )

    # Also add an invalid plugin folder to verify it's skipped cleanly.
    bad_dir = plugins_dir / "broken_manifest"
    bad_dir.mkdir(parents=True)
    (bad_dir / "manifest.json").write_text("{not valid json", encoding="utf-8")

    loader = PluginLoader(plugins_dir=plugins_dir, data_dir=tmp_path, hook_timeout=0.1)
    loader.discover()
    assert "buggy" in loader.plugins
    assert "broken_manifest" in loader.list_errors()

    boom_res = loader.handle_command("/boom")
    assert boom_res is not None and "kaboom" in boom_res

    hang_res = loader.handle_command("/hang")
    assert hang_res is not None and "TimeoutError" in hang_res

    hook_results = loader.dispatch_hook("on_chat_created", "chat-1")
    ok, _val, err = hook_results["buggy"]
    assert ok is False and "hook failed" in (err or "")
    assert loader.plugins["buggy"].error_count == 3


def test_enable_disable_and_reload_preserve_state(tmp_path):
    plugins_dir = tmp_path / "plugins"
    _write_plugin(
        plugins_dir,
        "greeter",
        {
            "id": "greeter",
            "name": "Greeter",
            "version": "1.0.0",
            "entrypoint": "plugin.py:create_plugin",
            "commands": ["/hi"],
        },
        """
class Greeter:
    def __init__(self, ctx):
        self.commands = {"/hi": lambda a, c: f"hello {a}".strip()}

def create_plugin(ctx):
    return Greeter(ctx)
""",
    )

    loader = PluginLoader(plugins_dir=plugins_dir, data_dir=tmp_path)
    loader.discover()
    assert loader.handle_command("/hi world") == "hello world"

    assert loader.disable_plugin("greeter") is True
    assert loader.is_enabled("greeter") is False
    assert loader.handle_command("/hi world") is None

    # State persists across reload.
    loader.reload()
    assert loader.is_enabled("greeter") is False
    assert loader.handle_command("/hi world") is None

    assert loader.enable_plugin("greeter") is True
    assert loader.handle_command("/hi back") == "hello back"


def test_run_with_isolation_helper():
    ok, val, err = run_with_isolation(lambda x: x * 2, 21, timeout=0.5)
    assert (ok, val, err) == (True, 42, None)


def test_http_get_blocks_file_and_non_http_schemes(tmp_path):
    """A plugin with network permission must not read local files via file:// URLs."""
    from plugin_loader import PluginContext

    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET", encoding="utf-8")

    ctx = PluginContext(
        plugin_id="net_plugin",
        declared_permissions=frozenset({"network"}),
        granted_permissions=frozenset({"network"}),
        data_dir=tmp_path / "data",
    )

    for bad_url in (
        secret.as_uri(),
        "file:///etc/passwd",
        "ftp://example.com/file.txt",
        "data:text/plain,hello",
        "javascript:alert(1)",
    ):
        with pytest.raises(PermissionDeniedError):
            ctx.http_get(bad_url)

    with pytest.raises(ValueError):
        ctx.http_get("https://example.com/has space")


def test_http_get_enforces_response_size_cap(tmp_path, monkeypatch):
    """Oversized HTTP responses must be rejected instead of exhausting memory."""
    import io
    from plugin_loader import MAX_HTTP_RESPONSE_BYTES, PluginContext

    class _FakeResp:
        def __init__(self, payload: bytes):
            self._buf = io.BytesIO(payload)

        def read(self, n: int = -1) -> bytes:
            return self._buf.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    ctx = PluginContext(
        plugin_id="net_plugin",
        declared_permissions=frozenset({"network"}),
        granted_permissions=frozenset({"network"}),
        data_dir=tmp_path / "data",
    )

    monkeypatch.setattr(
        "plugin_loader.urllib.request.urlopen",
        lambda url, timeout=5.0: _FakeResp(b"x" * (MAX_HTTP_RESPONSE_BYTES + 10)),
    )
    with pytest.raises(ValueError, match="maximum allowed size"):
        ctx.http_get("https://example.com/huge")

    monkeypatch.setattr(
        "plugin_loader.urllib.request.urlopen",
        lambda url, timeout=5.0: _FakeResp(b"hello"),
    )
    assert ctx.http_get("https://example.com/ok") == "hello"
