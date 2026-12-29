# Local News Desk

Local News Desk is a Windows desktop app for following technology news and checking the sources behind AI summaries. It collects RSS and Hacker News stories, prepares daily or weekly briefings, and answers questions about recent coverage.

I built it to explore a practical question. How quickly can I check whether an AI answer is supported by the articles it cites? Python selects records from a local archive and supplies the links. A local model running through [Ollama](https://ollama.com/) writes the answer and chooses which records to cite.

[Set up on Windows](#windows-quick-start) or run `py news_desk.py` from the repository folder if you're ready to go.

**Try tracing one answer**

> **First time using Ask the News Desk?** Chat searches only the stories the app has collected. Choosing **7 days** or **31 days** won’t download past coverage. The archive builds up across sessions, so it’s normal to see no matches for earlier periods.

1. Wait for the first refresh to finish. In **Tech & AI · Daily News**, pick a company or product name from a headline.
2. Open **Ask the News Desk** and set **Search window** to **24 hours**. For example, if a headline mentions Python, enter “What news is there about Python?” and select **Ask**. Use the name you found in step 1.
3. Under **Sources**, click a title to open the story in your browser. Pick one claim in the answer and check the wording and date against the original.

![Local News Desk showing a 24-hour briefing with source links beside each summary and a Worth reading list](assets/news-desk-briefing.png)

## Windows quick start

Install [Python for Windows](https://www.python.org/downloads/windows/) with the `py` command and Tcl/Tk support. The desktop app uses the Python standard library, including Tkinter. For chat, reading notes and briefings, install and start [Ollama](https://ollama.com/download). The default model is Qwen3 8B (`qwen3:8b`). Memory and storage needs depend on the model.

**Get the project.** With Git installed, open PowerShell and run

```powershell
git clone https://github.com/Ulosotto/local-llm.git
cd local-llm
```

Without Git, [download the ZIP](https://github.com/Ulosotto/local-llm/archive/refs/heads/main.zip), extract it and open PowerShell in the folder containing `news_desk.py`.

**Check the setup and launch.** Close the Tkinter test window before continuing. Skip the `pull` command if `ollama list` already shows `qwen3:8b`.

```powershell
py -m tkinter
ollama list
ollama pull qwen3:8b
py news_desk.py
```

For later launches, double-click [launch_news_desk.pyw](launch_news_desk.pyw) to run without a console. You can create a Windows shortcut to that file if you like.

The app opens on **Briefings**, loads saved articles and refreshes sources automatically. Wait for the article count at the bottom. Use **Refresh** to check again.

- In **Briefings**, choose **24-hour brief** or **7-day brief**. Click a source beside a bullet or a title under **Worth reading** to inspect the story.
- In **Tech & AI · Daily News**, click a headline to read it. **Write notes** asks the model for three-sentence notes on up to 25 of the newest matching stories without notes.
- In **Ask the News Desk**, choose **24 hours**, **7 days** or **31 days**. Time phrases can override the selection. “Latest” refreshes the feeds and selects 24 hours. Use `/refresh`, `/brief 24h` or `/brief 7d` for direct actions.

### Troubleshooting

| Problem | What to try |
| --- | --- |
| No Tkinter test window | Repair or modify the Python installation to include Tcl/Tk and rerun `py -m tkinter`. |
| Ollama unavailable | Start Ollama and run `py -m local_llm status` to check the local server. |
| Model missing | Compare `ollama list` with `ollama_model` in `settings.json`. Run `ollama pull qwen3:8b` for the default. |
| Feed offline | Check the refresh warning for cached results. Check the connection and feed URL, then select **Refresh**. |
| No matches | Check **Daily News** for stories, try a word from a headline and widen the window. Remove time phrases from the question. |

## How an answer gets its sources

The app uses retrieval-augmented generation (RAG). It searches the archive first, then gives the model a small set of records to answer from.

1. **Collect.** Python fetches Hacker News and configured RSS feeds. Each successful fetch updates that source’s cache. If a fetch fails, the app warns you and uses cached records when available.
2. **Rank.** Chat filters by time, using when the app first saw a story and falling back to publication time. Each distinct search term can earn **5 points** in the title, **3** in the source, author or section, and **2** in the description or reading note. A term in both title and description earns 7. These weights rank matches, not credibility. Chat takes up to 14 records. A question containing “compare” and “last week” or “previous week” takes up to seven from each of the last two seven-day periods.
3. **Build context.** Python labels records with IDs such as `A01`. It includes a generated reading note when available, otherwise the feed description. It can also include up to two saved briefings and six recent conversation entries. Briefings are generated context. If the search finds nothing, the app tries archived stories linked from those briefings, then citations from an earlier answer. **These fallbacks can reach outside the selected window.** If no records remain, the app reports missing evidence without calling the model.
4. **Generate.** Ollama returns JSON with `answer`, `article_ids` and `caveat`. The response schema restricts citation IDs to the records supplied for that question.
5. **Check.** Python ignores unknown and repeated IDs, then turns the remaining records into clickable titles using their saved URLs. The app controls where a citation leads. You still need to judge the source’s quality, whether it supports the claim and whether the answer is accurate.

Keyword scoring is easy to inspect in a small JSON archive, but it can miss synonyms. The app collects feed records and links without fetching full articles. A snippet can omit essential context, and a Hacker News description may contain only points and comment counts.

**Briefings follow a separate path.** The window runs back 24 hours or seven days from the button press, based on when stories reached the desk. Python takes turns selecting stories from each source, up to 24 for a daily brief or 36 for a weekly one. The model receives headlines and feed descriptions and returns sections, bullets and article IDs. Python renders the links and saves the briefing.

## Data, settings and privacy

**Settings** opens `%USERPROFILE%\.local-news-desk`. To switch desktop models, close the app, set `ollama_model` in `settings.json` to a name from `ollama list`, then restart.

| File | Contents |
| --- | --- |
| `sources.json` | RSS sources. Add an entry with `name`, `section`, `"type": "rss"` and `url`. Hacker News is fetched separately. |
| `settings.json` | Model name and light or dark theme. |
| `article_history.json` | Feed records, snippets, links and generated notes. Refresh trims this archive to a rolling 31 days. A new installation may have much less history. |
| `source_cache.json` | Last successful results per source, kept separately from the rolling archive. |
| `briefing_history.json` | Up to 30 saved briefings, including their generation times, windows and links. |

By default, the app sends prompts to the local Qwen3 8B model through Ollama at `127.0.0.1:11434`. Feed refreshes, model downloads and opening external stories use the network. Check how any other model you configure handles prompts.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+R` | Refresh sources |
| `Ctrl+1` / `Ctrl+2` / `Ctrl+3` | Open Briefings / Daily News / Ask the News Desk |
| `Ctrl+D` / `Ctrl+Shift+D` | Generate a 24-hour / 7-day briefing |
| `Ctrl+F` | Switch to Daily News for search |
| `F1` | Show shortcuts |

## Developer notes and command-line client

Start with [the desktop app](news_desk.py). Follow [keyword ranking and prompt construction](news_desk.py#L404-L522), [chat selection and citation handling](news_desk.py#L813-L882), [clickable sources](news_desk.py#L740-L762) and [briefing generation](news_desk.py#L1037-L1073). The [build history](docs/change-history/2026-08-03-news-desk-build.md) records earlier design decisions.

The [separate CLI](local_llm.py) chats directly with Ollama without searching the news archive. From the repository folder, start a session with

```powershell
py -m local_llm chat --model qwen3:8b
```

Use `/help`, `/model NAME`, `/system TEXT`, `/clear` or `/exit`. The model switch applies only to the CLI session. Other examples include

```powershell
py -m local_llm models
py -m local_llm status
py -m local_llm pull gemma3:4b
py -m local_llm chat --model qwen3:8b --system "You are a concise business analyst."
```

### Package the CLI for Windows

```powershell
py -m pip install pyinstaller
py -m PyInstaller --onefile --name local-llm local_llm.py
```

This builds the command-line client at `dist/local-llm.exe`. It still requires a running Ollama server and a downloaded model.
