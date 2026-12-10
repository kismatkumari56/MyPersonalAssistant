"""Unit and Desktop GUI tests for Offline Model Health, Latency Benchmark & Resource Profiler."""
import json
import os
import threading
import time
import tkinter as tk
import types
from unittest.mock import patch
import pytest
import requests

import core
from desktop_app import JugnuApp
from diagnostics import (
    BENCHMARK_PROMPT,
    BenchmarkResult,
    BenchmarkWorker,
    DiagnosticsManager,
    benchmark_model,
    export_markdown_report,
    get_system_resources,
    redact_sensitive_paths,
    run_health_check,
)
from strings import STRINGS


# ---------------------------------------------------------------------------
# Health Check & Ollama Metadata Tests
# ---------------------------------------------------------------------------

def test_health_check_healthy(tmp_path):
    tags_resp = requests.Response()
    tags_resp.status_code = 200
    tags_resp._content = json.dumps({
        "models": [
            {
                "name": core.MODEL,
                "size": 2_147_483_648,
                "details": {"parameter_size": "3B", "quantization_level": "Q4_K_M", "family": "llama"},
            },
            {
                "name": "mistral:latest",
                "size": 4_294_967_296,
                "details": {"parameter_size": "7B", "quantization_level": "Q4_0", "family": "mistral"},
            },
        ]
    }).encode()

    show_resp = requests.Response()
    show_resp.status_code = 200
    show_resp._content = json.dumps({
        "details": {"parameter_size": "3B", "quantization_level": "Q4_K_M", "family": "llama"},
        "model_info": {"llama.context_length": 131072},
    }).encode()

    test_files = [str(tmp_path / "jugnu_history.json"), str(tmp_path / "jugnu_settings.json")]
    with patch("core.requests.get", return_value=tags_resp), \
         patch("core.requests.post", return_value=show_resp):
        report = run_health_check(data_files=test_files)

    assert report.status == "healthy"
    assert report.ollama_reachable is True
    assert report.active_model_installed is True
    assert len(report.installed_models) == 2
    assert report.installed_models[0]["size_gb"] == 2.0
    assert report.active_model_details["context_length"] == 131072
    assert all(report.write_permissions.values())
    assert report.remediation_tips == []


def test_health_check_missing_active_model(tmp_path):
    tags_resp = requests.Response()
    tags_resp.status_code = 200
    tags_resp._content = json.dumps({
        "models": [{"name": "other-model:latest", "size": 1_000_000_000, "details": {}}]
    }).encode()
    show_resp = requests.Response()
    show_resp.status_code = 200
    show_resp._content = b'{"details": {}, "model_info": {}}'

    with patch("core.requests.get", return_value=tags_resp), \
         patch("core.requests.post", return_value=show_resp):
        report = run_health_check(data_files=[str(tmp_path / "h.json")])

    assert report.status == "degraded"
    assert report.ollama_reachable is True
    assert report.active_model_installed is False
    assert any("ollama pull" in tip for tip in report.remediation_tips)


def test_health_check_ollama_offline(tmp_path):
    with patch("core.requests.get", side_effect=requests.ConnectionError("refused")):
        report = run_health_check(data_files=[str(tmp_path / "h.json")])

    assert report.status == "offline"
    assert report.ollama_reachable is False
    assert any("ollama serve" in tip for tip in report.remediation_tips)


# ---------------------------------------------------------------------------
# System Resources & Report Redaction Tests
# ---------------------------------------------------------------------------

def test_system_resources_stdlib_fallback():
    res = get_system_resources(allow_psutil=False)
    assert res.backend == "stdlib"
    assert res.cpu_count >= 1
    assert res.disk_total_gb > 0
    assert res.disk_free_gb >= 0


def test_redacted_markdown_report():
    home_win = r"C:\Users\SecretAlice\MyPersonalAssistant\file.json"
    home_nix = "/home/secretbob/project"
    assert "[USER_HOME]" in redact_sensitive_paths(home_win)
    assert "SecretAlice" not in redact_sensitive_paths(home_win)
    assert "secretbob" not in redact_sensitive_paths(home_nix)

    with patch("core.requests.get", side_effect=requests.ConnectionError(r"C:\Users\AliceUser\sock")):
        health = run_health_check()
    resources = get_system_resources(allow_psutil=False)
    benchmarks = [BenchmarkResult(model="test-model", ttft=0.12, tps=45.5, total_latency=0.8, tokens=30, status="ok")]

    md = export_markdown_report(health, resources, benchmarks)
    assert "# JUGNU Diagnostic & Benchmark Report" in md
    assert "AliceUser" not in md
    assert "| `test-model` | 0.12 | 45.5 | 0.8 | 30 | ok |" in md


