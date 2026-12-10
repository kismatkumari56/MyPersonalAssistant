"""Offline Model Health, Latency Benchmark & Resource Profiler for JUGNU.

Provides:
- Environment & Ollama health checks (daemon reachability, installed models &
  quantization/context metadata, Python/UI versions, data-file write permissions)
  with clear remediation tips.
- Safe cross-platform CPU/RAM/disk snapshot (psutil if available, stdlib fallback).
- Non-destructive local micro-benchmark (TTFT, Tokens/sec, Total Latency) with
  local JSON persistence (diagnostics_benchmarks.json) and async worker.
- Automatically redacted Markdown diagnostic report exporter.
"""
from __future__ import annotations

import ctypes
import importlib.metadata
import json
import os
import platform
import re
import shutil
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from core import MODEL, inspect_ollama_models, show_ollama_model, stream_chat


BENCHMARKS_FILE = "diagnostics_benchmarks.json"
BENCHMARK_PROMPT = "Reply with five short words about computing."
_USER_HOME_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\Users\\[^\\/\s]+|/home/[^/\s]+|/Users/[^/\s]+)"
)


def redact_sensitive_paths(text: str) -> str:
    """Mask OS user home directory paths and account usernames from reports."""
    if not text:
        return ""
    masked = _USER_HOME_PATH_RE.sub("[USER_HOME]", text)
    home = os.path.expanduser("~")
    if home and len(home) > 3:
        masked = masked.replace(home, "[USER_HOME]")
    return masked


@dataclass
class SystemResources:
    """Cross-platform hardware & OS resource snapshot."""
    cpu_count: int
    cpu_percent: Optional[float]
    ram_total_gb: Optional[float]
    ram_available_gb: Optional[float]
    disk_total_gb: float
    disk_free_gb: float
    backend: str = "stdlib"


def _stdlib_memory_gb() -> tuple[Optional[float], Optional[float]]:
    if sys.platform == "win32":
        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                gb = 1024 ** 3
                return round(stat.ullTotalPhys / gb, 2), round(stat.ullAvailPhys / gb, 2)
        except Exception:
            pass
    elif os.path.exists("/proc/meminfo"):
        try:
            info = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        val = parts[1].strip().split()[0]
                        info[parts[0]] = int(val)
            kb_gb = 1024 ** 2
            tot = round(info["MemTotal"] / kb_gb, 2) if "MemTotal" in info else None
            avail = round(info["MemAvailable"] / kb_gb, 2) if "MemAvailable" in info else None
            return tot, avail
        except Exception:
            pass
    return None, None


def get_system_resources(path: str = ".", allow_psutil: bool = True) -> SystemResources:
    """Collect CPU, RAM, and disk availability safely using psutil or stdlib fallbacks."""
    disk = shutil.disk_usage(os.path.abspath(path))
    gb = 1024 ** 3
    disk_tot = round(disk.total / gb, 2)
    disk_free = round(disk.free / gb, 2)

    if allow_psutil:
        try:
            import psutil
            mem = psutil.virtual_memory()
            return SystemResources(
                cpu_count=psutil.cpu_count(logical=True) or (os.cpu_count() or 1),
                cpu_percent=round(float(psutil.cpu_percent(interval=0.05)), 1),
                ram_total_gb=round(mem.total / gb, 2),
                ram_available_gb=round(mem.available / gb, 2),
                disk_total_gb=disk_tot,
                disk_free_gb=disk_free,
                backend="psutil",
            )
        except Exception:
            pass

    ram_tot, ram_avail = _stdlib_memory_gb()
    cpu_pct = None
    if hasattr(os, "getloadavg"):
        try:
            cores = os.cpu_count() or 1
            cpu_pct = round(min(100.0, (os.getloadavg()[0] / cores) * 100.0), 1)
        except OSError:
            pass

    return SystemResources(
        cpu_count=os.cpu_count() or 1,
        cpu_percent=cpu_pct,
        ram_total_gb=ram_tot,
        ram_available_gb=ram_avail,
        disk_total_gb=disk_tot,
        disk_free_gb=disk_free,
        backend="stdlib",
    )


def _installed_pkg_version(name: str) -> Optional[str]:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def check_write_permissions(data_files: Optional[List[str]] = None) -> Dict[str, bool]:
    """Safely inspect write access for JUGNU data files without altering contents."""
    targets = data_files or ["jugnu_history.json", "jugnu_settings.json", "jugnu_history.enc"]
    results: Dict[str, bool] = {}
    for target in targets:
        abs_p = os.path.abspath(target)
        check_path = abs_p if os.path.exists(abs_p) else (os.path.dirname(abs_p) or ".")
        results[os.path.basename(target)] = os.access(check_path, os.W_OK)
    return results


