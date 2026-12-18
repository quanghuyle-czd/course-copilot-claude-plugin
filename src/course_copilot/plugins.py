"""Claude Code plugins installed on this machine, where shared libraries and kits are published.

The tool only reads Claude Code's list of installed plugins to find their folders. Anything
unexpected in that list means no plugins are found, never an error, and every caller also
accepts folders named in an environment variable instead.
"""

import json
import os
from pathlib import Path


def _claude_dir() -> Path:
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path.home() / ".claude"


def _applies_here(entry: dict, here: Path) -> bool:
    """A plugin installed for one project only applies inside that project."""
    project = entry.get("projectPath")
    if entry.get("scope") in ("project", "local") and isinstance(project, str):
        try:
            return here.is_relative_to(Path(project).resolve())
        except OSError:
            return False
    return True


def installed_plugin_folders(here: Path | None = None) -> list[Path]:
    """Install folders of the Claude Code plugins installed for `here` (the current folder), or none if they cannot be read."""
    here = (here or Path.cwd()).resolve()
    try:
        data = json.loads((_claude_dir() / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
        entries = [entry for installs in data["plugins"].values() for entry in installs]
        return [Path(entry["installPath"]) for entry in entries
                if isinstance(entry.get("installPath"), str) and _applies_here(entry, here)]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def configured_folders(env: str) -> list[Path] | None:
    """Folders listed in `env`, separated like PATH, or None when it is unset. Set to nothing, it is an empty list."""
    configured = os.environ.get(env)
    if configured is None:
        return None
    return [Path(part) for part in configured.split(os.pathsep) if part.strip()]
