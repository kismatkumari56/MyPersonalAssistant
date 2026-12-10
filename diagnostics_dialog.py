"""Desktop GUI dialog for Offline Model Health, Latency Benchmark & Resource Profiler."""
from __future__ import annotations

import queue
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Callable, List, Optional

from core import list_local_models
from diagnostics import (
    BenchmarkResult,
    BenchmarkWorker,
    DiagnosticsManager,
    HealthReport,
    SystemResources,
    export_markdown_report,
    get_system_resources,
    run_health_check,
)


class DiagnosticsDialog(tk.Toplevel):
    """Modal Diagnostics & Model Benchmark Profiler window."""

    def __init__(self, parent, manager: DiagnosticsManager, colors: dict,
                 t_fn: Callable[..., str], button_cls=tk.Button):
        super().__init__(parent)
        self.manager = manager
        self.colors = colors
        self.t = t_fn
        self.Button = button_cls

        self.health: Optional[HealthReport] = None
        self.resources: Optional[SystemResources] = None
        self.worker: Optional[BenchmarkWorker] = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._poll_id = None

        self.title("🩺 " + self.t("diag_title"))
        self.geometry("920x660")
        self.minsize(760, 520)
        self.transient(parent)
        self.grab_set()
        self.configure(bg=colors["panel"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self.do_health_check()
        self._refresh_benchmarks()
        self.poll_ui_queue()

    def _build_ui(self):
        c = self.colors

        hdr = tk.Frame(self, bg=c["panel"])
        hdr.pack(fill="x", padx=16, pady=(10, 6))
        tk.Label(hdr, text="🩺  " + self.t("diag_title"),
                 font=("Segoe UI", 13, "bold"), bg=c["panel"], fg=c["text"]).pack(anchor="w")
        tk.Label(hdr, text=self.t("diag_subtitle"),
                 font=("Segoe UI", 9), bg=c["panel"], fg=c["muted"]).pack(anchor="w")

        # Action toolbar
        bar = tk.Frame(self, bg=c["panel"])
        bar.pack(fill="x", padx=16, pady=(0, 8))

        self.btn_health = self.Button(bar, text=self.t("diag_run_health_btn"), command=self.do_health_check,
                                      bg=c["accent"], fg="white", relief="flat", padx=10, pady=5, cursor="hand2")
        self.btn_health.pack(side="left", padx=(0, 6))

        self.btn_bench = self.Button(bar, text=self.t("diag_benchmark_btn"), command=self.do_benchmark,
                                     bg=c["accent"], fg="white", relief="flat", padx=10, pady=5, cursor="hand2")
        self.btn_bench.pack(side="left", padx=(0, 6))

        self.btn_stop = self.Button(bar, text=self.t("diag_stop_btn"), command=self.do_stop, state="disabled",
                                    bg=c["danger"], fg=c["accent2"], relief="flat", padx=8, pady=5, cursor="hand2")
        self.btn_stop.pack(side="left", padx=(0, 8))

        self.progress_lbl = tk.Label(bar, text="", bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8))
        self.progress_lbl.pack(side="left")

        self.btn_export = self.Button(bar, text=self.t("diag_export_report_btn"), command=self.do_export_report,
                                      bg=c["sidebar"], fg=c["text"], relief="flat", padx=8, pady=5, cursor="hand2")
        self.btn_export.pack(side="right")
        self.btn_copy = self.Button(bar, text=self.t("diag_copy_report_btn"), command=self.do_copy_report,
                                    bg=c["sidebar"], fg=c["text"], relief="flat", padx=8, pady=5, cursor="hand2")
        self.btn_copy.pack(side="right", padx=(0, 6))

        # Health & Resources pane
        tk.Label(self, text=self.t("diag_status_label"), bg=c["panel"], fg=c["text"],
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", padx=16)
        self.health_text = tk.Text(self, height=11, wrap="word", font=("Consolas", 9),
                                   bg=c["entry"], fg=c["text"], relief="flat",
                                   highlightthickness=1, highlightbackground=c["border"], state="disabled")
        self.health_text.pack(fill="x", padx=16, pady=(2, 8))

        # Benchmark table / results
        tk.Label(self, text=self.t("diag_benchmarks_label"), bg=c["panel"], fg=c["text"],
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", padx=16)
        self.bench_text = tk.Text(self, height=10, wrap="none", font=("Consolas", 9),
                                  bg=c["sidebar"], fg=c["text"], relief="flat",
                                  highlightthickness=1, highlightbackground=c["border"], state="disabled")
        self.bench_text.pack(fill="both", expand=True, padx=16, pady=(2, 8))

        bottom = tk.Frame(self, bg=c["panel"])
        bottom.pack(fill="x", padx=16, pady=(0, 10))
        self.Button(bottom, text=self.t("persona_close_btn"), command=self._on_close,
                    bg=c["border"], fg=c["text"], relief="flat", padx=12, pady=5, cursor="hand2").pack(side="right")

    def do_health_check(self):
        self.health = run_health_check()
        self.resources = get_system_resources()
        h, r = self.health, self.resources

        lines = [
            f"Status: {h.status.upper()} | Ollama Reachable: {'YES' if h.ollama_reachable else 'NO'}",
            f"OS: {h.platform_info} | Python: {h.python_version} | Tk: {h.tk_version}"
            + (f" | PySide6: {h.pyside6_version}" if h.pyside6_version else ""),
            f"CPU: {r.cpu_count} cores" + (f" ({r.cpu_percent}% load)" if r.cpu_percent is not None else "")
            + f" | RAM: {r.ram_available_gb or '?'} / {r.ram_total_gb or '?'} GB ({r.backend})"
            + f" | Disk Free: {r.disk_free_gb} / {r.disk_total_gb} GB",
            "Write Access: " + ", ".join(f"{k}={'OK' if v else 'DENIED'}" for k, v in h.write_permissions.items()),
        ]
        if h.installed_models:
            lines.append("Installed Models: " + ", ".join(
                f"{m['name']} ({m['size_gb']}GB, {m['quantization_level']})"
                for m in h.installed_models
            ))
        if h.remediation_tips:
            lines.append("Remediation Tips:")
            for tip in h.remediation_tips:
                lines.append(f"  * {tip}")

        self.health_text.configure(state="normal")
        self.health_text.delete("1.0", "end")
        self.health_text.insert("1.0", "\n".join(lines))
        self.health_text.configure(state="disabled")

    def _refresh_benchmarks(self):
        rows = self.manager.history[-15:][::-1]
        lines = [f"{'Model':<24} {'TTFT(s)':>8} {'Speed(tok/s)':>13} {'Latency(s)':>11} {'Tokens':>7}  {'Status'}"]
        lines.append("-" * 78)
        for b in rows:
            lines.append(
                f"{b.model[:24]:<24} {b.ttft:>8.3f} {b.tps:>13.1f} {b.total_latency:>11.3f} {b.tokens:>7}  {b.status}"
                + (f" ({b.error})" if b.error else "")
            )
        self.bench_text.configure(state="normal")
        self.bench_text.delete("1.0", "end")
        self.bench_text.insert("1.0", "\n".join(lines))
        self.bench_text.configure(state="disabled")

    def do_benchmark(self):
        models = [m["name"] for m in self.health.installed_models] if (self.health and self.health.installed_models) else list_local_models()
        self.btn_bench.configure(state="disabled")
        self.btn_stop.configure(state="normal")

        def on_progress(idx: int, total: int, model: str):
            self._ui_queue.put(lambda: self.progress_lbl.configure(
                text=self.t("diag_bench_progress", idx=idx, total=total, model=model)
            ))

        def on_result(res: BenchmarkResult):
            if res.status != "ok" and res.status != "cancelled":
                # Record failed attempt in UI display cleanly
                self.manager.history.append(res)
            self._ui_queue.put(self._refresh_benchmarks)

        def on_finished(_results: List[BenchmarkResult]):
            def done():
                self.btn_bench.configure(state="normal")
                self.btn_stop.configure(state="disabled")
                self.progress_lbl.configure(text="")
                self._refresh_benchmarks()
            self._ui_queue.put(done)

        self.worker = BenchmarkWorker(
            models=models,
            manager=self.manager,
            on_progress=on_progress,
            on_result=on_result,
            on_finished=on_finished,
        )
        self.worker.start()

    def do_stop(self):
        if self.worker:
            self.worker.cancel()

    def build_report_markdown(self) -> str:
        if not self.health or not self.resources:
            self.do_health_check()
        return export_markdown_report(self.health, self.resources, self.manager.history[-20:])

    def do_copy_report(self):
        report = self.build_report_markdown()
        try:
            self.clipboard_clear()
            self.clipboard_append(report)
            self.update()
            messagebox.showinfo(self.t("diag_title"), self.t("diag_report_copied"), parent=self)
        except tk.TclError:
            pass

    def do_export_report(self):
        path = filedialog.asksaveasfilename(
            parent=self, title=self.t("diag_export_report_btn"),
            initialfile="jugnu_diagnostics_report.md", defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("Text", "*.txt")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.build_report_markdown())
        messagebox.showinfo(self.t("diag_title"), self.t("diag_report_exported", path=path), parent=self)

    def poll_ui_queue(self):
        if not self.winfo_exists():
            return
        while not self._ui_queue.empty():
            try:
                fn = self._ui_queue.get_nowait()
                fn()
            except queue.Empty:
                break
            except Exception:
                pass
        try:
            self._poll_id = self.after(30, self.poll_ui_queue)
        except Exception:
            pass

    def _on_close(self):
        if self._poll_id:
            try:
                self.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        if self.worker and self.worker.is_running:
            self.worker.cancel()
        self.destroy()