@dataclass
class HealthReport:
    """Comprehensive offline environment & Ollama health report."""
    status: str  # "healthy", "degraded", "offline"
    ollama_reachable: bool
    ollama_error: Optional[str]
    active_model: str
    active_model_installed: bool
    installed_models: List[Dict[str, Any]]
    active_model_details: Dict[str, Any]
    python_version: str
    platform_info: str
    tk_version: str
    pyside6_version: Optional[str]
    write_permissions: Dict[str, bool]
    remediation_tips: List[str] = field(default_factory=list)
    checked_at: str = field(default_factory=lambda: datetime.now().isoformat())


def run_health_check(data_files: Optional[List[str]] = None, timeout: int = 3) -> HealthReport:
    """Inspect Ollama daemon reachability, model metadata, runtime versions, and file perms."""
    info = inspect_ollama_models(timeout=timeout)
    reachable = bool(info.get("reachable"))
    models = info.get("models") or []
    error = info.get("error")

    installed_names = [m["name"] for m in models]
    active_installed = any(
        n == MODEL or n.split(":")[0] == MODEL.split(":")[0]
        for n in installed_names
    )

    active_details: Dict[str, Any] = {}
    if reachable and installed_names:
        target = MODEL if MODEL in installed_names else installed_names[0]
        active_details = show_ollama_model(target, timeout=timeout)

    perms = check_write_permissions(data_files)
    tips: List[str] = []
    status = "healthy"

    if not reachable:
        status = "offline"
        tips.append("Ollama daemon is not reachable. Launch Ollama or run `ollama serve` in a terminal.")
    elif not models:
        status = "degraded"
        tips.append(f"No local models installed in Ollama. Pull the default model with `ollama pull {MODEL}`.")
    elif not active_installed:
        status = "degraded"
        tips.append(f"Default model '{MODEL}' is missing locally. Run `ollama pull {MODEL}` to enable it.")

    unwritable = [k for k, ok in perms.items() if not ok]
    if unwritable:
        if status == "healthy":
            status = "degraded"
        tips.append(f"Directory/file lacks write permissions for: {', '.join(unwritable)}.")

    try:
        import tkinter as tk
        tk_ver = f"{tk.TkVersion}"
    except Exception:
        tk_ver = "unavailable"

    return HealthReport(
        status=status,
        ollama_reachable=reachable,
        ollama_error=error,
        active_model=MODEL,
        active_model_installed=active_installed,
        installed_models=models,
        active_model_details=active_details,
        python_version=platform.python_version(),
        platform_info=f"{platform.system()} {platform.release()} ({platform.machine()})",
        tk_version=tk_ver,
        pyside6_version=_installed_pkg_version("PySide6"),
        write_permissions=perms,
        remediation_tips=tips,
    )


@dataclass
class BenchmarkResult:
    """Single model non-destructive micro-benchmark result."""
    model: str
    ttft: float = 0.0
    tps: float = 0.0
    total_latency: float = 0.0
    tokens: int = 0
    status: str = "ok"
    error: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BenchmarkResult":
        return cls(
            model=str(data.get("model", "")),
            ttft=float(data.get("ttft", 0.0)),
            tps=float(data.get("tps", 0.0)),
            total_latency=float(data.get("total_latency", 0.0)),
            tokens=int(data.get("tokens", 0)),
            status=str(data.get("status", "ok")),
            error=data.get("error"),
            timestamp=str(data.get("timestamp") or datetime.now().isoformat()),
        )


def benchmark_model(model_name: str, cancel_event: Optional[threading.Event] = None,
                    timeout: int = 60) -> BenchmarkResult:
    """Run a short controlled micro-benchmark on one local model."""
    messages = [{"role": "user", "content": BENCHMARK_PROMPT}]
    options = {"num_predict": 32, "temperature": 0.1}
    t_start = time.perf_counter()
    t_first: Optional[float] = None
    token_chunks = 0
    eval_count: Optional[int] = None
    eval_duration: Optional[int] = None

    try:
        for chunk in stream_chat(messages, model=model_name, timeout=timeout, options=options):
            if cancel_event and cancel_event.is_set():
                return BenchmarkResult(model=model_name, status="cancelled", error="Benchmark cancelled")
            if chunk.get("error"):
                return BenchmarkResult(
                    model=model_name,
                    total_latency=max(0.001, round(time.perf_counter() - t_start, 3)),
                    status="error",
                    error=chunk.get("detail") or chunk.get("error"),
                )
            if chunk.get("delta"):
                if t_first is None:
                    t_first = time.perf_counter()
                token_chunks += 1
            if chunk.get("done"):
                eval_count = chunk.get("eval_count")
                eval_duration = chunk.get("eval_duration")
                break
    except Exception as exc:
        return BenchmarkResult(
            model=model_name,
            total_latency=max(0.001, round(time.perf_counter() - t_start, 3)),
            status="error",
            error=str(exc),
        )

    t_end = time.perf_counter()
    total_lat = max(0.001, round(t_end - t_start, 3))
    ttft = max(0.001, round((t_first - t_start), 3)) if t_first is not None else total_lat
    tokens = int(eval_count) if eval_count else token_chunks
    if eval_count and eval_duration and eval_duration > 0:
        tps = round(eval_count / (eval_duration / 1e9), 1)
    elif t_first is not None and (t_end - t_first) > 0:
        tps = round(tokens / (t_end - t_first), 1)
    else:
        tps = 0.0

    return BenchmarkResult(
        model=model_name,
        ttft=ttft,
        tps=tps,
        total_latency=total_lat,
        tokens=tokens,
        status="ok",
    )


