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
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from tkinter import font as tkfont
from tkinter import messagebox, ttk


APP_DIR = Path.home() / ".local-news-desk"
APP_ICON = Path(__file__).resolve().parent / "assets" / "news-desk-quill.ico"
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
COLORS = {
    "app": "#0b1020", "surface": "#121a2b", "card": "#172238", "card_border": "#273653",
    "text": "#edf2ff", "muted": "#9ba9c4", "accent": "#91a7ff", "accent_dark": "#344a91",
    "input": "#0f1728", "focus": "#91a7ff",
}


@dataclass
class Article:
    source: str
    section: str
    title: str
    description: str
    url: str
    published: str = ""
    discovered_at: str = ""
    author: str = ""
    daily_note: str = ""
    score: int = 0
    comments: int = 0


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def display_time(value: str) -> str:
    try:
        local = datetime.fromisoformat(value).astimezone()
        return f"{local:%H:%M} {local.day}.{local.month}."
    except ValueError:
        return value or "Just now"


def normalise_published(value: str) -> str:
    try:
        return parsedate_to_datetime(value).astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return value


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
            published=story_time.astimezone(timezone.utc).isoformat(),
            score=item.get("score", 0), comments=item.get("descendants", 0),
            author=item.get("by", ""),
        ))
    return articles


