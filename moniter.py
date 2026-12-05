"""Site watcher: checks a web page and sends a Telegram message when it changes.

Config comes from environment variables (set in the GitHub workflow):
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID  -> GitHub Secrets
  SITE_URL                              -> page to watch
  CSS_SELECTOR (optional)               -> e.g. ".product-card" to track a list of items.
                                           Leave empty to just detect "page changed".
"""
import hashlib
import json
import os
from pathlib import Path

import requests
from bs4 import BeautifulSoup

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
URL = os.environ["SITE_URL"]
SELECTOR = os.environ.get("CSS_SELECTOR", "").strip()

STATE_FILE = Path("state.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SiteWatcherBot/1.0)"}
ALERT_AFTER_FAILS = 3  # only warn after this many failed checks in a row


def send(text: str) -> None:
    """Send a Telegram message (split if longer than Telegram's 4096-char limit)."""
    for i in range(0, len(text), 4000):
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={
                "chat_id": CHAT_ID,
                "text": text[i : i + 4000],
                "disable_web_page_preview": True,
            },
            timeout=20,
        )
        r.raise_for_status()


def fetch_items() -> list[str]:
    """Download the page and return the list of things to compare."""
    r = requests.get(URL, headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    if SELECTOR:
        nodes = soup.select(SELECTOR)
        items = [" ".join(n.get_text(" ", strip=True).split()) for n in nodes]
        items = [i for i in items if i]
        if not items:
            raise RuntimeError(
                f"CSS selector '{SELECTOR}' matched nothing "
                "(wrong selector, or the page is built by JavaScript)"
            )
        return items

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ", strip=True).split())
    return [hashlib.sha1(text.encode()).hexdigest()]


def load_state() -> dict:
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False))


def main() -> None:
    state = load_state()

    try:
        items = fetch_items()
    except Exception as e:  # network error, blocked, bad selector, ...
        fails = state.get("fails", 0) + 1
        state["fails"] = fails
        save_state(state)
        print(f"Check failed ({fails}): {e}")
        if fails == ALERT_AFTER_FAILS:
            send(f"⚠️ Problem checking {URL}\n{fails} failed checks in a row.\n{e}")
        return

    old = state.get("items")
    if old is None:
        what = f"{len(items)} item(s)" if SELECTOR else "the page"
        send(f"✅ Monitoring started for {URL}\nTracking {what}.")
    else:
        old_set, new_set = set(old), set(items)
        added = [i for i in items if i not in old_set]
        removed = [i for i in old if i not in new_set]

        if added or removed:
            if not SELECTOR:
                send(f"🔔 Page changed: {URL}")
            else:
                lines = [f"🔔 Change detected: {URL}"]
                if added:
                    lines += ["", "➕ New / changed:"] + [f"• {i[:250]}" for i in added[:20]]
                    if len(added) > 20:
                        lines.append(f"…and {len(added) - 20} more")
                if removed:
                    lines += ["", "➖ Removed / old version:"] + [f"• {i[:250]}" for i in removed[:20]]
                    if len(removed) > 20:
                        lines.append(f"…and {len(removed) - 20} more")
                send("\n".join(lines))
        else:
            print("No changes.")

    state["items"] = items
    state["fails"] = 0
    save_state(state)


if __name__ == "__main__":
    main()
