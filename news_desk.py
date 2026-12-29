"""Personal desktop news desk with local, on-demand Ollama briefings."""

from __future__ import annotations

import ctypes
import json
import re
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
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
BRIEFINGS_FILE = APP_DIR / "briefing_history.json"
SOURCE_CACHE_FILE = APP_DIR / "source_cache.json"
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
DEFAULT_SETTINGS = {"ollama_model": "qwen3:8b", "theme": "light"}
BRIEFING_SCHEMA = {
    "type": "object",
    "properties": {
        "sections": {
            "type": "array",
            "minItems": 2,
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string"},
                    "bullets": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 3,
                        "items": {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "article_id": {"type": "string"},
                            },
                            "required": ["text", "article_id"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["heading", "bullets"],
                "additionalProperties": False,
            },
        },
        "worth_reading": {
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": {"type": "string"},
        },
    },
    "required": ["sections", "worth_reading"],
    "additionalProperties": False,
}
CHAT_STOPWORDS = {
    "a", "about", "all", "an", "and", "any", "are", "as", "at", "be", "been",
    "brief", "briefing", "briefings", "by", "can", "compare", "could", "current", "day", "did", "do", "does", "for",
    "from", "give", "has", "have", "how", "i", "in", "is", "it", "last", "latest",
    "me", "month", "news", "of", "on", "or", "please", "previous", "show", "since", "tell", "that",
    "the", "their", "them", "there", "these", "this", "today", "was", "week", "were",
    "what", "when", "which", "who", "why", "with", "would", "yesterday", "you",
}
THEMES = {
    "light": {
        "app": "#f5f1e8", "surface": "#fffdf8", "header": "#eee8dc",
        "card": "#fffdf8", "card_border": "#d5cdc0", "text": "#202522",
        "muted": "#6b736e", "accent": "#7d3b30", "accent_dark": "#5d2c24",
        "input": "#fffdf8", "focus": "#7d3b30", "button": "#f7f3ea",
        "button_hover": "#ece5d9", "primary": "#27312e", "primary_hover": "#394641",
        "primary_text": "#fffdf8",
    },
    "dark": {
        "app": "#111513", "surface": "#191e1c", "header": "#171c1a",
        "card": "#1b211f", "card_border": "#3b4541", "text": "#edf1ec",
        "muted": "#aab4ae", "accent": "#e3a08f", "accent_dark": "#f0b4a5",
        "input": "#141917", "focus": "#e3a08f", "button": "#222926",
        "button_hover": "#303936", "primary": "#e9e3d8", "primary_hover": "#fffaf0",
        "primary_text": "#202522",
    },
}
COLORS = dict(THEMES["light"])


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
    # Some publishers reject urllib's default user agent even for public RSS.
    request = urllib.request.Request(url, headers={
        "User-Agent": "LocalNewsDesk/1.0 (RSS reader)",
        "Accept": "application/rss+xml, application/xml, text/xml",
    })
    with urllib.request.urlopen(request, timeout=25) as response:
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
    return {**DEFAULT_SETTINGS, **settings} if isinstance(settings, dict) else dict(DEFAULT_SETTINGS)