def fetch_rss(source: dict, limit: int = 30) -> list[Article]:
    root = ET.fromstring(fetch_text(source["url"]))
    articles: list[Article] = []
    for item in root.findall(".//item")[:limit]:
        title, link = clean_html(item.findtext("title", "")), item.findtext("link", "").strip()
        author = clean_html(item.findtext("author", ""))
        if not author:
            author = clean_html(item.findtext("{http://purl.org/dc/elements/1.1/}creator", ""))
        if title and link:
            articles.append(Article(
                source=source["name"], section=source.get("section", "Tech & AI"), title=title,
                description=clean_html(item.findtext("description", "")), url=link,
                published=normalise_published(item.findtext("pubDate", "")), author=author,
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
        canvas = tk.Canvas(self, highlightthickness=0, bg=COLORS["app"])
        self.canvas = canvas
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=canvas.yview)
        self.inner = ttk.Frame(canvas, padding=8, style="Content.TFrame")
        self.inner.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        self.window_id = canvas.create_window((0, 0), window=self.inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(self.window_id, width=event.width))
        self.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

    def _on_mousewheel(self, event: tk.Event) -> str:
        if str(self.master.select()) == str(self):
            self.canvas.yview_scroll(-1 * (event.delta // 120), "units")
            return "break"
        return ""


class NewsDesk(ttk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=12)
        self.root, self.articles, self.settings = root, [], load_settings()
        self.status = tk.StringVar(value="Loading saved news…")
        self.search = tk.StringVar()
        self.setup_styles()
        self._build()
        self.load_history()
        self.refresh()

    def setup_styles(self) -> None:
        self.root.configure(bg=COLORS["app"])
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("App.TFrame", background=COLORS["app"])
        style.configure("Content.TFrame", background=COLORS["app"])
        style.configure("Header.TFrame", background=COLORS["surface"])
        style.configure("Brief.TFrame", background=COLORS["surface"])
        style.configure("TLabel", background=COLORS["app"], foreground=COLORS["text"], font=("Segoe UI", 10))
        style.configure("Title.TLabel", background=COLORS["surface"], foreground=COLORS["text"], font=("Segoe UI", 20, "bold"))
        style.configure("Subtitle.TLabel", background=COLORS["surface"], foreground=COLORS["muted"], font=("Segoe UI", 10))
        style.configure("Section.TLabel", background=COLORS["app"], foreground=COLORS["text"], font=("Segoe UI", 15, "bold"))
        style.configure("Muted.TLabel", background=COLORS["app"], foreground=COLORS["muted"], font=("Segoe UI", 9))
        style.configure("TButton", padding=(11, 6), font=("Segoe UI", 9, "bold"), background=COLORS["card"], foreground=COLORS["text"])
        style.map("TButton", background=[("active", COLORS["card_border"])])
        style.configure("Accent.TButton", background=COLORS["accent"], foreground="#06251d")
        style.map("Accent.TButton", background=[("active", "#9af3d1")])
        style.configure("TEntry", fieldbackground=COLORS["input"], foreground=COLORS["text"], insertcolor=COLORS["text"], padding=8)
        style.configure("TNotebook", background=COLORS["app"], borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background=COLORS["surface"], foreground=COLORS["muted"], padding=(15, 8), font=("Segoe UI", 10))
        style.map("TNotebook.Tab", background=[("selected", COLORS["card"])], foreground=[("selected", COLORS["accent"])], font=[("selected", ("Segoe UI", 10, "bold")), ("!selected", ("Segoe UI", 10))], padding=[("selected", (15, 8)), ("!selected", (15, 8))])
        style.configure("Vertical.TScrollbar", background=COLORS["card"], troughcolor=COLORS["app"], arrowcolor=COLORS["muted"])

    def _build(self) -> None:
        self.root.title("Local News Desk")
        if APP_ICON.exists():
            self.root.iconbitmap(default=str(APP_ICON))
        self.root.minsize(920, 640)
        self.configure(style="App.TFrame")
        self.pack(fill=tk.BOTH, expand=True)
        toolbar = ttk.Frame(self, style="Header.TFrame", padding=(16, 12))
        toolbar.pack(fill=tk.X, pady=(0, 10))
        heading = ttk.Frame(toolbar, style="Header.TFrame")
        heading.pack(side=tk.LEFT)
        ttk.Label(heading, text="Local News Desk", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(heading, text="A focused reader for your professional curiosity", style="Subtitle.TLabel").pack(anchor=tk.W)
        ttk.Button(toolbar, text="Shortcuts  F1", command=self.show_shortcuts).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Settings", command=lambda: webbrowser.open(APP_DIR.as_uri())).pack(side=tk.RIGHT, padx=6)
        ttk.Button(toolbar, text="Refresh  Ctrl+R", command=self.refresh, style="Accent.TButton").pack(side=tk.RIGHT)
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.daily_tab = ScrollableFrame(self.notebook)
        self.brief_tab = ttk.Frame(self.notebook, padding=16, style="Brief.TFrame")
        self.notebook.add(self.brief_tab, text="Briefings")
        self.notebook.add(self.daily_tab, text="Tech & AI · Daily News")
        buttons = ttk.Frame(self.brief_tab, style="Brief.TFrame")
        buttons.pack(fill=tk.X)
        ttk.Label(buttons, text="Your briefing room", background=COLORS["surface"], foreground=COLORS["text"], font=("Segoe UI", 15, "bold")).pack(side=tk.LEFT)
        ttk.Button(buttons, text="7-day briefing  Ctrl+Shift+D", command=lambda: self.generate_brief(7)).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="24-hour briefing  Ctrl+D", command=lambda: self.generate_brief(1), style="Accent.TButton").pack(side=tk.RIGHT, padx=6)
        self.brief_status = tk.StringVar(value="Briefs use a rolling, exact 24-hour or 7-day window ending when you press the button.")
        ttk.Label(self.brief_tab, textvariable=self.brief_status).pack(anchor=tk.W, pady=(8, 6))
        self.brief_text = tk.Text(self.brief_tab, wrap=tk.WORD, state=tk.DISABLED, font=("Segoe UI", 11), padx=16, pady=14, bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["text"], relief=tk.FLAT, highlightthickness=1, highlightbackground=COLORS["card_border"])
        self.brief_text.pack(fill=tk.BOTH, expand=True)
        base_font = tkfont.Font(font=self.brief_text["font"])
        bold_font = base_font.copy()
        bold_font.configure(weight="bold")
        self.brief_text.tag_configure("bold", font=bold_font)
        self.brief_text.tag_configure("code", font=("Cascadia Mono", 10))
        self.brief_text.tag_configure("h1", font=("Segoe UI", 22, "bold"), spacing1=20, spacing3=10)
        self.brief_text.tag_configure("h2", font=("Segoe UI", 17, "bold"), spacing1=16, spacing3=7)
        self.brief_text.tag_configure("h3", font=("Segoe UI", 14, "bold"), spacing1=12, spacing3=5)
        self.brief_text.tag_configure("list0", lmargin1=18, lmargin2=40, spacing1=2, spacing3=2)
        self.brief_text.tag_configure("list1", lmargin1=40, lmargin2=62, spacing1=2, spacing3=2)
        self.brief_text.tag_configure("list2", lmargin1=62, lmargin2=84, spacing1=2, spacing3=2)
        self.brief_text.tag_configure("link", foreground=COLORS["accent"], underline=True)
        ttk.Label(self, textvariable=self.status).pack(anchor=tk.E, pady=(5, 0))
        self.search.trace_add("write", lambda *_: self.render_cards())
        self.root.bind("<Control-r>", lambda _: self.refresh())
        self.root.bind("<Control-1>", lambda _: self.notebook.select(self.brief_tab))
        self.root.bind("<Control-2>", lambda _: self.notebook.select(self.daily_tab))
        self.root.bind("<Control-d>", lambda _: self.generate_brief(1))
        self.root.bind("<Control-Shift-D>", lambda _: self.generate_brief(7))
        self.root.bind("<Control-f>", lambda _: self.focus_search())
        self.root.bind("<F1>", lambda _: self.show_shortcuts())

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
                old.score, old.comments, old.author = article.score, article.comments, article.author
            else:
                article.discovered_at = now
                self.articles.append(article)
        cutoff = utcnow() - timedelta(days=31)
        self.articles = [a for a in self.articles if self.article_time(a) >= cutoff]
        self.save_history()
        self.status.set(f"Updated {len(collected)} articles · tracking {len(self.articles)} from the last 31 days")
        self.render_cards()
        if errors:
            messagebox.showwarning("Some sources could not refresh", "\n".join(errors))

    def save_history(self) -> None:
        HISTORY_FILE.write_text(json.dumps([asdict(a) for a in self.articles], indent=2), encoding="utf-8")

    def article_time(self, article: Article) -> datetime:
        try:
            return datetime.fromisoformat(article.discovered_at)
        except ValueError:
            return utcnow()

    def current_articles(self) -> list[Article]:
        term = self.search.get().strip().lower()
        articles = self.articles if not term else [article for article in self.articles if term in f"{article.title} {article.description} {article.source}".lower()]
        return sorted(articles, key=self.article_time, reverse=True)

    def render_cards(self) -> None:
        for widget in self.daily_tab.inner.winfo_children():
            widget.destroy()
        header = ttk.Frame(self.daily_tab.inner, style="Content.TFrame")
        header.pack(fill=tk.X, padx=8, pady=(6, 10))
        ttk.Label(header, text="Daily pulse", style="Section.TLabel").pack(anchor=tk.W)
        ttk.Label(header, text="Scan the newest Tech & AI stories, then open only what earns your attention.", style="Muted.TLabel").pack(anchor=tk.W, pady=(2, 8))
        search = ttk.Entry(header, textvariable=self.search, width=55)
        search.pack(side=tk.LEFT)
        ttk.Button(header, text="Clear", command=lambda: self.search.set("")).pack(side=tk.LEFT, padx=6)
        ttk.Button(header, text="Write 3-sentence notes", command=self.enrich_descriptions, style="Accent.TButton").pack(side=tk.RIGHT)
        for article in self.current_articles()[:120]:
            card = tk.Frame(self.daily_tab.inner, bg=COLORS["card"], highlightthickness=1, highlightbackground=COLORS["card_border"], padx=16, pady=13)
            card.pack(fill=tk.X, padx=8, pady=6)
            source_color = COLORS["accent"] if article.source in {"Reuters AI", "TechCrunch AI"} else COLORS["focus"]
            tk.Label(card, text=article.source.upper(), bg=COLORS["card"], fg=source_color, font=("Segoe UI", 8, "bold")).pack(anchor=tk.W)
            title = tk.Label(card, text=article.title, bg=COLORS["card"], fg=COLORS["accent"], font=("Segoe UI", 12, "bold", "underline"), cursor="hand2", wraplength=800, justify=tk.LEFT)
            title.pack(anchor=tk.W, pady=(5, 0))
            title.bind("<Button-1>", lambda _, url=article.url: webbrowser.open(url))
            description = article.daily_note or article.description or "No description supplied by this source."
            tk.Label(card, text=f"Description: {description}", bg=COLORS["card"], fg=COLORS["muted"], font=("Segoe UI", 10), wraplength=800, justify=tk.LEFT).pack(anchor=tk.W, pady=(7, 10))
            footer = tk.Frame(card, bg=COLORS["card"])
            footer.pack(fill=tk.X)
            signal = f" · {article.score} points · {article.comments} comments" if article.source == "Hacker News" else ""
            author = f" · {article.author}" if article.author else ""
            tk.Label(footer, text=f"{article.source}{author} · {display_time(article.published or article.discovered_at)}{signal}", bg=COLORS["card"], fg=COLORS["muted"], font=("Segoe UI", 9)).pack(side=tk.LEFT)

    def enrich_descriptions(self) -> None:
        candidates = [article for article in self.current_articles() if not article.daily_note][:25]
        if not candidates:
            messagebox.showinfo("Daily notes", "The displayed articles already have generated three-sentence notes.")
            return
        self.status.set(f"Writing three-sentence notes for {len(candidates)} articles…")
        threading.Thread(target=self._run_description_enrichment, args=(candidates,), daemon=True).start()

    def _run_description_enrichment(self, articles: list[Article]) -> None:
        records = json.dumps([{"url": article.url, "title": article.title, "source_description": article.description} for article in articles])
        prompt = "For each supplied article record, write an exactly three-sentence plain-text note for a personal news reader. Sentence 1 must accurately summarize only the supplied title and source description. Sentence 2 may state a cautious practical implication, but must not invent facts. Sentence 3 should say what a reader should look for in the linked article. Return only valid JSON: an array of objects with exactly 'url' and 'note' keys.\n\nRECORDS\n" + records
        try:
            response = ask_ollama(prompt, self.settings.get("ollama_model", "qwen3:8b"))
            match = re.search(r"\[.*\]", response, re.DOTALL)
            notes = json.loads(match.group(0)) if match else []
            by_url = {item.get("url"): item.get("note", "") for item in notes if isinstance(item, dict)}
            for article in articles:
                note = by_url.get(article.url, "").strip()
                if note:
                    article.daily_note = note
            self.root.after(0, self._finish_description_enrichment)
        except (RuntimeError, json.JSONDecodeError) as exc:
            self.root.after(0, lambda: messagebox.showerror("Could not write notes", str(exc)))

    def _finish_description_enrichment(self) -> None:
        self.save_history()
        self.render_cards()
        self.status.set("Three-sentence notes added to the latest articles")

    def focus_search(self) -> str:
        self.notebook.select(self.daily_tab)
        for widget in self.daily_tab.inner.winfo_children():
            for child in widget.winfo_children():
                if isinstance(child, ttk.Entry):
                    child.focus_set()
                    return "break"
        return "break"

    def show_shortcuts(self) -> None:
        messagebox.showinfo("Keyboard shortcuts", "Ctrl+R   Refresh sources\nCtrl+1   Briefings tab\nCtrl+2   Daily News tab\nCtrl+D   Generate 24-hour briefing\nCtrl+Shift+D   Generate 7-day briefing\nCtrl+F   Search daily news\nF1   Show this help")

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
        prompt = f"Create a useful Tech & AI briefing for the exact rolling previous {window}. Use only these {len(articles)} collected records. Output Markdown only. The very first non-empty line must be the first topical section heading in this exact form: `## Topic name`. Do not write a document title, an H1, a recap, an introduction, or any meta text before that first heading—never say 'summary', 'key developments', 'organized by themes', or explain the briefing's structure. Do not list recurring sources or use horizontal rules. Use only unnumbered Markdown H2 (`##`) headings. Under each heading, use a single flat list of concise, non-repetitive points explaining what changed and why it matters. Never use numbered lists, nested lists, literal Unicode bullet characters (`•`), or bold-only labels followed by a colon. Every list item must begin with the two characters `- ` and remain one physical Markdown line; do not add manual line breaks within a list item. Include a '## What is trending' section only when multiple records support a real trend, and a '## Numbers' section only with counts calculable from the records. Finish with '## Worth reading' and three Markdown links in this exact form: `[article title](URL)`, using provided URLs. If evidence is thin, say so plainly.\n\nARTICLE RECORDS\n{records}"
        try:
            result = ask_ollama(prompt, self.settings.get("ollama_model", "qwen3:8b"))
            self.root.after(0, lambda: self._show_brief(result, f"{window.title()} briefing · {len(articles)} articles"))
        except RuntimeError as exc:
            self.root.after(0, lambda: self._brief_error(str(exc)))

    def _show_brief(self, text: str, status: str) -> None:
        self.brief_text.configure(state=tk.NORMAL)
        self.brief_text.delete("1.0", tk.END)
        self.link_targets = {}
        self.insert_markdown(text)
        self.brief_text.configure(state=tk.DISABLED)
        self.brief_status.set(status)

    def insert_markdown(self, markdown: str) -> None:
        """Render the small, predictable Markdown subset used by briefing prompts."""
        for line in markdown.splitlines():
            if re.match(r"^\s*[-*_]{3,}\s*$", line):
                continue
            heading = re.match(r"^(#{1,3})\s+(.+)$", line)
            if heading:
                self.insert_inline(heading.group(2).strip())
                self.brief_text.tag_add(f"h{len(heading.group(1))}", "end-1l", "end-1c")
                self.brief_text.insert(tk.END, "\n")
                continue
            bold_heading = re.fullmatch(r"\s*\*\*(.+?)\*\*\s*", line)
            numbered_heading = re.fullmatch(r"\s*\d+\.\s+\*\*(.+?)\*\*\s*", line)
            if bold_heading or numbered_heading:
                start = self.brief_text.index(tk.END)
                self.insert_inline((numbered_heading or bold_heading).group(1))
                self.brief_text.insert(tk.END, "\n")
                self.brief_text.tag_add("h2" if bold_heading else "h3", start, tk.END)
                continue
            bullet = re.match(r"^(\s*)(?:[-*+•] |(\d+)\. )(.+)$", line)
            if bullet:
                marker = f"{bullet.group(2)}. " if bullet.group(2) else "• "
                start = self.brief_text.index(tk.END)
                self.brief_text.insert(tk.END, marker)
                self.insert_inline(bullet.group(3))
                self.brief_text.insert(tk.END, "\n")
                level = min(len(bullet.group(1).expandtabs(2)) // 2, 2)
                self.brief_text.tag_add(f"list{level}", start, tk.END)
                continue
            if not line.strip():
                self.brief_text.insert(tk.END, "\n")
                continue
            self.insert_inline(line)
            self.brief_text.insert(tk.END, "\n")

    def insert_inline(self, text: str) -> None:
        parts = re.split(r"(\[.+?\]\(.+?\)|\*\*.+?\*\*|`.+?`)", text)
        for part in parts:
            link = re.fullmatch(r"\[(.+?)\]\((.+?)\)", part)
            if link:
                tag = f"link_{len(getattr(self, 'link_targets', {}))}"
                if not hasattr(self, "link_targets"):
                    self.link_targets = {}
                self.link_targets[tag] = link.group(2)
                self.brief_text.insert(tk.END, link.group(1), ("link", tag))
                self.brief_text.tag_bind(tag, "<Button-1>", lambda _, url=link.group(2): webbrowser.open(url))
                self.brief_text.tag_bind(tag, "<Enter>", lambda _: self.brief_text.configure(cursor="hand2"))
                self.brief_text.tag_bind(tag, "<Leave>", lambda _: self.brief_text.configure(cursor=""))
            elif part.startswith("**") and part.endswith("**"):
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
