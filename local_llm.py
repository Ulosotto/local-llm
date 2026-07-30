"""A dependency-free interactive client for a locally running Ollama server."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


BASE_URL = "http://127.0.0.1:11434"


def request(path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        f"{BASE_URL}{path}", data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as response:
            return json.load(response)
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "Cannot reach Ollama at http://127.0.0.1:11434. Install and start Ollama first."
        ) from exc


def list_models(_: argparse.Namespace) -> None:
    models = request("/api/tags").get("models", [])
    if not models:
        print("No models installed. Try: py -m local_llm pull qwen3:8b")
        return
    for model in models:
        size_gb = model.get("size", 0) / 1024**3
        print(f"{model['name']:<30} {size_gb:>5.1f} GB")


def pull(args: argparse.Namespace) -> None:
    print(f"Downloading {args.model}...")
    request("/api/pull", {"name": args.model, "stream": False})
    print("Ready.")


def status(_: argparse.Namespace) -> None:
    running = request("/api/ps").get("models", [])
    if not running:
        print("Ollama is running; no model is currently loaded.")
        return
    for model in running:
        print(f"{model['name']} ({model.get('size_vram', 0) / 1024**3:.1f} GB VRAM loaded)")


def chat(args: argparse.Namespace) -> None:
    model, system, messages = args.model, args.system, []
    print(f"Local chat — {model}. Type /help for commands.")
    while True:
        try:
            prompt = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return
        if not prompt:
            continue
        if prompt == "/exit":
            return
        if prompt == "/help":
            print("/model NAME  /system TEXT  /clear  /exit")
            continue
        if prompt == "/clear":
            messages.clear()
            print("Conversation cleared.")
            continue
        if prompt.startswith("/model "):
            model = prompt[7:].strip()
            print(f"Model: {model}")
            continue
        if prompt.startswith("/system "):
            system = prompt[8:].strip()
            print("System prompt updated.")
            continue
        messages.append({"role": "user", "content": prompt})
        payload = {"model": model, "messages": messages, "stream": False}
        if system:
            payload["messages"] = [{"role": "system", "content": system}] + messages
        try:
            answer = request("/api/chat", payload)["message"]["content"]
        except RuntimeError as exc:
            print(f"error> {exc}")
            messages.pop()
            continue
        print(f"\nassistant> {answer}")
        messages.append({"role": "assistant", "content": answer})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("models", help="list installed models").set_defaults(func=list_models)
    sub.add_parser("status", help="show loaded models").set_defaults(func=status)
    pull_parser = sub.add_parser("pull", help="download a model")
    pull_parser.add_argument("model")
    pull_parser.set_defaults(func=pull)
    chat_parser = sub.add_parser("chat", help="start an interactive chat")
    chat_parser.add_argument("--model", default="qwen3:8b")
    chat_parser.add_argument("--system", default="")
    chat_parser.set_defaults(func=chat)
    args = parser.parse_args()
    try:
        args.func(args)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()