# ---------------------------------------------------------------------------
# Micro-Benchmark & Background Worker Persistence Tests
# ---------------------------------------------------------------------------

def test_benchmark_model_and_worker_persistence(tmp_path):
    store = str(tmp_path / "bench.json")
    mgr = DiagnosticsManager(filepath=store)

    def fake_stream(messages, model=None, **_kwargs):
        assert messages[-1]["content"] == BENCHMARK_PROMPT
        yield {"delta": "Fast ", "done": False}
        yield {"delta": "local ", "done": False}
        yield {"delta": "AI.", "done": True, "eval_count": 20, "eval_duration": 500_000_000}

    done_ev = threading.Event()
    finished = []

    with patch("diagnostics.stream_chat", side_effect=fake_stream):
        worker = BenchmarkWorker(
            models=["model-a", "model-b"],
            manager=mgr,
            on_finished=lambda res: (finished.extend(res), done_ev.set()),
        )
        worker.start()
        assert done_ev.wait(timeout=3.0)
        worker.join(timeout=1.0)

    assert len(finished) == 2
    assert all(r.status == "ok" and r.tps == 40.0 and r.tokens == 20 and r.ttft > 0 for r in finished)
    assert os.path.exists(store)

    mgr2 = DiagnosticsManager(filepath=store)
    assert len(mgr2.history) == 2
    assert [r.model for r in mgr2.history] == ["model-a", "model-b"]


def test_benchmark_model_handles_error():
    def err_stream(_messages, **_kwargs):
        yield {"error": "connection", "detail": "Ollama offline", "done": True}

    with patch("diagnostics.stream_chat", side_effect=err_stream):
        res = benchmark_model("missing-model")
    assert res.status == "error"
    assert "Ollama offline" in res.error


# ---------------------------------------------------------------------------
# Desktop DiagnosticsDialog UI Tests
# ---------------------------------------------------------------------------

@pytest.fixture
def tk_app(tmp_path, monkeypatch):
    monkeypatch.setattr(JugnuApp, "warm_up", lambda self: None)
    monkeypatch.setattr("desktop_app.TTSManager", lambda *a, **k: types.SimpleNamespace(
        available=False, speaking=False, voices=[], stop=lambda: None,
        speak=lambda _t: None, apply_settings=lambda *_a: None, shutdown=lambda: None,
    ))
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("No display available for Tk")
    root.withdraw()
    app = JugnuApp(root)
    app.diagnostics_manager = DiagnosticsManager(filepath=str(tmp_path / "ui_bench.json"))
    yield app, root

    for timer in root.tk.splitlist(root.tk.call("after", "info")):
        try:
            root.after_cancel(timer)
        except tk.TclError:
            pass
    root.destroy()


def test_diagnostics_dialog_health_bench_and_export(tk_app, tmp_path):
    assert not (set(STRINGS["en"]) ^ set(STRINGS["hinglish"]))
    app, root = tk_app
    assert hasattr(app, "diagnostics_btn") and app.diagnostics_btn.winfo_exists()

    tags_resp = requests.Response()
    tags_resp.status_code = 200
    tags_resp._content = json.dumps({"models": [{"name": "m1:latest", "size": 1024 ** 3, "details": {}}]}).encode()
    show_resp = requests.Response()
    show_resp.status_code = 200
    show_resp._content = b'{"details": {}, "model_info": {}}'

    with patch("core.requests.get", return_value=tags_resp), \
         patch("core.requests.post", return_value=show_resp):
        dlg = app.open_diagnostics_dialog()

    assert dlg.winfo_exists()
    assert "m1:latest" in dlg.health_text.get("1.0", "end-1c")

    def fake_stream(_messages, **_kwargs):
        yield {"delta": "ok", "done": True, "eval_count": 10, "eval_duration": 250_000_000}

    with patch("diagnostics.stream_chat", side_effect=fake_stream):
        dlg.do_benchmark()
        deadline = time.time() + 3.0
        while time.time() < deadline:
            dlg.poll_ui_queue()
            root.update()
            if str(dlg.btn_bench["state"]) == "normal" and len(app.diagnostics_manager.history) == 1:
                break
            time.sleep(0.02)

    assert len(app.diagnostics_manager.history) == 1
    assert app.diagnostics_manager.history[0].tps == 40.0

    # Verify Markdown export writes sanitized file without chat contents
    out_md = str(tmp_path / "report.md")
    with patch("diagnostics_dialog.filedialog.asksaveasfilename", return_value=out_md), \
         patch("diagnostics_dialog.messagebox.showinfo"):
        dlg.do_export_report()
    assert os.path.exists(out_md)
    assert "m1:latest" in open(out_md, encoding="utf-8").read()
    dlg._on_close()
