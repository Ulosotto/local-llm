"""Personal desktop news desk with local, on-demand Ollama briefings."""

from __future__ import annotations

import json
import re
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from tkinter import font as tkfont
from tkinter import messagebox, ttk


APP_DIR = Path.home() / ".local-news-desk"
HISTORY_FILE = APP_DIR / "article_history.json"
SOURCES_FILE = APP_DIR / "sources.json"
SETTINGS_FILE = APP_DIR / "settings.json"
HN_API = "https://hacker-news.firebaseio.com/v0"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"

DEFAULT_SOURCES = [
    {"name": "Reuters AI", "section": "Tech & AI", "type": "rss", "url": "https://news.google.com/rss/search?q=site%3Areuters.com%2Ftechnology+artificial+intelligence&hl=en-US&gl=US&ceid=US%3Aen"},
    {"name": "TechCrunch AI", "section": "Tech & AI", "type": "rss", "url": "https://techcrunch.com/category/artificial-intelligence/feed/"},
    {"name": "Ars Technica", "section": "Tech & AI", "type": "rss", "url": "https://feeds.arstechnica.com/arstechnica/technology-lab"},
    {"name": "The Verge AI", "section": "Tech & AI", "type": "rss", "url": "https://news.google.com/rss/search?q=site%3Atheverge.com%2Fai-artificial-intelligence&hl=en-US&gl=US&ceid=US%3Aen"},
]
DEFAULT_SETTINGS = {"ollama_model": "qwen3:8b"}


@dataclass
class Article:
    source: str
    section: str
    title: str
    description: str
    url: str
    published: str = ""
    discovered_at: str = ""
    score: int = 0
    comments: int = 0


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def display_time(value: str) -> str:
    try:
        local = datetime.fromisoformat(value).astimezone()
        return f"{local.day}.{local.month}. {local:%H:%M}"
    except ValueError:
        return value or "Just now"


def fetch_json(url: str) -> object:
    with urllib.request.urlopen(url, timeout=25) as response:
        return json.load(response)


def fetch_text(url: str) -> str:
    with urllib.request.urlopen(url, timeout=25) as response:
        return response.read().decode("utf-8", errors="replace")


