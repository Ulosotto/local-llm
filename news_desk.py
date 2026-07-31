"""A small desktop news desk for Hacker News and a personal AI-news feed."""

from __future__ import annotations

import json
import re
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from html import unescape
from pathlib import Path
from tkinter import messagebox, ttk


APP_DIR = Path.home() / ".local-news-desk"
CACHE_FILE = APP_DIR / "articles.json"
SOURCES_FILE = APP_DIR / "sources.json"
HN_API = "https://hacker-news.firebaseio.com/v0"

DEFAULT_SOURCES = [
    {
        "name": "Reuters AI",
        "type": "rss",
        "url": "https://news.google.com/rss/search?q=site%3Areuters.com%2Ftechnology+artificial+intelligence&hl=en-US&gl=US&ceid=US%3Aen",
    }
]


@dataclass
class Article:
    source: str
    title: str
    description: str
    url: str
    published: str = ""
    score: int = 0
    comments: int = 0


def fetch_json(url: str) -> object:
    with urllib.request.urlopen(url, timeout=20) as response:
        return json.load(response)


def fetch_text(url: str) -> str:
    with urllib.request.urlopen(url, timeout=20) as response:
        return response.read().decode("utf-8", errors="replace")


def clean_html(text: str) -> str:
    text = re.sub(r"<[^>]*>", " ", text or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()


def load_sources() -> list[dict]:
    APP_DIR.mkdir(exist_ok=True)
    if not SOURCES_FILE.exists():
        SOURCES_FILE.write_text(json.dumps(DEFAULT_SOURCES, indent=2), encoding="utf-8")
        return DEFAULT_SOURCES
    try:
        return json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return DEFAULT_SOURCES


def fetch_hacker_news(limit: int = 30) -> list[Article]:
    ids = fetch_json(f"{HN_API}/topstories.json")[:limit]
    articles: list[Article] = []
    for item_id in ids:
        item = fetch_json(f"{HN_API}/item/{item_id}.json")
        if not item or item.get("type") != "story" or not item.get("title"):
            continue
        comments = item.get("descendants", 0)
        articles.append(
            Article(
                source="Hacker News",
                title=item["title"],
                description=f"{item.get('score', 0)} points · {comments} comments",
                url=item.get("url") or f"https://news.ycombinator.com/item?id={item_id}",
                published=time.strftime("%Y-%m-%d %H:%M", time.localtime(item.get("time", 0))),
                score=item.get("score", 0),
                comments=comments,
            )
        )
    return articles


def fetch_rss(source: dict, limit: int = 30) -> list[Article]:
    root = ET.fromstring(fetch_text(source["url"]))
    articles: list[Article] = []
    for item in root.findall(".//item")[:limit]:
        title = clean_html(item.findtext("title", ""))
        link = item.findtext("link", "").strip()
        if title and link:
            articles.append(
                Article(
                    source=source["name"],
                    title=title,
                    description=clean_html(item.findtext("description", "")),
                    url=link,
                    published=item.findtext("pubDate", ""),
                )
            )
    return articles


class NewsDesk(ttk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=12)
        self.root = root
        self.articles: list[Article] = []
        self.query = tk.StringVar()
        self.status = tk.StringVar(value="Loading saved articles…")
        self._build()
        self.load_cache()
        self.refresh()

    def _build(self) -> None:
        self.root.title("Local News Desk")
        self.root.minsize(900, 560)
        self.pack(fill=tk.BOTH, expand=True)
        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(toolbar, text="Local News Desk", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Refresh", command=self.refresh).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Open sources folder", command=lambda: webbrowser.open(APP_DIR.as_uri())).pack(side=tk.RIGHT, padx=6)
        search = ttk.Entry(self, textvariable=self.query)
        search.pack(fill=tk.X, pady=(0, 8))
        search.insert(0, "Filter headlines and descriptions…")
        search.bind("<FocusIn>", lambda _: search.delete(0, tk.END) if search.get().startswith("Filter") else None)
        self.query.trace_add("write", lambda *_: self.render())
        columns = ("source", "title", "published", "detail")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        for column, label, width in [("source", "Source", 120), ("title", "Article", 500), ("published", "Published", 180), ("detail", "Signal", 110)]:
            self.tree.heading(column, text=label)
            self.tree.column(column, width=width, anchor=tk.W)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.show_description)
        self.tree.bind("<Double-1>", lambda _: self.open_selected())
        bottom = ttk.Frame(self)
        bottom.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(bottom, text="Open article", command=self.open_selected).pack(side=tk.LEFT)
        ttk.Label(bottom, textvariable=self.status).pack(side=tk.RIGHT)
        self.description = tk.Text(self, height=5, wrap=tk.WORD, state=tk.DISABLED, font=("Segoe UI", 10))
        self.description.pack(fill=tk.X, pady=(8, 0))

    def load_cache(self) -> None:
        try:
            self.articles = [Article(**item) for item in json.loads(CACHE_FILE.read_text(encoding="utf-8"))]
        except (OSError, json.JSONDecodeError, TypeError):
            self.articles = []
        self.render()

    def refresh(self) -> None:
        self.status.set("Fetching sources…")
        threading.Thread(target=self._fetch_all, daemon=True).start()

    def _fetch_all(self) -> None:
        collected: list[Article] = []
        errors: list[str] = []
        try:
            collected.extend(fetch_hacker_news())
        except Exception as exc:  # Keep cached articles usable if a source is down.
            errors.append(f"Hacker News: {exc}")
        for source in load_sources():
            try:
                if source.get("type") == "rss":
                    collected.extend(fetch_rss(source))
            except Exception as exc:
                errors.append(f"{source.get('name', 'RSS')}: {exc}")
        self.root.after(0, lambda: self._finish_refresh(collected, errors))

    def _finish_refresh(self, collected: list[Article], errors: list[str]) -> None:
        if collected:
            self.articles = collected
            CACHE_FILE.write_text(json.dumps([asdict(article) for article in collected], indent=2), encoding="utf-8")
            self.status.set(f"Updated {len(collected)} articles")
            self.render()
        else:
            self.status.set("Could not refresh; showing saved articles")
        if errors:
            messagebox.showwarning("Some sources could not refresh", "\n".join(errors))

    def filtered(self) -> list[Article]:
        term = self.query.get().lower().strip()
        if not term or term.startswith("filter headlines"):
            return self.articles
        return [a for a in self.articles if term in f"{a.title} {a.description} {a.source}".lower()]

    def render(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, article in enumerate(self.filtered()):
            signal = f"{article.score} pts · {article.comments} comments" if article.source == "Hacker News" else "AI news"
            self.tree.insert("", tk.END, iid=str(index), values=(article.source, article.title, article.published, signal))

    def selected(self) -> Article | None:
        selected = self.tree.selection()
        return self.filtered()[int(selected[0])] if selected else None

    def show_description(self, _: object = None) -> None:
        article = self.selected()
        self.description.configure(state=tk.NORMAL)
        self.description.delete("1.0", tk.END)
        if article:
            self.description.insert(tk.END, article.description or "No description supplied by this feed.")
        self.description.configure(state=tk.DISABLED)

    def open_selected(self) -> None:
        article = self.selected()
        if article:
            webbrowser.open(article.url)


if __name__ == "__main__":
    app = tk.Tk()
    NewsDesk(app)
    app.mainloop()