def save_settings(settings: dict) -> None:
    APP_DIR.mkdir(exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def windows_colorref(hex_color: str) -> int:
    """Convert a CSS-style RGB hex color to the COLORREF layout used by DWM."""
    value = hex_color.lstrip("#")
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    return red | (green << 8) | (blue << 16)


def set_windows_titlebar_theme(root: tk.Tk, background: str, foreground: str, dark: bool) -> None:
    """Match the native Windows 11 title bar to the current app theme."""
    if sys.platform != "win32":
        return
    try:
        root.update_idletasks()
        hwnd = root.winfo_id()
        get_parent = ctypes.windll.user32.GetParent
        get_parent.argtypes = [ctypes.c_void_p]
        get_parent.restype = ctypes.c_void_p
        parent_hwnd = get_parent(ctypes.c_void_p(hwnd))
        if parent_hwnd:
            hwnd = parent_hwnd
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        dwm.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        dwm.restype = ctypes.c_long
        dark_mode = ctypes.c_int(1 if dark else 0)
        caption_color = ctypes.c_uint(windows_colorref(background))
        text_color = ctypes.c_uint(windows_colorref(foreground))
        border_color = ctypes.c_uint(windows_colorref(background))
        hwnd_pointer = ctypes.c_void_p(hwnd)
        dwm(hwnd_pointer, 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))
        dwm(hwnd_pointer, 34, ctypes.byref(border_color), ctypes.sizeof(border_color))
        dwm(hwnd_pointer, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
        dwm(hwnd_pointer, 36, ctypes.byref(text_color), ctypes.sizeof(text_color))
    except (AttributeError, OSError, tk.TclError, ValueError):
        pass


def load_source_cache() -> dict:
    cache = load_json(SOURCE_CACHE_FILE, {})
    return cache if isinstance(cache, dict) else {}


def cached_articles(cache: dict, source_name: str) -> list[Article]:
    entry = cache.get(source_name, {})
    records = entry.get("articles", []) if isinstance(entry, dict) else []
    articles: list[Article] = []
    for record in records:
        if isinstance(record, dict):
            try:
                articles.append(Article(**record))
            except TypeError:
                continue
    return articles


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


def ask_ollama(prompt: str, model: str, output_format: dict | str | None = None) -> str:
    system = "You are a careful personal news editor. Use only supplied records; never invent facts, statistics, dates, sources, or links."
    if output_format is not None:
        system += " Return only data that matches the supplied JSON schema."
    payload = {"model": model, "stream": False, "think": False, "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": 1400}, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt},
    ]}
    if output_format is not None:
        payload["format"] = output_format
    body = json.dumps(payload).encode()
    request = urllib.request.Request(OLLAMA_URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            return json.load(response)["message"]["content"]
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Cannot reach Ollama. Start Ollama and ensure the selected model is installed.") from exc


def build_briefing_prompt(window: str, articles: list[Article]) -> str:
    records = "\n".join(
        f"A{index:02} | {article.source} | {article.title} | {article.description[:280]}"
        for index, article in enumerate(articles, 1)
    )
    focus = "immediate developments and their practical implications" if window == "24 hours" else "the strongest themes, changes, and evidence-backed trends across the week"
    return f"""Write a Tech & AI briefing covering the exact previous {window} from the supplied records. Focus on {focus}. Fill the provided JSON schema only.

Content rules:
- Start with the first real news theme; do not create a document title, introduction, recap, conclusion, or meta commentary.
- Create 2–5 unnumbered topical sections. Headings must be short topic names without numeric prefixes.
- Give each section 2–4 concise developments. Each text field must be a complete point explaining what changed and why it matters, without a bullet character, label, manual line break, or Markdown.
- Each bullet must reference exactly one supplied article_id such as `A01`.
- Select exactly three strong article IDs for worth_reading. Do not repeat an ID there.
- Avoid repeating the same development in multiple sections.

SOURCE RECORDS
{records}"""


def select_briefing_articles(articles: list[Article], limit: int) -> list[Article]:
    """Select a source-balanced subset that fits Qwen's practical context budget."""
    groups: dict[str, list[Article]] = {}
    for article in articles:
        groups.setdefault(article.source, []).append(article)
    for group in groups.values():
        group.sort(key=lambda article: (article.score, article.discovered_at), reverse=True)
    selected: list[Article] = []
    while len(selected) < limit and any(groups.values()):
        for source in list(groups):
            if groups[source] and len(selected) < limit:
                selected.append(groups[source].pop(0))
    return selected


def briefing_json_to_markdown(content: str, articles: list[Article]) -> str:
    data = json.loads(content)
    article_map = {f"A{index:02}": article for index, article in enumerate(articles, 1)}
    lines: list[str] = []
    for section in data["sections"]:
        heading = re.sub(r"^\s*\d+[.)]\s*", "", section["heading"].strip())
        lines.append(f"## {heading}")
        for bullet in section["bullets"]:
            article = article_map.get(bullet["article_id"])
            if article is None:
                continue
            text = " ".join(bullet["text"].split())
            lines.append(f"- {text} [{article.source}]({article.url})")
        lines.append("")
    lines.append("## Worth reading")
    for article_id in data["worth_reading"]:
        article = article_map.get(article_id)
        if article is not None:
            lines.append(f"- [{article.title}]({article.url})")
    return "\n".join(lines)


def briefing_schema_for(articles: list[Article]) -> dict:
    schema = json.loads(json.dumps(BRIEFING_SCHEMA))
    article_ids = [f"A{index:02}" for index in range(1, len(articles) + 1)]
    bullet_id = schema["properties"]["sections"]["items"]["properties"]["bullets"]["items"]["properties"]["article_id"]
    bullet_id["enum"] = article_ids
    schema["properties"]["worth_reading"]["items"]["enum"] = article_ids
    return schema


def valid_briefing_markdown(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].startswith("## "):
        return False
    if len(lines) < 4 or lines[-4] != "## Worth reading":
        return False
    return all(line.startswith("## ") or line.startswith("- ") for line in lines)


def article_timestamp(article: Article) -> datetime:
    for value in (article.discovered_at, article.published):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
    return datetime.min.replace(tzinfo=timezone.utc)


def chat_query_terms(question: str) -> list[str]:
    words = re.findall(r"[a-z0-9][a-z0-9-]+", question.lower())
    return list(dict.fromkeys(word for word in words if word not in CHAT_STOPWORDS and len(word) > 1))


def chat_scope_days(question: str, selected_scope: str) -> int:
    lowered = question.lower()
    if any(phrase in lowered for phrase in ("24 hours", "24-hour", "today", "daily", "latest", "breaking")):
        return 1
    if any(phrase in lowered for phrase in ("7 days", "7-day", "this week", "weekly")):
        return 7
    if any(phrase in lowered for phrase in ("31 days", "this month", "monthly")):
        return 31
    return {"24 hours": 1, "7 days": 7, "31 days": 31}.get(selected_scope, 31)


def search_article_context(articles: list[Article], question: str, start: datetime, end: datetime, limit: int = 14) -> tuple[list[Article], int]:
    terms = chat_query_terms(question)
    scored: list[tuple[int, datetime, Article]] = []
    matches = 0
    for article in articles:
        timestamp = article_timestamp(article)
        if not start <= timestamp <= end:
            continue
        title = article.title.lower()
        detail = f"{article.description} {article.daily_note}".lower()
        metadata = f"{article.source} {article.author} {article.section}".lower()
        score = sum(5 for term in terms if term in title)
        score += sum(2 for term in terms if term in detail)
        score += sum(3 for term in terms if term in metadata)
        if not terms:
            score = 1
        if score:
            matches += 1
            scored.append((score, timestamp, article))
    scored.sort(key=lambda item: (item[0], item[1], item[2].score), reverse=True)
    return [item[2] for item in scored[:limit]], matches


def search_briefing_context(briefings: list[dict], question: str, limit: int = 2) -> list[dict]:
    terms = chat_query_terms(question)
    wants_briefing = "brief" in question.lower()
    scored: list[tuple[int, str, dict]] = []
    for briefing in briefings:
        text = f"{briefing.get('window', '')} {briefing.get('markdown', '')}".lower()
        score = sum(text.count(term) for term in terms)
        if score or not terms or wants_briefing:
            scored.append((score, briefing.get("generated_at", ""), briefing))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


def chat_schema_for(articles: list[Article]) -> dict:
    article_ids = [f"A{index:02}" for index in range(1, len(articles) + 1)]
    return {
        "type": "object",
        "properties": {
            "answer": {"type": "string"},
            "article_ids": {
                "type": "array",
                "minItems": 1,
                "maxItems": min(8, len(article_ids)),
                "items": {"type": "string", "enum": article_ids},
            },
            "caveat": {"type": "string"},
        },
        "required": ["answer", "article_ids", "caveat"],
        "additionalProperties": False,
    }


def build_chat_prompt(question: str, articles: list[Article], briefings: list[dict], start: datetime, end: datetime, matching_count: int, conversation: list[dict], comparison: str = "None requested") -> str:
    source_counts = Counter(article.source for article in articles)
    statistics = ", ".join(f"{source}: {count}" for source, count in source_counts.most_common()) or "none"
    records = "\n".join(
        f"A{index:02} | source={article.source} | author={article.author or 'unknown'} | time={article_timestamp(article).isoformat()} | title={article.title} | feed_text={(article.daily_note or article.description)[:520]}"
        for index, article in enumerate(articles, 1)
    )
    briefing_records = "\n\n".join(
        f"DERIVED BRIEFING | generated={briefing.get('generated_at', '')} | window={briefing.get('window', '')}\n{briefing.get('markdown', '')[:1400]}"
        for briefing in briefings
    ) or "None"
    recent_conversation = "\n".join(
        f"{turn.get('role', 'user').upper()}: {turn.get('text', '')[:700]}"
        for turn in conversation[-6:]
    ) or "None"
    return f"""Answer the user's question as a factual local-news research assistant. Return only the supplied JSON schema.

Rules:
- Use only the article records and deterministic statistics below for factual claims.
- Treat saved briefings as derived navigation context, never as independent evidence.
- The feed may contain only a headline and short description. State when that is not enough to answer confidently.
- Answer directly in concise plain text. Do not use Markdown links or invent URLs.
- Do not mention internal article IDs in the answer text; return them only in article_ids.
- Put every article ID that directly supports the answer in article_ids. Do not include irrelevant IDs.
- Distinguish a source-reported fact from your own cross-article inference.
- If evidence is insufficient, say so in answer and explain the limitation in caveat.

QUESTION
{question}

EXACT SEARCH WINDOW
{start.isoformat()} to {end.isoformat()}

DETERMINISTIC SEARCH STATISTICS
Matching articles in the full window: {matching_count}
Retrieved evidence by source: {statistics}
Period comparison: {comparison}

RECENT CONVERSATION
{recent_conversation}

ARTICLE RECORDS
{records}

SAVED BRIEFINGS (DERIVED)
{briefing_records}"""


class ScrollableFrame(ttk.Frame):
    def __init__(self, parent: ttk.Notebook, max_width: int = 880) -> None:
        super().__init__(parent)
        self.max_width = max_width
        canvas = tk.Canvas(self, highlightthickness=0, bg=COLORS["app"])
        self.canvas = canvas
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=canvas.yview)
        self.inner = ttk.Frame(canvas, padding=(18, 12, 18, 28), style="Content.TFrame")
        self.inner.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        self.window_id = canvas.create_window((0, 0), window=self.inner, anchor="n")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.bind("<Configure>", self._resize_content)
        self.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

    def _resize_content(self, event: tk.Event) -> None:
        width = min(self.max_width, max(event.width - 32, 1))
        self.canvas.coords(self.window_id, event.width / 2, 0)
        self.canvas.itemconfigure(self.window_id, width=width)

    def _on_mousewheel(self, event: tk.Event) -> str:
        if str(self.master.select()) == str(self):
            self.canvas.yview_scroll(-1 * (event.delta // 120), "units")
            return "break"
        return ""


class NewsDesk(ttk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=12)
        self.root, self.articles, self.settings = root, [], load_settings()
        self.theme = self.settings.get("theme", "light")
        if self.theme not in THEMES:
            self.theme = "light"
        COLORS.clear()
        COLORS.update(THEMES[self.theme])
        stored_briefings = load_json(BRIEFINGS_FILE, [])
        self.briefings = stored_briefings if isinstance(stored_briefings, list) else []
        self.chat_history: list[dict] = []
        self._refresh_callbacks: list[Callable[[], None]] = []
        self.refreshing = False
        self.chat_busy = False
        self.status = tk.StringVar(value="Loading saved news…")
        self.search = tk.StringVar()
        self.chat_scope = tk.StringVar(value="31 days")
        self.chat_question = tk.StringVar()
        self.setup_styles()
        self._build()
        self.load_history()
        self.refresh()

    def setup_styles(self) -> None:
        self.root.configure(bg=COLORS["app"])
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.style = style
        style.configure("App.TFrame", background=COLORS["app"])
        style.configure("Content.TFrame", background=COLORS["app"])
        style.configure("Header.TFrame", background=COLORS["header"])
        style.configure("Brief.TFrame", background=COLORS["app"])
        style.configure("TLabel", background=COLORS["app"], foreground=COLORS["text"], font=("Segoe UI", 10))
        style.configure("Title.TLabel", background=COLORS["header"], foreground=COLORS["text"], font=("Georgia", 22, "bold"))
        style.configure("Subtitle.TLabel", background=COLORS["header"], foreground=COLORS["muted"], font=("Segoe UI", 10))
        style.configure("Section.TLabel", background=COLORS["app"], foreground=COLORS["text"], font=("Georgia", 20, "bold"))
        style.configure("BriefTitle.TLabel", background=COLORS["app"], foreground=COLORS["text"], font=("Georgia", 17, "bold"))
        style.configure("Muted.TLabel", background=COLORS["app"], foreground=COLORS["muted"], font=("Segoe UI", 9))
        style.configure("TButton", padding=(10, 6), font=("Segoe UI", 9), background=COLORS["button"], foreground=COLORS["text"], bordercolor=COLORS["card_border"], lightcolor=COLORS["card_border"], darkcolor=COLORS["card_border"], relief=tk.FLAT, focusthickness=1, focuscolor=COLORS["focus"])
        style.map("TButton", background=[("pressed", COLORS["button_hover"]), ("active", COLORS["button_hover"])])
        style.configure("Accent.TButton", background=COLORS["primary"], foreground=COLORS["primary_text"], bordercolor=COLORS["primary"], lightcolor=COLORS["primary"], darkcolor=COLORS["primary"])
        style.map("Accent.TButton", background=[("pressed", COLORS["primary_hover"]), ("active", COLORS["primary_hover"])], foreground=[("pressed", COLORS["primary_text"]), ("active", COLORS["primary_text"])])
        style.configure("Small.TButton", padding=(8, 4), font=("Segoe UI", 8))
        style.configure("SmallAccent.TButton", padding=(8, 4), font=("Segoe UI", 8), background=COLORS["primary"], foreground=COLORS["primary_text"], bordercolor=COLORS["primary"], lightcolor=COLORS["primary"], darkcolor=COLORS["primary"])
        style.map("SmallAccent.TButton", background=[("pressed", COLORS["primary_hover"]), ("active", COLORS["primary_hover"])], foreground=[("pressed", COLORS["primary_text"]), ("active", COLORS["primary_text"])])
        style.configure("Icon.TButton", padding=(6, 4), font=("Segoe UI Symbol", 11), background=COLORS["button"], foreground=COLORS["text"])
        style.configure("TEntry", fieldbackground=COLORS["input"], foreground=COLORS["text"], insertcolor=COLORS["text"], bordercolor=COLORS["card_border"], lightcolor=COLORS["card_border"], darkcolor=COLORS["card_border"], padding=8)
        style.configure("TCombobox", fieldbackground=COLORS["input"], background=COLORS["button"], foreground=COLORS["text"], arrowcolor=COLORS["text"], bordercolor=COLORS["card_border"], lightcolor=COLORS["card_border"], darkcolor=COLORS["card_border"], padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", COLORS["input"])], foreground=[("readonly", COLORS["text"])])
        style.configure("TNotebook", background=COLORS["app"], borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background=COLORS["app"], foreground=COLORS["muted"], padding=(16, 9), font=("Segoe UI", 10), borderwidth=1, relief=tk.FLAT, bordercolor=COLORS["app"], lightcolor=COLORS["app"], darkcolor=COLORS["app"])
        style.map("TNotebook.Tab", background=[("selected", COLORS["surface"]), ("!selected", COLORS["app"])], foreground=[("selected", COLORS["text"]), ("!selected", COLORS["muted"])], bordercolor=[("selected", COLORS["card_border"]), ("!selected", COLORS["app"])], lightcolor=[("selected", COLORS["card_border"]), ("!selected", COLORS["app"])], darkcolor=[("selected", COLORS["card_border"]), ("!selected", COLORS["app"])], font=[("selected", ("Segoe UI", 10, "bold")), ("!selected", ("Segoe UI", 10))], padding=[("selected", (16, 9)), ("!selected", (16, 9))])
        style.configure("Vertical.TScrollbar", background=COLORS["card"], troughcolor=COLORS["app"], arrowcolor=COLORS["muted"])
        style.configure("TSeparator", background=COLORS["card_border"])

    def theme_switch_icon(self) -> str:
        return "\u2600" if self.theme == "dark" else "\u263e"

    def apply_titlebar_theme(self) -> None:
        set_windows_titlebar_theme(self.root, COLORS["header"], COLORS["text"], self.theme == "dark")

    def apply_titlebar_theme_after_map(self, event: tk.Event) -> None:
        if event.widget == self.root:
            self.root.after(40, self.apply_titlebar_theme)

    def toggle_theme(self) -> None:
        self.theme = "dark" if self.theme == "light" else "light"
        self.settings["theme"] = self.theme
        save_settings(self.settings)
        COLORS.clear()
        COLORS.update(THEMES[self.theme])
        self.setup_styles()
        self.daily_tab.canvas.configure(bg=COLORS["app"])
        self.brief_text.configure(bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["text"], highlightbackground=COLORS["card_border"], highlightcolor=COLORS["focus"])
        self.brief_text.tag_configure("link", foreground=COLORS["accent"])
        self.chat_text.configure(bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["text"], highlightbackground=COLORS["card_border"], highlightcolor=COLORS["focus"])
        self.chat_text.tag_configure("user_label", foreground=COLORS["accent"])
        self.chat_text.tag_configure("assistant_label", foreground=COLORS["text"])
        self.chat_text.tag_configure("chat_body", foreground=COLORS["text"])
        self.chat_text.tag_configure("chat_meta", foreground=COLORS["muted"])
        self.chat_text.tag_configure("chat_link", foreground=COLORS["accent"])
        self.theme_button.configure(text=self.theme_switch_icon())
        self.render_cards()
        self.root.after_idle(self.apply_titlebar_theme)

    def _build(self) -> None:
        self.root.title("Local News Desk")
        if APP_ICON.exists():
            self.root.iconbitmap(default=str(APP_ICON))
        self.root.minsize(920, 660)
        self.configure(style="App.TFrame")
        self.pack(fill=tk.BOTH, expand=True)
        toolbar = ttk.Frame(self, style="Header.TFrame", padding=(20, 15))
        toolbar.pack(fill=tk.X, pady=(0, 12))
        heading = ttk.Frame(toolbar, style="Header.TFrame")
        heading.pack(side=tk.LEFT)
        ttk.Label(heading, text="Local News Desk", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(heading, text="A focused reader for your professional curiosity", style="Subtitle.TLabel").pack(anchor=tk.W)
        self.theme_button = ttk.Button(toolbar, text=self.theme_switch_icon(), width=3, command=self.toggle_theme, style="Icon.TButton")
        self.theme_button.pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Settings", command=lambda: webbrowser.open(APP_DIR.as_uri())).pack(side=tk.RIGHT, padx=(6, 4))
        ttk.Button(toolbar, text="Shortcuts  F1", command=self.show_shortcuts).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(toolbar, text="Refresh  Ctrl+R", command=self.refresh, style="Accent.TButton").pack(side=tk.RIGHT, padx=(0, 6))
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.daily_tab = ScrollableFrame(self.notebook, max_width=880)
        self.brief_tab = ttk.Frame(self.notebook, padding=(24, 28), style="Brief.TFrame")
        self.chat_tab = ttk.Frame(self.notebook, padding=(24, 28), style="Brief.TFrame")
        self.notebook.add(self.brief_tab, text="Briefings")
        self.notebook.add(self.daily_tab, text="Tech & AI · Daily News")
        self.notebook.add(self.chat_tab, text="Ask the News Desk")
        self.brief_tab.rowconfigure(0, weight=1)
        self.brief_tab.columnconfigure(0, weight=1)
        brief_reader = ttk.Frame(self.brief_tab, width=760, style="Brief.TFrame")
        brief_reader.grid(row=0, column=0, sticky="ns")
        brief_reader.grid_propagate(False)
        buttons = ttk.Frame(brief_reader, style="Brief.TFrame")
        buttons.pack(fill=tk.X)
        ttk.Label(buttons, text="Briefing", style="BriefTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(buttons, text="7-day brief", command=lambda: self.generate_brief(7), style="Small.TButton").pack(side=tk.RIGHT)
        ttk.Button(buttons, text="24-hour brief", command=lambda: self.generate_brief(1), style="SmallAccent.TButton").pack(side=tk.RIGHT, padx=6)
        self.brief_status = tk.StringVar(value="Briefs use a rolling, exact 24-hour or 7-day window ending when you press the button.")
        ttk.Label(brief_reader, textvariable=self.brief_status, style="Muted.TLabel").pack(anchor=tk.W, pady=(8, 12))
        self.brief_text = tk.Text(brief_reader, wrap=tk.WORD, state=tk.DISABLED, font=("Georgia", 12), padx=22, pady=20, spacing1=2, spacing3=5, bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["text"], relief=tk.FLAT, highlightthickness=1, highlightbackground=COLORS["card_border"], highlightcolor=COLORS["focus"])
        self.brief_text.pack(fill=tk.BOTH, expand=True)
        base_font = tkfont.Font(font=self.brief_text["font"])
        bold_font = base_font.copy()
        bold_font.configure(weight="bold")
        self.brief_text.tag_configure("bold", font=bold_font)
        self.brief_text.tag_configure("code", font=("Cascadia Mono", 10))
        self.brief_text.tag_configure("h1", font=("Georgia", 22, "bold"), spacing1=20, spacing3=10)
        self.brief_text.tag_configure("h2", font=("Georgia", 17, "bold"), spacing1=16, spacing3=7)
        self.brief_text.tag_configure("h3", font=("Georgia", 14, "bold"), spacing1=12, spacing3=5)
        self.brief_text.tag_configure("list0", lmargin1=18, lmargin2=40, spacing1=2, spacing3=2)
        self.brief_text.tag_configure("list1", lmargin1=40, lmargin2=62, spacing1=2, spacing3=2)
        self.brief_text.tag_configure("list2", lmargin1=62, lmargin2=84, spacing1=2, spacing3=2)
        self.brief_text.tag_configure("link", foreground=COLORS["accent"], underline=True)

        self.chat_tab.rowconfigure(0, weight=1)
        self.chat_tab.columnconfigure(0, weight=1)
        chat_reader = ttk.Frame(self.chat_tab, width=760, style="Brief.TFrame")
        chat_reader.grid(row=0, column=0, sticky="ns")
        chat_reader.grid_propagate(False)
        chat_header = ttk.Frame(chat_reader, style="Brief.TFrame")
        chat_header.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(chat_header, text="Ask the News Desk", style="BriefTitle.TLabel").pack(side=tk.LEFT)
        scope = ttk.Combobox(chat_header, textvariable=self.chat_scope, values=("24 hours", "7 days", "31 days"), state="readonly", width=10)
        scope.pack(side=tk.RIGHT)
        ttk.Label(chat_header, text="Search window", style="Muted.TLabel").pack(side=tk.RIGHT, padx=(0, 7))
        self.chat_text = tk.Text(chat_reader, wrap=tk.WORD, state=tk.DISABLED, font=("Georgia", 11), padx=22, pady=18, spacing1=2, spacing3=5, bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["text"], relief=tk.FLAT, highlightthickness=1, highlightbackground=COLORS["card_border"], highlightcolor=COLORS["focus"])
        self.chat_text.pack(fill=tk.BOTH, expand=True)
        self.chat_text.tag_configure("user_label", font=("Segoe UI", 9, "bold"), foreground=COLORS["accent"], spacing1=12, spacing3=4)
        self.chat_text.tag_configure("assistant_label", font=("Segoe UI", 9, "bold"), foreground=COLORS["text"], spacing1=12, spacing3=4)
        self.chat_text.tag_configure("chat_body", font=("Georgia", 11), foreground=COLORS["text"], spacing3=6)
        self.chat_text.tag_configure("chat_meta", font=("Segoe UI", 8), foreground=COLORS["muted"], spacing1=4, spacing3=4)
        self.chat_text.tag_configure("chat_link", font=("Segoe UI", 9, "underline"), foreground=COLORS["accent"])
        suggestions = ttk.Frame(chat_reader, style="Brief.TFrame")
        suggestions.pack(fill=tk.X, pady=(9, 7))
        ttk.Button(suggestions, text="What changed today?", command=lambda: self.ask_suggested_question("What changed in AI and tech during the last 24 hours?"), style="Small.TButton").pack(side=tk.LEFT)
        ttk.Button(suggestions, text="This week's themes", command=lambda: self.ask_suggested_question("What are the strongest AI and tech themes this week?"), style="Small.TButton").pack(side=tk.LEFT, padx=6)
        ttk.Button(suggestions, text="Latest AI news", command=lambda: self.ask_suggested_question("Fetch the latest AI news and tell me what matters."), style="Small.TButton").pack(side=tk.LEFT)
        composer = ttk.Frame(chat_reader, style="Brief.TFrame")
        composer.pack(fill=tk.X)
        self.chat_entry = ttk.Entry(composer, textvariable=self.chat_question)
        self.chat_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.chat_send = ttk.Button(composer, text="Ask", command=self.submit_chat_question, style="Accent.TButton")
        self.chat_send.pack(side=tk.RIGHT, padx=(7, 0))
        self.chat_entry.bind("<Return>", lambda _: self.submit_chat_question())
        self.append_chat_message("News Desk", "Ask about the articles in your archive, request a 24-hour or 7-day briefing, or say ‘latest’ to refresh sources before answering.")
        ttk.Label(self, textvariable=self.status).pack(anchor=tk.E, pady=(5, 0))
        self.search.trace_add("write", lambda *_: self.render_cards())
        self.root.bind("<Control-r>", lambda _: self.refresh())
        self.root.bind("<Control-1>", lambda _: self.notebook.select(self.brief_tab))
        self.root.bind("<Control-2>", lambda _: self.notebook.select(self.daily_tab))
        self.root.bind("<Control-3>", lambda _: self.notebook.select(self.chat_tab))
        self.root.bind("<Control-d>", lambda _: self.generate_brief(1))
        self.root.bind("<Control-Shift-D>", lambda _: self.generate_brief(7))
        self.root.bind("<Control-f>", lambda _: self.focus_search())
        self.root.bind("<F1>", lambda _: self.show_shortcuts())
        self.root.bind("<Map>", self.apply_titlebar_theme_after_map, add="+")

    def load_history(self) -> None:
        data = load_json(HISTORY_FILE, [])
        self.articles = [Article(section=item.get("section", "Tech & AI"), **item) for item in data if isinstance(item, dict) and "section" not in item] if isinstance(data, list) else []
        if isinstance(data, list):
            self.articles += [Article(**item) for item in data if isinstance(item, dict) and "section" in item]
        self.render_cards()

    def append_chat_message(self, role: str, text: str, citations: list[Article] | None = None, meta: str = "") -> None:
        self.chat_text.configure(state=tk.NORMAL)
        role_tag = "user_label" if role == "You" else "assistant_label"
        self.chat_text.insert(tk.END, f"{role}\n", role_tag)
        self.chat_text.insert(tk.END, text.strip() + "\n", "chat_body")
        if citations:
            self.chat_text.insert(tk.END, "Sources\n", "chat_meta")
            for article in citations:
                tag = f"chat_link_{len(getattr(self, 'chat_link_targets', {}))}"
                if not hasattr(self, "chat_link_targets"):
                    self.chat_link_targets = {}
                self.chat_link_targets[tag] = article.url
                label = f"{article.source} · {article.title}\n"
                self.chat_text.insert(tk.END, label, ("chat_link", tag))
                self.chat_text.tag_bind(tag, "<Button-1>", lambda _, url=article.url: webbrowser.open(url))
                self.chat_text.tag_bind(tag, "<Enter>", lambda _: self.chat_text.configure(cursor="hand2"))
                self.chat_text.tag_bind(tag, "<Leave>", lambda _: self.chat_text.configure(cursor=""))
        if meta:
            self.chat_text.insert(tk.END, meta.strip() + "\n", "chat_meta")
        self.chat_text.insert(tk.END, "\n")
        self.chat_text.configure(state=tk.DISABLED)
        self.chat_text.see(tk.END)

    def ask_suggested_question(self, question: str) -> None:
        if self.chat_busy:
            return
        self.chat_question.set(question)
        self.submit_chat_question()

    def set_chat_busy(self, busy: bool) -> None:
        self.chat_busy = busy
        self.chat_send.configure(state=tk.DISABLED if busy else tk.NORMAL)
        self.chat_entry.configure(state=tk.DISABLED if busy else tk.NORMAL)
        if not busy:
            self.chat_entry.focus_set()

    def submit_chat_question(self) -> str:
        question = self.chat_question.get().strip()
        if not question or self.chat_busy:
            return "break"
        self.chat_question.set("")
        self.append_chat_message("You", question)
        self.chat_history.append({"role": "user", "text": question})
        lowered = question.lower()
        if lowered == "/refresh":
            self.set_chat_busy(True)
            self.append_chat_message("News Desk", "Refreshing the configured sources now.")
            self.refresh(self.finish_chat_refresh_command)
            return "break"
        brief_command = re.fullmatch(r"/brief\s+(24h|24-hour|7d|7-day)", lowered)
        natural_brief = re.search(r"\b(?:generate|make|create)\b.*\bbrief(?:ing)?\b", lowered)
        if brief_command or natural_brief:
            if brief_command:
                days = 1 if brief_command.group(1).startswith("24") else 7
            else:
                days = 7 if any(phrase in lowered for phrase in ("7-day", "7 day", "week", "weekly")) else 1
            label = "24-hour" if days == 1 else "7-day"
            self.append_chat_message("News Desk", f"Generating the {label} briefing in the Briefings tab.")
            self.generate_brief(days)
            return "break"
        self.set_chat_busy(True)
        if any(word in lowered for word in ("latest", "refresh", "fetch")):
            self.append_chat_message("News Desk", "Refreshing sources before answering your question.")
            self.refresh(lambda: self.start_chat_answer(question))
        else:
            self.start_chat_answer(question)
        return "break"

    def finish_chat_refresh_command(self) -> None:
        self.append_chat_message("News Desk", f"Refresh complete. The archive now contains {len(self.articles)} articles from the last 31 days.", meta=f"Updated {display_time(utcnow().isoformat())}")
        self.chat_history.append({"role": "assistant", "text": "The requested source refresh completed."})
        self.set_chat_busy(False)

    def start_chat_answer(self, question: str) -> None:
        days = chat_scope_days(question, self.chat_scope.get())
        lowered = question.lower()
        if "compare" in lowered and any(phrase in lowered for phrase in ("last week", "previous week")):
            days = 14
        end = utcnow()
        start = end - timedelta(days=days)
        comparison = "None requested"
        if days == 14 and "compare" in lowered:
            boundary = end - timedelta(days=7)
            recent_articles, recent_count = search_article_context(self.articles, question, boundary, end, limit=7)
            previous_articles, previous_count = search_article_context(self.articles, question, start, boundary, limit=7)
            selected = list(dict.fromkeys(article.url for article in recent_articles + previous_articles))
            article_by_url = {article.url: article for article in recent_articles + previous_articles}
            selected = [article_by_url[url] for url in selected]
            matching_count = recent_count + previous_count
            comparison = f"most recent 7 days={recent_count} matching articles; previous 7 days={previous_count} matching articles"
        else:
            selected, matching_count = search_article_context(self.articles, question, start, end)
        briefing_context = search_briefing_context(self.briefings, question)
        if not selected and briefing_context:
            briefing_urls = {
                url
                for briefing in briefing_context
                for url in re.findall(r"\]\((https?://[^)]+)\)", briefing.get("markdown", ""))
            }
            selected = [article for article in self.articles if article.url in briefing_urls][:14]
            matching_count = len(selected)
        if not selected:
            previous_urls = next(
                (turn.get("article_urls", []) for turn in reversed(self.chat_history) if turn.get("role") == "assistant" and turn.get("article_urls")),
                [],
            )
            selected = [article for article in self.articles if article.url in previous_urls][:14]
            matching_count = len(selected)
        if not selected:
            self.append_chat_message("News Desk", "I could not find article evidence matching that question in the selected time window.", meta=f"Searched {start.astimezone():%d.%m.%Y %H:%M}–{end.astimezone():%d.%m.%Y %H:%M}")
            self.chat_history.append({"role": "assistant", "text": "No matching article evidence was found."})
            self.set_chat_busy(False)
            return
        prompt = build_chat_prompt(question, selected, briefing_context, start, end, matching_count, self.chat_history, comparison)
        threading.Thread(target=self._run_chat_answer, args=(prompt, selected, start, end, matching_count), daemon=True).start()

    def _run_chat_answer(self, prompt: str, articles: list[Article], start: datetime, end: datetime, matching_count: int) -> None:
        try:
            raw = ask_ollama(prompt, self.settings.get("ollama_model", "qwen3:8b"), chat_schema_for(articles))
            data = json.loads(raw)
            answer = data.get("answer", "").strip()
            if not answer:
                raise RuntimeError("The local model returned an empty answer.")
            article_map = {f"A{index:02}": article for index, article in enumerate(articles, 1)}
            citations = []
            for article_id in data.get("article_ids", []):
                article = article_map.get(article_id)
                if article is not None and article not in citations:
                    citations.append(article)
            caveat = data.get("caveat", "").strip()
            self.root.after(0, lambda: self.finish_chat_answer(answer, citations, caveat, start, end, matching_count))
        except (RuntimeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            self.root.after(0, lambda message=str(exc): self.chat_answer_error(message))

    def finish_chat_answer(self, answer: str, citations: list[Article], caveat: str, start: datetime, end: datetime, matching_count: int) -> None:
        meta = f"Window {start.astimezone():%d.%m.%Y %H:%M}–{end.astimezone():%d.%m.%Y %H:%M} · {matching_count} matching articles"
        if caveat:
            meta += f"\nLimit: {caveat}"
        self.append_chat_message("News Desk", answer, citations, meta)
        self.chat_history.append({"role": "assistant", "text": answer, "article_urls": [article.url for article in citations]})
        self.chat_history = self.chat_history[-12:]
        self.set_chat_busy(False)

    def chat_answer_error(self, message: str) -> None:
        self.append_chat_message("News Desk", "I could not complete that answer.", meta=message)
        self.set_chat_busy(False)

    def refresh(self, on_complete: Callable[[], None] | None = None) -> None:
        if on_complete is not None:
            self._refresh_callbacks.append(on_complete)
        if self.refreshing:
            return
        self.refreshing = True
        self.status.set("Fetching sources…")
        threading.Thread(target=self._fetch_all, daemon=True).start()

    def _fetch_all(self) -> None:
        collected, errors = [], []
        source_cache = load_source_cache()
        try:
            articles = fetch_hacker_news()
            collected.extend(articles)
            source_cache["Hacker News"] = {"fetched_at": utcnow().isoformat(), "articles": [asdict(article) for article in articles]}
        except Exception as exc:
            fallback = cached_articles(source_cache, "Hacker News")
            if fallback:
                collected.extend(fallback)
                errors.append("Hacker News: offline; using cached articles")
            else:
                errors.append(f"Hacker News: {exc}")
        for source in load_sources():
            try:
                if source.get("type") == "rss":
                    articles = fetch_rss(source)
                    collected.extend(articles)
                    source_cache[source["name"]] = {"fetched_at": utcnow().isoformat(), "articles": [asdict(article) for article in articles]}
            except Exception as exc:
                source_name = source.get("name", "RSS")
                fallback = cached_articles(source_cache, source_name)
                if fallback:
                    collected.extend(fallback)
                    errors.append(f"{source_name}: offline; using cached articles")
                else:
                    errors.append(f"{source_name}: {exc}")
        SOURCE_CACHE_FILE.write_text(json.dumps(source_cache, indent=2), encoding="utf-8")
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
        self.refreshing = False
        callbacks, self._refresh_callbacks = self._refresh_callbacks, []
        for callback in callbacks:
            callback()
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
        header.pack(fill=tk.X, pady=(12, 18))
        now = datetime.now()
        ttk.Label(header, text=f"{now:%A}, {now.day}.{now.month}.{now.year}", style="Muted.TLabel").pack(anchor=tk.W)
        ttk.Label(header, text="Daily pulse", style="Section.TLabel").pack(anchor=tk.W)
        ttk.Label(header, text="A concise view of the newest Tech & AI reporting, ordered by when it reached your desk.", style="Muted.TLabel").pack(anchor=tk.W, pady=(3, 14))
        controls = ttk.Frame(header, style="Content.TFrame")
        controls.pack(fill=tk.X)
        ttk.Button(controls, text="Write notes", command=self.enrich_descriptions, style="SmallAccent.TButton").pack(side=tk.RIGHT)
        ttk.Button(controls, text="Clear", command=lambda: self.search.set(""), style="Small.TButton").pack(side=tk.RIGHT, padx=6)
        search = ttk.Entry(controls, textvariable=self.search)
        search.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Separator(self.daily_tab.inner).pack(fill=tk.X)
        for article in self.current_articles()[:120]:
            card = tk.Frame(self.daily_tab.inner, bg=COLORS["app"], padx=2, pady=17)
            card.pack(fill=tk.X)
            tk.Label(card, text=article.source.upper(), bg=COLORS["app"], fg=COLORS["accent"], font=("Segoe UI", 8, "bold")).pack(anchor=tk.W)
            title = tk.Label(card, text=article.title, bg=COLORS["app"], fg=COLORS["text"], font=("Georgia", 15, "bold"), cursor="hand2", wraplength=800, justify=tk.LEFT)
            title.pack(anchor=tk.W, pady=(5, 0))
            title.bind("<Button-1>", lambda _, url=article.url: webbrowser.open(url))
            description = article.daily_note or article.description or "No description supplied by this source."
            tk.Label(card, text=description, bg=COLORS["app"], fg=COLORS["muted"], font=("Georgia", 11), wraplength=800, justify=tk.LEFT).pack(anchor=tk.W, pady=(7, 11))
            footer = tk.Frame(card, bg=COLORS["app"])
            footer.pack(fill=tk.X)
            signal = f" · {article.score} points · {article.comments} comments" if article.source == "Hacker News" else ""
            author = f" · {article.author}" if article.author else ""
            tk.Label(footer, text=f"{article.source}{author} · {display_time(article.published or article.discovered_at)}{signal}", bg=COLORS["app"], fg=COLORS["muted"], font=("Segoe UI", 9)).pack(side=tk.LEFT)
            tk.Frame(self.daily_tab.inner, height=1, bg=COLORS["card_border"]).pack(fill=tk.X)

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
        messagebox.showinfo("Keyboard shortcuts", "Ctrl+R   Refresh sources\nCtrl+1   Briefings tab\nCtrl+2   Daily News tab\nCtrl+3   Ask the News Desk tab\nCtrl+D   Generate 24-hour briefing\nCtrl+Shift+D   Generate 7-day briefing\nCtrl+F   Search daily news\nF1   Show this help")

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
        limit = 24 if days == 1 else 36
        selected_articles = select_briefing_articles(articles, limit)
        prompt = build_briefing_prompt(window, selected_articles)
        try:
            raw_result = ask_ollama(prompt, self.settings.get("ollama_model", "qwen3:8b"), briefing_schema_for(selected_articles))
            result = briefing_json_to_markdown(raw_result, selected_articles)
            if not valid_briefing_markdown(result):
                raise RuntimeError("The local model returned an incomplete briefing. Please generate it again.")
            self.root.after(0, lambda: self._show_brief(result, f"{window.title()} briefing · {len(articles)} articles", window))
        except (RuntimeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            self.root.after(0, lambda: self._brief_error(str(exc)))

    def _show_brief(self, text: str, status: str, window: str = "") -> None:
        self.brief_text.configure(state=tk.NORMAL)
        self.brief_text.delete("1.0", tk.END)
        self.link_targets = {}
        self.insert_markdown(text)
        self.brief_text.configure(state=tk.DISABLED)
        self.brief_status.set(status)
        if window:
            self.briefings.insert(0, {"generated_at": utcnow().isoformat(), "window": window, "status": status, "markdown": text})
            self.briefings = self.briefings[:30]
            BRIEFINGS_FILE.write_text(json.dumps(self.briefings, indent=2), encoding="utf-8")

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
