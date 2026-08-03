# News Desk build — 2026-08-03

Archived implementation record for the editorial redesign, resilient source retrieval, structured briefings, and factual local news chat.

## Source cache

- Added a persistent per-source cache at `%USERPROFILE%\.local-news-desk\source_cache.json`.
- Successful refreshes store normalized article records for Hacker News and every configured RSS source.
- When a source is unavailable, the app falls back to its cached articles and labels the refresh warning accordingly.
- Documented cache behavior in `README.md`.

## Briefing prompt iteration

- Extracted briefing prompt construction into a testable `build_briefing_prompt()` function.
- Replaced the long prohibition-heavy prompt with a compact positive output contract and exact Markdown shape example.
- Disabled Qwen thinking mode for briefing formatting requests.
- Added a briefing Markdown contract validator for headings and flat bullet lines.
- Replaced model-authored Markdown with Ollama JSON-schema output and deterministic Python Markdown rendering after repeated prompt-only failures.
- Replaced long URLs in model output with compact article IDs; Python now restores trusted source names, titles, and links.
- Limited and source-balanced briefing inputs to fit Qwen's context window.
- Constrained article IDs dynamically so structured output can reference only supplied records.
- Verified two 24-hour and one 7-day generation: all three passed the format validator in roughly six seconds each.

## Editorial UI and themes

- Reworked the app around a warm, newspaper-inspired light palette with restrained borders and non-blue accent colors.
- Added a coordinated dark palette and a compact moon/sun theme switch beside Settings.
- Matched the native Windows 11 title bar, caption text, and outer border to the active light or dark theme through the DWM API.
- Applied the title-bar palette after the native window is mapped so the saved theme is visible immediately at startup, not only after toggling themes.
- Persisted the selected light or dark theme in the app settings file.
- Restyled tabs so the selected tab has a subtle paper-colored outline while unselected tabs remain visually plain; tab sizes stay consistent.
- Constrained the briefing reader to a centered 760-pixel column and the daily feed to a centered 880-pixel column for more comfortable line lengths.
- Introduced Georgia editorial headings and article text while retaining Segoe UI for controls and metadata.
- Replaced boxed daily-news cards with quieter article rows and separators, and shortened the briefing and note-generation button labels.

## Factual news chat

- Added an **Ask the News Desk** tab with the same centered editorial layout and light/dark theme support.
- Added selectable exact 24-hour, 7-day, and 31-day retrieval windows plus suggested starter questions.
- Added local keyword relevance ranking so Qwen receives a focused set of article records instead of the entire archive.
- Added JSON-schema-constrained chat answers with deterministic, clickable citations restored from trusted article URLs.
- Added exact matching-article counts, source counts, answer timestamps, and explicit limitations for thin RSS evidence.
- Added on-demand refresh before questions containing “latest,” “fetch,” or “refresh.”
- Added `/refresh`, `/brief 24h`, and `/brief 7d` chat commands, plus natural-language daily or weekly briefing generation.
- Added saved briefing history in `%USERPROFILE%\.local-news-desk\briefing_history.json`; chat can use matching briefs as derived context while citing original articles as evidence.
- Added a first comparison path for questions contrasting the most recent seven days with the previous seven days.
- Added `Ctrl+3` for the chat tab and documented the chat workflow in `README.md`.
- Verified the chat JSON contract against local `qwen3:8b`: the model returned a concise evidence-bounded answer, valid trusted article IDs, and an explicit caveat in about five seconds.
