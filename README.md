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
| `history_lock.py` | Stops two windows from using the same chat history |
| `tests/` | Automated tests (`test_core.py`, `test_stt.py`, `test_exporter.py`, `test_personas.py`, `test_vault.py`, `test_arena.py`, `test_prompt_library.py`, `test_pii_guard.py`, `test_workflow_runner.py`, `test_snippet_shelf.py`, `test_diagnostics.py`) |
| `history_lock.py` | Stops two windows from using the same chat history |
| `tests/` | Automated tests (`test_core.py`, `test_stt.py`, `test_exporter.py`, `test_personas.py`, `test_vault.py`, `test_arena.py`, `test_prompt_library.py`, `test_pii_guard.py`, `test_workflow_runner.py`, `test_snippet_shelf.py`) |
| `history_lock.py` | Stops two windows from using the same chat history |
| `tests/` | Automated tests (`test_core.py`, `test_stt.py`, `test_exporter.py`, `test_personas.py`, `test_vault.py`, `test_arena.py`, `test_prompt_library.py`, `test_pii_guard.py`, `test_workflow_runner.py`) |
| `history_lock.py` | Stops two windows from using the same chat history |
| `tests/` | Automated tests (`test_core.py`, `test_stt.py`, `test_exporter.py`, `test_personas.py`, `test_vault.py`, `test_arena.py`, `test_prompt_library.py`, `test_pii_guard.py`) |
| `history_lock.py` | Stops two windows from using the same chat history |
| `tests/` | Automated tests (`test_core.py`, `test_stt.py`, `test_exporter.py`, `test_personas.py`, `test_vault.py`, `test_arena.py`, `test_prompt_library.py`) |
| `history_lock.py` | Stops two windows from using the same chat history |
| `tests/` | Automated tests (`test_core.py` covers core, `test_stt.py` covers voice dictation, `test_exporter.py` covers export, `test_personas.py` covers personas, `test_vault.py` covers encrypted vault, `test_arena.py` covers arena comparison) |

If something must behave the same in the window and in the terminal, it belongs in `core.py`. Wording and layout stay in the file that shows them.
| `stt.py` | Offline speech-to-text, push-to-talk controls, and real-time waveform display |
| `exporter.py` | Exports conversations to PDF, Markdown, HTML, and JSON |
| `personas.py` | Persona presets, persona management, and system-prompt injection |
| `vault.py` | Encrypted chat vault, session auto-lock, backups, integrity checks, and restore |
| `arena.py` | Side-by-side model comparison with concurrent workers and inference metrics |
| `history_lock.py` | Prevents concurrent desktop sessions from using the same chat history |
| `light.qss` / `dark.qss` | PySide6/Qt themes for light and dark modes |
| `tests/` | Automated pytest coverage for core logic, Qt UI, voice, export, personas, vault, arena, history, and other features |
| `jugnu_core.py` | Extended desktop application state and shared logic for history, settings, and local AI behavior |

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

## 👩‍💻 Project Admin

**Kismat Kumari** ([@kismatkumari56](https://github.com/kismatkumari56))

Built with curiosity 💜