def clean_html(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", " ", text or ""))).strip()


def load_json(path: Path, fallback: object) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def load_sources() -> list[dict]:
    APP_DIR.mkdir(exist_ok=True)
    if not SOURCES_FILE.exists():
        SOURCES_FILE.write_text(json.dumps(DEFAULT_SOURCES, indent=2), encoding="utf-8")
    sources = load_json(SOURCES_FILE, DEFAULT_SOURCES)
    if not isinstance(sources, list):
        return DEFAULT_SOURCES
    known_names = {source.get("name") for source in sources if isinstance(source, dict)}
    changed = False
    for source in sources:
        if isinstance(source, dict) and "section" not in source:
            source["section"] = "Tech & AI"
            changed = True
        if isinstance(source, dict) and source.get("name") == "The Verge AI" and source.get("url") == "https://www.theverge.com/ai-artificial-intelligence/rss/index.xml":
            source["url"] = DEFAULT_SOURCES[-1]["url"]
            changed = True
    for source in DEFAULT_SOURCES:
        if source["name"] not in known_names:
            sources.append(source)
            changed = True
    if changed:
        SOURCES_FILE.write_text(json.dumps(sources, indent=2), encoding="utf-8")
    return sources


def load_settings() -> dict:
    APP_DIR.mkdir(exist_ok=True)
    if not SETTINGS_FILE.exists():
        SETTINGS_FILE.write_text(json.dumps(DEFAULT_SETTINGS, indent=2), encoding="utf-8")
    settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
    return settings if isinstance(settings, dict) else DEFAULT_SETTINGS


def fetch_hacker_news(limit: int = 30) -> list[Article]:
    articles: list[Article] = []
    for item_id in fetch_json(f"{HN_API}/topstories.json")[:limit]:
        item = fetch_json(f"{HN_API}/item/{item_id}.json")
        if not item or item.get("type") != "story" or not item.get("title"):
            continue
        story_time = datetime.fromtimestamp(item.get("time", 0)).astimezone()
        articles.append(Article(
            source="Hacker News", section="Tech & AI", title=item["title"],
            description=f"{item.get('score', 0)} points · {item.get('descendants', 0)} comments",
            url=item.get("url") or f"https://news.ycombinator.com/item?id={item_id}",
            published=f"{story_time.day}.{story_time.month}. {story_time:%H:%M}",
            score=item.get("score", 0), comments=item.get("descendants", 0),
        ))
    return articles


def fetch_rss(source: dict, limit: int = 30) -> list[Article]:
    root = ET.fromstring(fetch_text(source["url"]))
    articles: list[Article] = []
    for item in root.findall(".//item")[:limit]:
        title, link = clean_html(item.findtext("title", "")), item.findtext("link", "").strip()
        if title and link:
            articles.append(Article(
                source=source["name"], section=source.get("section", "Tech & AI"), title=title,
                description=clean_html(item.findtext("description", "")), url=link,
                published=item.findtext("pubDate", ""),
            ))
    return articles


def ask_ollama(prompt: str, model: str) -> str:
    body = json.dumps({"model": model, "stream": False, "messages": [
        {"role": "system", "content": "You are a careful personal news editor. Do not invent facts, statistics, dates, or sources. Only use the supplied article records."},
        {"role": "user", "content": prompt},
    ]}).encode()
    request = urllib.request.Request(OLLAMA_URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            return json.load(response)["message"]["content"]
    except urllib.error.URLError as exc:
        raise RuntimeError("Cannot reach Ollama. Start Ollama and ensure the selected model is installed.") from exc


class ScrollableFrame(ttk.Frame):
    def __init__(self, parent: ttk.Notebook) -> None:
        super().__init__(parent)
        canvas = tk.Canvas(self, highlightthickness=0)
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=canvas.yview)
        self.inner = ttk.Frame(canvas, padding=8)
        self.inner.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(1, width=event.width))


