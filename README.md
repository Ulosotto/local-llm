# Local LLM Starter

A small Windows-friendly command-line client for experimenting with local models and testing small tasks through [Ollama](https://ollama.com/). It deliberately has no Python dependencies: Ollama handles model downloads, quantization, GPU offload, and serving; this project provides a transparent, hackable text interface.

## Why this shape

- **Fast swapping:** use any Ollama-compatible model by name.
- **Low operational overhead:** one local server, one model cache, one HTTP API.
- **Easy to grow:** the CLI code is a clean seam for a later desktop UI, RAG, tools, or evaluation harness.

## Recommended starting models for this PC

Your RTX 3080 (10 GB VRAM) and 32 GB system memory are best matched by quantized 7B–9B models.

| Use | Start with | Then try |
|---|---|---|
| General work and chat | `qwen3:8b` | `gemma3:4b`, `llama3.1:8b` |
| Coding | `qwen2.5-coder:7b` | `qwen3:8b` |
| Fast, small tasks | `gemma3:4b` | `phi4-mini` |

Avoid treating model sizes as an intelligence score. For routine business work, test a few representative prompts against two or three models and keep the one that is most reliable at your actual tasks.

## Quick start

1. Install Ollama in PowerShell:

   ```powershell
   irm https://ollama.com/install.ps1 | iex
   ```

   Alternatively, download the Windows installer from <https://ollama.com/download>.

2. Download a first model:

   ```powershell
   ollama pull qwen3:8b
   ```

3. Run the chat client:

   ```powershell
   py -m local_llm chat --model qwen3:8b
   ```

Useful commands:

```powershell
py -m local_llm models
py -m local_llm status
py -m local_llm pull gemma3:4b
py -m local_llm chat --model qwen3:8b --system "You are a concise business analyst."
```

Inside chat, use `/help`, `/model NAME`, `/system TEXT`, `/clear`, or `/exit`.

## Make an `.exe`

When the CLI feels right, package it without changing the app:

```powershell
py -m pip install pyinstaller
py -m PyInstaller --onefile --name local-llm local_llm.py
```

The executable will be at `dist/local-llm.exe`. Ollama must still be installed and running, since it hosts the model.

## Local News Desk

`news_desk.py` is a personal Windows news app: it combines Hacker News with AI-news feeds, retains a rolling 31-day local history, and opens articles in your normal browser.

```powershell
py news_desk.py
```

The default Tech & AI section includes Reuters AI, TechCrunch AI, Ars Technica, The Verge AI, and Hacker News. To add or replace feeds, open the folder shown by the **Open settings** button and edit `sources.json`; each RSS source needs a `name`, `section`, `type` (`rss`), and RSS `url`.

In **Daily News**, article titles open their original source. RSS-provided author names appear when available. The **Write 3-sentence notes** button uses the configured local model to expand the latest 25 source snippets into cached, three-sentence reading notes.

The **Briefings** tab has on-demand buttons for exact rolling **24-hour** and **7-day** windows. It renders the model's headings, lists, bold text, and inline code as readable rich text. The app asks your configured local Ollama model (default: `qwen3:8b`) to summarize only the collected source records. The app calculates the time window and retains source links; the model is instructed not to invent facts. Change the model in `settings.json`.

Double-click `launch_news_desk.pyw` to run the app without a visible console. A Windows Desktop shortcut can point to this launcher.

### Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+R` | Refresh sources |
| `Ctrl+1` / `Ctrl+2` | Switch to Briefings / Daily News |
| `Ctrl+D` | Generate a 24-hour briefing |
| `Ctrl+Shift+D` | Generate a 7-day briefing |
| `Ctrl+F` | Search Daily News |
| `F1` | Show the shortcuts guide |

## Operating the system

- `ollama ps` shows loaded models and whether the GPU is used.
- `ollama list` shows installed weights; `ollama rm MODEL` removes one.
- Keep at least 60–100 GB free on your fast drive for comfortable model rotation.
- Watch prompt/context size: long documents consume RAM/VRAM and slow every model.
- Start with temperature `0.2` for factual business tasks, around `0.7` for brainstorming.

## Next build steps

1. Create a small prompt/evaluation set from real, non-sensitive tasks.
2. Log model, prompt, response time, and a simple pass/fail score.
3. Add a local document index only when a chat-only workflow is solid.
4. Add a desktop UI (for example, a small Tkinter or Tauri shell) after the CLI interaction design has settled.
