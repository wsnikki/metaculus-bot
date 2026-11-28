"""Secrets: read from the environment (GitHub Actions) or the macOS Keychain (this Mac). Never from a file.

`load` puts each required secret into this process's environment, where the Metaculus and OpenRouter libraries look
for it, and stops with one instruction line per missing secret. AskNews is optional (`load_asknews`): without it the
bot reads news through the web-search call only. Nothing is printed or written to disk.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

# Environment name -> Keychain services to try, first match wins.
REQUIRED = {
    "METACULUS_TOKEN": ("metaculus-bot-token",),
    # The key Metaculus sends with its donated credits is stored on its own, so her shared key is untouched.
    "OPENROUTER_API_KEY": ("metaculus-bot-openrouter-key", "openrouter-api-key"),
}
# AskNews is optional: free bot-maker access was refused for Fall 2026 (applications reopen 1 Jan 2027).
# Either a client id and secret, or one API key.
ASKNEWS_PAIR = {"ASKNEWS_CLIENT_ID": "asknews-client-id", "ASKNEWS_SECRET": "asknews-secret"}
ASKNEWS_API_KEY = "ASKNEWS_API_KEY"
ASKNEWS_API_KEY_SERVICE = "asknews-api-key"
PLACEHOLDERS = {"", "REPLACE_ME", "1234567890", "your-token-here", "your-api-key-here"}


def _from_keychain(service: str) -> str | None:
    if not shutil.which("security"):
        return None
    found = subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                           capture_output=True, text=True)
    value = found.stdout.strip()
    return value if found.returncode == 0 and value else None


def _lookup(env_name: str, services: tuple[str, ...]) -> str | None:
    value = os.environ.get(env_name, "").strip()
    if value not in PLACEHOLDERS:
        return value
    for service in services:
        value = _from_keychain(service)
        if value:
            return value
    return None


def instruction(env_name: str, service: str) -> str:
    """The one line that tells her how to add a missing secret."""
    if os.environ.get("GITHUB_ACTIONS"):
        return (f"Missing secret {env_name}: add it in the GitHub repository under Settings, Secrets and variables, "
                f"Actions, New repository secret.")
    return (f"Missing secret {service}: run this in Terminal and paste the value when asked: "
            f'security add-generic-password -U -s {service} -a "$USER" -w')


def missing(names=REQUIRED) -> list[str]:
    """Load every required secret that can be found into the environment; return an instruction for each one that cannot."""
    problems = []
    for env_name in names:
        services = REQUIRED[env_name]
        value = _lookup(env_name, services)
        if value:
            os.environ[env_name] = value
        else:
            problems.append(instruction(env_name, services[-1]))
    return problems


def load_asknews() -> bool:
    """Put AskNews credentials into the environment if they exist; True when AskNews can be used."""
    api_key = _lookup(ASKNEWS_API_KEY, (ASKNEWS_API_KEY_SERVICE,))
    if api_key:
        os.environ[ASKNEWS_API_KEY] = api_key
        return True
    pair = {env_name: _lookup(env_name, (service,)) for env_name, service in ASKNEWS_PAIR.items()}
    if not all(pair.values()):
        return False
    os.environ.update(pair)
    return True


def load(names=REQUIRED) -> None:
    problems = missing(names)
    if problems:
        sys.exit("\n".join(problems))
