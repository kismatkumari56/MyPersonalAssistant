# JUGNU – Personal AI Assistant 🤖

[![Winter of Code Social 2026](https://img.shields.io/badge/WOCS-2026-blue?style=for-the-badge&logo=github)](https://woc.codesocial.tech)
[![Python](https://img.shields.io/badge/Python-3.9+-yellow?style=for-the-badge&logo=python)](https://python.org)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg?style=for-the-badge)](CONTRIBUTING.md)

**JUGNU (Just an Unusually Genius Neural Utility)** is a personal desktop AI assistant built using Python, PySide6/Qt, Ollama, and Llama 3.2.

JUGNU is designed to provide a simple and friendly AI chat experience while exploring practical AI and Machine Learning applications on the desktop.

---

## ❄️ Winter of Code Social (WOCS) 2026

JUGNU is an official participating project in **Winter of Code Social (WOCS) 2026**! 🎉

- 🌐 **WOCS Website**: [woc.codesocial.tech](https://woc.codesocial.tech)
- 🏆 **Leaderboard**: [woc.codesocial.tech/leaderboard](https://woc.codesocial.tech/leaderboard)
- 📖 **Contributor Guide**: Please read [CONTRIBUTING.md](CONTRIBUTING.md) before submitting pull requests!

### WOCS Difficulty Levels
Contributors can earn points on the leaderboard based on merged PRs tagged with:
- level 1 (2 points) - Beginner-friendly fixes, UI tweaks, doc updates.
- level 2 (5 points) - Feature enhancements, refactoring, new UI options.
- level 3 (11 points) - Advanced features, voice/model integration, major architecture upgrades.

---

## ✨ Features

- 💬 AI-powered chat using local Llama 3.2 via Ollama
- 🎙️ 100% Offline Local Voice Dictation (STT) with push-to-talk (`Ctrl+Space` or `Ctrl+Shift+V`), click-to-dictate, and real-time mic waveform HUD (`stt.py`)
- 🌊 Dynamic audio visualizer with local Voice Activity Detection (VAD), smart audio chunk buffering, silence detection, background noise suppression, and auto-punctuation
- 📤 Comprehensive Multi-Format Conversation Exporter: Export any chat to PDF (`.pdf`), Markdown (`.md`), offline HTML (`.html`) with syntax highlighting, and JSON (`.json`) datasets via modal dialog or `Ctrl+E` (`exporter.py`)
- 🎭 Multi-Persona System Prompt Studio & Custom AI Persona Switcher: Built-in specialized presets (Senior Code Reviewer, Python Architect, Academic Writing Tutor, Socratic Teacher, Debugging Specialist), per-conversation persona binding, temperature & context overrides, and JSON import/export (`personas.py`). Keyboard shortcut: `Ctrl+P`
- 🔒 Local Encrypted Chat Vault & Automated Backup Scheduler: Client-side database encryption (PBKDF2-HMAC-SHA256 authenticated envelope) with master passphrase, session auto-lock timer, automated background backup scheduler (daily/weekly/manual) with retention rotation, one-click integrity verification, vacuum compaction, and restore wizard (`vault.py`). Keyboard shortcut: `Ctrl+L`
- ⚔️ Multi-Model Side-by-Side Arena Comparison Mode: Concurrently dispatch prompts to two local models with dual streaming workers, live inference metrics evaluation (Time-to-First-Token, tokens/sec, latency, token count), error isolation, and one-click winner selection into conversation history (`arena.py`). Keyboard shortcut: `Ctrl+Shift+A`
- 📋 Reusable Prompt Template Library & Variable Substitution Engine: Local starter and custom prompt templates with `{{variable}}` and `{{variable:default}}` placeholders, search/category filtering, auto-generated variable forms, live preview, JSON import/export, and CLI `/prompts` & `/use` commands (`prompt_library.py`, `prompt_dialog.py`). Keyboard shortcut: `Ctrl+T`
- 🛡️ Local PII Redaction & Sensitive Data Guard: 100% offline detection & deterministic reversible masking (`[EMAIL_1]`, `[API_KEY_1]`, etc.) for emails, phone numbers, IPv4 addresses, JWTs, API keys, Bearer tokens, private key headers, secret assignments, and high-entropy tokens across `off`, `warn`, and `redact` modes, with desktop shield toggle and CLI `/privacy <off|warn|redact>` (`pii_guard.py`)
- ⛓️ Multi-Step Prompt Chaining & Local AI Pipeline Builder: Starter and custom multi-step workflows (`workflows.json`) with `{{input}}`, `{{prev_output}}`, and `{{step_N_output}}` variable chaining, optional per-step model/persona overrides, live progress streaming, mid-run cancellation, JSON import/export, and direct chat output insertion (`workflow_runner.py`, `workflow_dialog.py`). Keyboard shortcut: `Ctrl+Shift+W`
- 📌 Smart Code & Answer Snippet Shelf: Pin code blocks or key assistant responses directly from bubbles, auto-detect language, organize with tags & pin-to-top, search/filter by keyword/language/tag, export to Markdown or TXT, and use `/snippets` & `/snippet save` in CLI (`snippet_shelf.py`, `snippet_dialog.py`). Keyboard shortcut: `Ctrl+Shift+S`
- 🩺 Offline Model Health, Latency Benchmark & Resource Profiler HUD: Check Ollama daemon reachability, installed model quantization/context metadata, local runtime versions, and file write permissions with remediation tips, run non-destructive async micro-benchmarks (TTFT, Tokens/sec, Total Latency), inspect CPU/RAM/Disk resources, and export redacted Markdown diagnostic reports (`diagnostics.py`, `diagnostics_dialog.py`). Keyboard shortcut: `Ctrl+Shift+D`
- 🌐 Local HTML & Documentation Reader with Citation Grounding: Parse local `.html` documentation pages or explicit URLs into clean Markdown with boilerplate removal, numbered citation chunks (`[Doc #1]`, `[Doc #2]`, ...), CLI `/read <path|url>` & `/read clear` commands, and desktop `Attach Doc / URL` dialog (`web_reader.py`)
- 🗂️ Workspace Profiles & Project-Scoped Context Switching: Manage named profiles (`workspaces.json`) storing default model, persona, temperature, `num_ctx`, and pinned notes, with header workspace switcher/editor in `desktop_app.py` and `/workspace <name>` in `assistant.py` (`workspace_profiles.py`)
- ± Side-by-Side & Unified Diff Reviewer: Compare original vs AI-suggested edits with Python `difflib` unified diffs, structured line-by-line side-by-side hunks, selective hunk acceptance/rejection, and one-click `Copy Patched Result` (`diff_viewer.py`)
- ⚡ Custom Quick-Action Macro Builder: Reusable one-shot macros (`macros.json`) with configurable hotkeys (`Ctrl+Alt+1`..`3`), persona/model overrides, single-pass `{{clipboard}}` & `{{selection}}` substitution, JSON import/export, and CLI `/macros` & `/macro <name> [text]` commands (`macros.py`)
- 📚 Local Semantic Vector Knowledge Base (RAG): Recursively index `.md`, `.txt`, `.py`, `.json`, and `.csv` files into `rag_index.json` with SHA-256 incremental re-indexing, Ollama `/api/embeddings` (`core.embed_texts`) + automatic BM25/TF-IDF lexical fallback, `[KB #N]` source citations, background desktop indexing worker, and CLI `/kb add|search|clear` commands (`rag_engine.py`)
- 🌳 Non-Linear Conversation Tree Branching & Explorer: Tree-structured message history (`chat_tree.py`) with lossless migration from legacy flat `jugnu_history.json` & encrypted `vault.py` chats, inline `◀ 2/3 ▶` sibling switchers, `Fork` / `Edit & Fork` actions, interactive `Conversation Tree Explorer` dialog, and CLI `/fork`, `/branches`, `/checkout <id>` commands
- 🖼 Offline Multimodal Image & Screenshot Q&A: Validate, resize/compress, and base64-encode `.png`/`.jpg`/`.webp` images or clipboard screenshots (`Ctrl+Shift+I`), route cleanly to installed Ollama vision models (`llava`, `moondream`, etc.) via `core.py`, show preview strip & inline bubble thumbnails in `desktop_app.py`, and use `/image <path|clear>` in `assistant.py` (`vision_ingest.py`)
- 🛠️ Approval-Gated Workspace Tool Loop: Scoped local tools (`read_workspace_file`, `list_directory`, `search_text`, `run_python_snippet`, `system_datetime`) with strict path-traversal blocking, timeouts, output truncation, native + JSON fallback multi-step tool loop (`core.chat_raw`), desktop Approval Gate modal & collapsible trace cards, and CLI `/tools <on|off>` (`tool_sandbox.py`)
- 🧠 Cross-Conversation Long-Term User Memory: Persist structured facts in `memories.json`, block/redact secrets & PII via `pii_guard.py` before saving, deduplicate/update conflicting facts, rank memories by relevance + pin priority + recency, inspect/edit/pin/forget via `Memories` dialog or `/remember`, `/memories`, `/forget <id>` in CLI (`memory_store.py`)
- 🔄 Ollama Offline Retry & Auto-Reconnect: Shows `Connecting…` / `Ollama offline` / `Ready` connection states, displays a `Retry connection` button (and clickable offline status label), prevents duplicate concurrent probes, and auto-rechecks every 20 seconds while offline (`desktop_app.py`)
- 🕸️ Local Personal Note & Concept Graph Builder: Store lightweight concept/entity nodes and directed relationships (`related_to`, `depends_on`, `part_of`) in `knowledge_graph.json` with cycle-safe `get_neighbors()`, `find_path()`, `search_nodes()`, relationship extraction, and CLI `/graph` commands (`knowledge_graph.py`)
- 📋 Smart Clipboard History & Context Quick-Paste: Bounded, deduplicated clipboard history persisted in `clipboard_history.json` with pinning (protected from capacity eviction), keyword & regex search, quick-insert dialog in `desktop_app.py`, and CLI `/clip` commands (`clipboard_history.py`)
- 📝 Persistent chat history
- ➕ New Chat & Clear Current Chat options
- 🌓 Dark and Light Mode support
- 🖋️ Markdown in replies: bold, italic, headings, lists, quotes, inline code and code blocks with a Copy button (`markdown_render.py`)
- 🌐 Interface and AI replies in English or Hinglish (switch with the Language button; add more in `strings.py`)
- 🕒 Current Date and Time support
- 🤖 Custom welcome screen with mascot

## 🛠️ Tech Stack

- **Language**: Python
- **GUI**: PySide6 (Qt for Python), themed with Qt Style Sheets (`light.qss` / `dark.qss`)
- **LLM Engine**: Ollama (Llama 3.2 3B)
- **Networking**: Requests, JSON

## 🗂️ Project Structure

JUGNU has a PySide6/Qt desktop interface and an optional terminal interface that share core application logic:

| File | What it does |
| --- | --- |
| `desktop_app.py` | PySide6/Qt desktop window: chat history, themes, voice controls, and application screens |
| `assistant.py` | Terminal version: greeting, commands, and terminal-specific wording |
| `core.py` | Shared local AI logic: Ollama configuration, clock helpers, calculator, time detection, message construction, and chat requests |
| `jugnu_core.py` | Extended desktop application state and shared logic for history, settings, and local AI behavior |
| `strings.py` | User-facing text in English and Hinglish |
| `markdown_render.py` | Converts Markdown replies into styled chat text |
| `tts.py` | Offline voice output |
| `stt.py` | 100% offline local speech-to-text voice dictation engine with VAD, chunk buffering, and waveform HUD |
| `exporter.py` | Multi-format conversation exporter (PDF, Markdown with frontmatter, HTML with syntax highlighting, JSON) |
| `personas.py` | Multi-persona system prompt studio, specialized presets, custom persona manager, and prompt injector |
| `vault.py` | Local encrypted chat vault, authenticated encryption envelope, session auto-lock, and automated backup scheduler |
| `arena.py` | Multi-model arena comparison mode with dual asynchronous streaming workers and live inference metrics |
| `prompt_library.py` | Reusable prompt template library storage, `{{variable}}` extraction/substitution, and JSON import/export |
| `prompt_dialog.py` | Desktop Prompt Library dialog with category/search filtering, dynamic variable form, and live preview |
| `pii_guard.py` | Local PII & secret detector with deterministic reversible token masking and `off`/`warn`/`redact` guard modes |
| `workflow_runner.py` | Multi-step prompt chaining engine, local `workflows.json` persistence, JSON import/export, and sequential runner |
| `workflow_dialog.py` | Desktop Workflow Pipeline Builder dialog with live per-step status and intermediate output inspection |
| `snippet_shelf.py` | Smart snippet extraction, language detection, tagging, pinning, `snippets.json` storage, and `.md`/`.txt` export |
| `snippet_dialog.py` | Desktop Snippet Shelf dialog with keyword/language/tag filtering, copy, insert, and export |
| `diagnostics.py` | Offline Ollama health check, hardware resource snapshot, async latency micro-benchmark & redacted report builder |
| `diagnostics_dialog.py` | Desktop Diagnostics & Benchmark Profiler HUD (`Ctrl+Shift+D`) |
| `web_reader.py` | Local HTML & URL documentation reader, boilerplate stripper, Markdown converter, and `[Doc #N]` citation chunker |
| `workspace_profiles.py` | Named workspace profile manager persisted in `workspaces.json` (`default_model`, `persona_id`, `temperature`, `num_ctx`, `pinned_notes`) |
| `diff_viewer.py` | Side-by-side and unified diff computation (`difflib`), selective hunk accept/reject, and patched output builder |
| `scheduler.py` | Cron evaluator, persistent `TaskStore`, background daemon, and per-job pause/resume/snooze & upcoming timeline APIs |
| `automation_dialog.py` | PySide6 Automation Studio with schedule builder and upcoming runs/reminder timeline view |
| `macros.py` | Reusable quick-action macro builder persisted in `macros.json` with `{{clipboard}}`/`{{selection}}` substitution and JSON import/export |
| `rag_engine.py` | Offline multi-document RAG Knowledge Base persisted in `rag_index.json` with content-hash incremental indexing, hybrid semantic + BM25 retrieval, and `[KB #N]` citations |
| `chat_tree.py` | Non-linear conversation tree engine with lossless flat-chat migration, message forking, edit-and-fork, and sibling branch navigation |
| `vision_ingest.py` | Multimodal image/clipboard validation, optional Pillow resize/compression with stdlib header fallback, base64 encoding, and vision model routing |
| `tool_sandbox.py` | Workspace-confined tools, path-traversal guard, timeout/output truncation, approval gate, and multi-step tool-calling loop |
| `memory_store.py` | Long-term user memory persistence (`memories.json`), PIIGuard filtering, conflict deduplication, and relevance/pin/recency recall |
| `knowledge_graph.py` | Local concept & note graph persisted in `knowledge_graph.json` with cycle-safe `get_neighbors()`, `find_path()`, and `search_nodes()` |
| `clipboard_history.py` | Bounded deduplicated local clipboard history (`clipboard_history.json`) with pinning and keyword/regex search |
| `history_lock.py` | Prevents concurrent desktop sessions from using the same chat history |
| `light.qss` / `dark.qss` | PySide6/Qt themes for light and dark modes |
| `tests/` | Automated pytest coverage for core logic, Qt UI, voice, export, personas, vault, arena, history, and other features |

If something must behave the same in the desktop and terminal interfaces, it belongs in shared core modules such as `core.py`. Interface wording and layout stay in the file that presents them.

## ⚙️ Setup Instructions

### 1. Install Python
Ensure Python 3.9+ is installed on your system.

### 2. Install Ollama
Download and install Ollama from [ollama.com](https://ollama.com/).

### 3. Download the AI Model
Open your terminal and run:
```bash
ollama pull llama3.2:3b
```

### 4. Install Dependencies

This installs the PySide6/Qt GUI and the other runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

### 5. Run JUGNU
```bash
python desktop_app.py
```

Prefer the terminal? Run `python assistant.py` instead.

---

## 🤝 Contributing

We welcome contributions of all levels!

Check out our [Open Issues](https://github.com/kismatkumari56/MyPersonalAssistant/issues) to find something you'd like to work on, and review [CONTRIBUTING.md](CONTRIBUTING.md) for full instructions and our AI policy.

---

## 🧪 Running Tests

JUGNU uses `pytest` for automated testing.

### 1. Install development dependencies

```bash
pip install -r requirements-dev.txt
```

### 2. Run all tests

```bash
python -m pytest -v
```

### 3. Run a specific test file

```bash
python -m pytest tests/test_calculator.py -v
```

```bash
python -m pytest tests/test_time_question.py -v
```

The test suite covers calculator operations, error handling, unsupported expressions, time/date question detection, the shared core (`core.py`: building messages, talking to Ollama, and reporting errors), the PySide6 app core (`jugnu_core.py`), and desktop UI workflows. Other tests cover voice, export, personas, the encrypted vault, arena mode and additional features. `test_calculator.py` and `test_time_question.py` are examples of focused test files; `test_qt_app.py` covers the Qt application.

**Note:** Running the tests does not require starting the Ollama server. Qt window tests use `pytest-qt` and can run offscreen, so no visible window should open. Core application logic is also covered separately through `core.py` and `jugnu_core.py`.

## ⌨️ Keyboard Shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+K` | Open Command Palette |
| `Ctrl+Enter` | Send message |
| `Escape` | Close active modal / cancel |
| `F1` / `Ctrl+/` | Open Shortcuts Help dialog |
| `Ctrl+N` | New chat |
| `Ctrl+F` | Focus search |
| `Ctrl+D` | Toggle dark / light theme |
| `Ctrl+L` | Toggle language |
| `Ctrl+M` | Open Memory dialog |
| `Ctrl+H` | Toggle performance HUD |
| `Ctrl+Up` / `Ctrl+Down` | Previous / next chat |
| `Ctrl+,` | Voice settings |
| `Ctrl+Shift+A` | Automation / Scheduler dialog |
| `Ctrl+Shift+T` | Time Capsule dialog |
| `Ctrl+Shift+E` | Extensions dialog |
| `Ctrl+Shift+K` | Knowledge Base dialog |
| `Ctrl+Shift+S` | Toggle voice |

## 👩‍💻 Project Admin

**Kismat Kumari** ([@kismatkumari56](https://github.com/kismatkumari56))

Built with curiosity 💜