class NewsDesk(ttk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=12)
        self.root, self.articles, self.settings = root, [], load_settings()
        self.status = tk.StringVar(value="Loading saved news…")
        self._build()
        self.load_history()
        self.refresh()

    def _build(self) -> None:
        self.root.title("Local News Desk")
        self.root.minsize(920, 640)
        self.pack(fill=tk.BOTH, expand=True)
        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(toolbar, text="Local News Desk", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Refresh sources", command=self.refresh).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Open settings", command=lambda: webbrowser.open(APP_DIR.as_uri())).pack(side=tk.RIGHT, padx=6)
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.daily_tab = ScrollableFrame(self.notebook)
        self.brief_tab = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(self.brief_tab, text="Briefings")
        self.notebook.add(self.daily_tab, text="Tech & AI · Daily News")
        buttons = ttk.Frame(self.brief_tab)
        buttons.pack(fill=tk.X)
        ttk.Label(buttons, text="On-demand briefings", font=("Segoe UI", 14, "bold")).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Generate 7d briefing", command=lambda: self.generate_brief(7)).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Generate 24h briefing", command=lambda: self.generate_brief(1)).pack(side=tk.RIGHT, padx=6)
        self.brief_status = tk.StringVar(value="Briefs use a rolling, exact 24-hour or 7-day window ending when you press the button.")
        ttk.Label(self.brief_tab, textvariable=self.brief_status).pack(anchor=tk.W, pady=(8, 6))
        self.brief_text = tk.Text(self.brief_tab, wrap=tk.WORD, state=tk.DISABLED, font=("Segoe UI", 11), padx=10, pady=10)
        self.brief_text.pack(fill=tk.BOTH, expand=True)
        base_font = tkfont.Font(font=self.brief_text["font"])
        bold_font = base_font.copy()
        bold_font.configure(weight="bold")
        self.brief_text.tag_configure("bold", font=bold_font)
        self.brief_text.tag_configure("code", font=("Cascadia Mono", 10))
        self.brief_text.tag_configure("h1", font=("Segoe UI", 18, "bold"), spacing1=14, spacing3=8)
        self.brief_text.tag_configure("h2", font=("Segoe UI", 15, "bold"), spacing1=12, spacing3=6)
        self.brief_text.tag_configure("h3", font=("Segoe UI", 12, "bold"), spacing1=10, spacing3=4)
        self.brief_text.tag_configure("list", lmargin1=14, lmargin2=32, spacing1=2, spacing3=2)
        ttk.Label(self, textvariable=self.status).pack(anchor=tk.E, pady=(5, 0))

    def load_history(self) -> None:
        data = load_json(HISTORY_FILE, [])
        self.articles = [Article(section=item.get("section", "Tech & AI"), **item) for item in data if isinstance(item, dict) and "section" not in item] if isinstance(data, list) else []
        if isinstance(data, list):
            self.articles += [Article(**item) for item in data if isinstance(item, dict) and "section" in item]
        self.render_cards()

    def refresh(self) -> None:
        self.status.set("Fetching sources…")
        threading.Thread(target=self._fetch_all, daemon=True).start()

    def _fetch_all(self) -> None:
        collected, errors = [], []
        try:
            collected.extend(fetch_hacker_news())
        except Exception as exc:
            errors.append(f"Hacker News: {exc}")
        for source in load_sources():
            try:
                if source.get("type") == "rss":
                    collected.extend(fetch_rss(source))
            except Exception as exc:
                errors.append(f"{source.get('name', 'RSS')}: {exc}")
        self.root.after(0, lambda: self._finish_refresh(collected, errors))

    def _finish_refresh(self, collected: list[Article], errors: list[str]) -> None:
        now = utcnow().isoformat()
        known = {article.url: article for article in self.articles}
        for article in collected:
            if article.url in known:
                old = known[article.url]
                old.title, old.description, old.published = article.title, article.description, article.published
                old.score, old.comments = article.score, article.comments
            else:
                article.discovered_at = now
                self.articles.append(article)
        cutoff = utcnow() - timedelta(days=31)
        self.articles = [a for a in self.articles if self.article_time(a) >= cutoff]
        HISTORY_FILE.write_text(json.dumps([asdict(a) for a in self.articles], indent=2), encoding="utf-8")
        self.status.set(f"Updated {len(collected)} articles · tracking {len(self.articles)} from the last 31 days")
        self.render_cards()
        if errors:
            messagebox.showwarning("Some sources could not refresh", "\n".join(errors))

    def article_time(self, article: Article) -> datetime:
        try:
            return datetime.fromisoformat(article.discovered_at)
        except ValueError:
            return utcnow()

    def current_articles(self) -> list[Article]:
        return sorted(self.articles, key=self.article_time, reverse=True)

    def render_cards(self) -> None:
        for widget in self.daily_tab.inner.winfo_children():
            widget.destroy()
        for article in self.current_articles()[:120]:
            card = ttk.LabelFrame(self.daily_tab.inner, text=article.source, padding=10)
            card.pack(fill=tk.X, padx=4, pady=5)
            ttk.Label(card, text=article.title, font=("Segoe UI", 11, "bold"), wraplength=800, justify=tk.LEFT).pack(anchor=tk.W)
            description = article.description or "No description supplied by this source."
            ttk.Label(card, text=f"Description: {description}", wraplength=800, justify=tk.LEFT).pack(anchor=tk.W, pady=(5, 7))
            footer = ttk.Frame(card)
            footer.pack(fill=tk.X)
            signal = f" · {article.score} points · {article.comments} comments" if article.source == "Hacker News" else ""
            ttk.Label(footer, text=f"{article.source} · {display_time(article.discovered_at)}{signal}").pack(side=tk.LEFT)
            ttk.Button(footer, text="Open article", command=lambda url=article.url: webbrowser.open(url)).pack(side=tk.RIGHT)

    def generate_brief(self, days: int) -> None:
        cutoff = utcnow() - timedelta(days=days)
        articles = [a for a in self.articles if self.article_time(a) >= cutoff]
        label = "24-hour" if days == 1 else "7-day"
        if not articles:
            messagebox.showinfo("No articles yet", f"No articles have been collected in the current {label} window.")
            return
        self.brief_status.set(f"Generating {label} briefing with {self.settings.get('ollama_model', 'qwen3:8b')}…")
        self.notebook.select(self.brief_tab)
        threading.Thread(target=self._run_brief, args=(days, articles), daemon=True).start()

    def _run_brief(self, days: int, articles: list[Article]) -> None:
        window = "24 hours" if days == 1 else "7 days"
        records = "\n".join(f"- [{a.source}] {a.title}\n  Description: {a.description}\n  URL: {a.url}" for a in articles[:100])
        prompt = f"Create a useful Tech & AI briefing for the exact rolling previous {window}. Use only these {len(articles)} collected articles. Start with 3–6 important developments, each with why it matters and its source. Then give: 'What is trending' (themes supported by multiple records), 'Numbers' (only counts you can calculate from the supplied data), and 'Worth reading' (3 links). If evidence is thin, say so.\n\nARTICLE RECORDS\n{records}"
        try:
            result = ask_ollama(prompt, self.settings.get("ollama_model", "qwen3:8b"))
            self.root.after(0, lambda: self._show_brief(result, f"{window.title()} briefing · {len(articles)} articles"))
        except RuntimeError as exc:
            self.root.after(0, lambda: self._brief_error(str(exc)))

    def _show_brief(self, text: str, status: str) -> None:
        self.brief_text.configure(state=tk.NORMAL)
        self.brief_text.delete("1.0", tk.END)
        self.insert_markdown(text)
        self.brief_text.configure(state=tk.DISABLED)
        self.brief_status.set(status)

    def insert_markdown(self, markdown: str) -> None:
        """Render the small, predictable Markdown subset used by briefing prompts."""
        for line in markdown.splitlines():
            heading = re.match(r"^(#{1,3})\s+(.+)$", line)
            if heading:
                self.insert_inline(heading.group(2).strip())
                self.brief_text.tag_add(f"h{len(heading.group(1))}", "end-1l", "end-1c")
                self.brief_text.insert(tk.END, "\n")
                continue
            bullet = re.match(r"^(\s*)(?:[-*+] |(\d+)\. )(.+)$", line)
            if bullet:
                marker = f"{bullet.group(2)}. " if bullet.group(2) else "• "
                self.brief_text.insert(tk.END, marker, "list")
                self.insert_inline(bullet.group(3))
                self.brief_text.insert(tk.END, "\n", "list")
                continue
            if not line.strip():
                self.brief_text.insert(tk.END, "\n")
                continue
            self.insert_inline(line)
            self.brief_text.insert(tk.END, "\n")

    def insert_inline(self, text: str) -> None:
        parts = re.split(r"(\*\*.+?\*\*|`.+?`)", text)
        for part in parts:
            if part.startswith("**") and part.endswith("**"):
                self.brief_text.insert(tk.END, part[2:-2], "bold")
            elif part.startswith("`") and part.endswith("`"):
                self.brief_text.insert(tk.END, part[1:-1], "code")
            else:
                self.brief_text.insert(tk.END, part)

    def _brief_error(self, message: str) -> None:
        self.brief_status.set("Briefing was not generated.")
        messagebox.showerror("Ollama unavailable", message)


if __name__ == "__main__":
    app = tk.Tk()
    NewsDesk(app)
    app.mainloop()
