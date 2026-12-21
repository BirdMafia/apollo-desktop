"""Start Apollo.

    python -m apollo            tray app with voice (normal use)
    python -m apollo --window   same, with the chat window open
    python -m apollo --text     chat in this terminal, no voice (for testing)
    python -m apollo --set-key  save your API key in Windows Credential Manager
    python -m apollo --check    make sure the API sign-in works (costs a fraction of a cent)
    python -m apollo --spending show this month's API spending
    python -m apollo --import-chatgpt export.zip [--sort]
                                import your ChatGPT history into the memory vault
"""

from __future__ import annotations

import argparse
import sys


def run_text_mode() -> None:
    from .app import build_core, describe
    from .brain import friendly_error
    from .config import load_settings

    settings = load_settings()
    brain, reminders, _meter = build_core(
        settings,
        on_reminder=lambda r: print(f"\n[Reminder] {r['message']}\n> ", end=""),
        on_status=lambda s: print(f"  ... {s}"),
    )
    reminders.start()
    print(f"{settings.assistant_name} text mode. Type 'quit' to exit, 'reset' to start a new conversation.")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("quit", "exit"):
            break
        if text.lower() == "reset":
            brain.reset()
            continue
        if not text:
            continue
        try:
            reply = brain.ask(text, spoken=False)
        except Exception as exc:
            print(friendly_error(exc))
            continue
        print(f"\n{reply.text}\n  [{describe(reply)}]{' ' + reply.notice if reply.notice else ''}\n")


def run_check() -> int:
    from .app import make_client
    from .models import HAIKU

    try:
        client = make_client()
        response = client.messages.create(
            model=HAIKU.model,
            max_tokens=200,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": "Reply with exactly: Apollo is connected."}],
        )
    except Exception as exc:
        from .brain import friendly_error

        print(f"Not working yet: {friendly_error(exc)}\n({type(exc).__name__}: {exc})")
        return 1
    text = "".join(b.text for b in response.content if b.type == "text")
    print(text or "Connected.")
    return 0


def import_chatgpt(path: str, sort: bool) -> int:
    from pathlib import Path

    from .app import make_client
    from .config import load_settings
    from .models import HAIKU
    from .spend import SpendMeter
    from .vault import Vault, import_chatgpt as do_import

    settings = load_settings()
    vault = Vault(settings.resolved_vault_dir(), settings.spaces)
    classify = None
    if sort:
        from .config import data_dir

        client = make_client()
        meter = SpendMeter(data_dir() / "spending.json", settings.soft_limit, settings.hard_limit, settings.monthly_budget)
        choices = ", ".join(vault.spaces)

        def classify(title: str, text: str) -> str:
            response = client.messages.create(
                model=HAIKU.model,
                max_tokens=600,
                output_config={"effort": "low"},
                system=(
                    f"Sort a chat into one of these spaces: {choices}. Business: work, money-making, clients, "
                    "side businesses, career. Private: health, relationships, family, finances, anything "
                    "sensitive. Personal: everything else (hobbies, fun, learning, everyday questions). "
                    "Reply with the space name only."
                ),
                messages=[{"role": "user", "content": f"Title: {title}\n\n{text}"}],
            )
            meter.record(response.model, response.usage)
            answer = "".join(b.text for b in response.content if b.type == "text").strip()
            print(f"  {answer:<9} {title}")
            return answer

    counts = do_import(vault, Path(path).expanduser(), classify)
    total = sum(counts.values())
    where = ", ".join(f"{n} to {space}" for space, n in sorted(counts.items()))
    print(f"Imported {total} conversations ({where}) into {vault.root / 'Imported'}.")
    return 0


def set_key() -> int:
    import getpass

    import keyring

    from .app import KEYRING_SERVICE, KEYRING_USER

    print("Paste your Claude API key (from platform.claude.com > API keys). It won't be shown.")
    key = getpass.getpass("API key: ").strip()
    if not key.startswith("sk-ant-"):
        print("That doesn't look like a Claude API key (they start with sk-ant-). Nothing saved.")
        return 1
    keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
    print("Saved in Windows Credential Manager. Run: python -m apollo --check")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="apollo", description="Apollo desktop assistant")
    parser.add_argument("--text", action="store_true", help="chat in the terminal without voice")
    parser.add_argument("--window", action="store_true", help="open the chat window on start")
    parser.add_argument("--check", action="store_true", help="test the API sign-in")
    parser.add_argument("--set-key", action="store_true", help="save your API key securely on this PC")
    parser.add_argument("--import-chatgpt", metavar="EXPORT", help="import a ChatGPT data export (.zip or conversations.json)")
    parser.add_argument("--sort", action="store_true", help="with --import-chatgpt: sort chats into spaces using Haiku")
    parser.add_argument("--spending", action="store_true", help="show this month's spending")
    args = parser.parse_args(argv)

    if args.import_chatgpt:
        return import_chatgpt(args.import_chatgpt, args.sort)
    if args.set_key:
        return set_key()
    if args.check:
        return run_check()
    if args.spending:
        from .app import build_core
        from .config import load_settings

        _brain, _rem, meter = build_core(load_settings())
        print(meter.summary())
        return 0
    if args.text:
        run_text_mode()
        return 0

    from .app import ApolloApp

    ApolloApp().run(show_window=args.window)
    return 0


if __name__ == "__main__":
    sys.exit(main())