class BenchmarkWorker:
    """Asynchronous background worker to benchmark selected models cleanly."""

    def __init__(self, models: List[str], manager: Optional["DiagnosticsManager"] = None,
                 on_progress: Optional[Callable[[int, int, str], None]] = None,
                 on_result: Optional[Callable[[BenchmarkResult], None]] = None,
                 on_finished: Optional[Callable[[List[BenchmarkResult]], None]] = None):
        self.models = models
        self.manager = manager
        self.on_progress = on_progress
        self.on_result = on_result
        self.on_finished = on_finished
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.results: List[BenchmarkResult] = []

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.is_running:
            return
        self._cancel.clear()
        self.results = []
        self._thread = threading.Thread(target=self._run, name="jugnu-bench", daemon=True)
        self._thread.start()

    def cancel(self):
        self._cancel.set()

    def join(self, timeout: Optional[float] = None):
        if self._thread:
            self._thread.join(timeout=timeout)

    def _run(self):
        total = len(self.models)
        for idx, model_name in enumerate(self.models):
            if self._cancel.is_set():
                break
            if self.on_progress:
                self.on_progress(idx + 1, total, model_name)
            res = benchmark_model(model_name, cancel_event=self._cancel)
            self.results.append(res)
            if self.manager and res.status == "ok":
                self.manager.record_benchmark(res)
            if self.on_result:
                self.on_result(res)
        if self.on_finished:
            self.on_finished(list(self.results))


class DiagnosticsManager:
    """Manages local persistence of benchmark history and diagnostic reports."""

    def __init__(self, filepath: str = BENCHMARKS_FILE):
        self.filepath = filepath
        self.history: List[BenchmarkResult] = []
        self.load()

    def load(self):
        self.history.clear()
        if not os.path.exists(self.filepath):
            return
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, list):
                self.history = [BenchmarkResult.from_dict(item) for item in raw if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass

    def save(self):
        abs_path = os.path.abspath(self.filepath)
        parent = os.path.dirname(abs_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = f"{abs_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([r.to_dict() for r in self.history[-50:]], f, indent=2)
        os.replace(tmp, abs_path)

    def record_benchmark(self, result: BenchmarkResult):
        self.history.append(result)
        self.save()


def export_markdown_report(health: HealthReport, resources: SystemResources,
                           benchmarks: List[BenchmarkResult]) -> str:
    """Generate a clean, redacted Markdown diagnostic report (zero user chat data)."""
    lines = [
        "# JUGNU Diagnostic & Benchmark Report",
        f"- **Generated:** {health.checked_at[:19]}",
        f"- **Overall Status:** `{health.status.upper()}`",
        "",
        "## Environment & Runtime",
        f"- **OS / Arch:** {health.platform_info}",
        f"- **Python:** {health.python_version}",
        f"- **Tkinter:** {health.tk_version}" + (f" | **PySide6:** {health.pyside6_version}" if health.pyside6_version else ""),
        f"- **Ollama Reachable:** {'Yes' if health.ollama_reachable else 'No'}"
        + (f" ({redact_sensitive_paths(health.ollama_error)})" if health.ollama_error else ""),
        f"- **Data File Write Access:** " + ", ".join(f"`{k}`={'OK' if v else 'DENIED'}" for k, v in health.write_permissions.items()),
        "",
        "## System Resources",
        f"- **CPU Cores:** {resources.cpu_count}" + (f" ({resources.cpu_percent}% load)" if resources.cpu_percent is not None else ""),
        f"- **RAM:** {resources.ram_available_gb or '?'} GB free / {resources.ram_total_gb or '?'} GB total ({resources.backend})",
        f"- **Disk Free:** {resources.disk_free_gb} GB / {resources.disk_total_gb} GB",
    ]

    if health.installed_models:
        lines.extend([
            "",
            "## Installed Local Models",
            "| Model | Size | Params | Quantization |",
            "| --- | --- | --- | --- |",
        ])
        for m in health.installed_models:
            lines.append(
                f"| `{m['name']}` | {m['size_gb']} GB | {m['parameter_size']} | {m['quantization_level']} |"
            )

    if health.remediation_tips:
        lines.extend(["", "## Remediation Tips"])
        for tip in health.remediation_tips:
            lines.append(f"- {redact_sensitive_paths(tip)}")

    if benchmarks:
        lines.extend([
            "",
            "## Model Latency Benchmarks",
            "| Model | TTFT (s) | Speed (tok/s) | Latency (s) | Tokens | Status |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for b in benchmarks:
            lines.append(
                f"| `{b.model}` | {b.ttft} | {b.tps} | {b.total_latency} | {b.tokens} | {b.status} |"
            )

    return redact_sensitive_paths("\n".join(lines))
