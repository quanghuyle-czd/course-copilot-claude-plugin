"""Shared libraries: curated references that a team publishes and everyone reads, but nobody edits in place.

A shared library is a folder of reference folders laid out exactly like a person's own
library, plus a `library.yaml` at its root naming it. It is published from a git repo of its
own, usually as a Claude Code plugin, so installing or updating the plugin brings it to
every machine. The tool searches it alongside the person's own library and never writes to
it: changes are made in a checkout of its repo (`course refs share`) and arrive with the
next update.

Where shared libraries are found, in order:

- `$COURSE_SHARED_REFS`, a list of folders separated like PATH (`:`, or `;` on Windows).
  When it is set, even to nothing, it is the whole list.
- Otherwise, every installed Claude Code plugin whose folder holds a `library.yaml`,
  as listed in Claude Code's `plugins/installed_plugins.json`. Anything unexpected in that
  file means no plugins are found there, never an error.
"""

from dataclasses import dataclass
from pathlib import Path

import yaml

from course_copilot.ids import ID_PATTERN
from course_copilot.plugins import configured_folders, installed_plugin_folders
from course_copilot.refs import RefsError

MARKER = "library.yaml"
ENV = "COURSE_SHARED_REFS"


@dataclass(frozen=True)
class SharedLibrary:
    name: str
    title: str
    path: Path


def read_marker(folder: Path) -> SharedLibrary:
    """The shared library rooted at `folder`, as its library.yaml describes it."""
    path = folder / MARKER
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise RefsError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RefsError(f"{path}: must be a set of `key: value` lines")
    name = str(data.get("name") or "")
    if not ID_PATTERN.match(name):
        raise RefsError(f"{path}: `name` must be lowercase letters, digits and hyphens")
    if name == "own":
        raise RefsError(f"{path}: `own` names a person's own library; choose another name")
    return SharedLibrary(name=name, title=str(data.get("title") or name), path=folder.resolve())


def find_library_root(start: Path) -> Path | None:
    """The shared library checkout that `start` is in, found by its library.yaml."""
    for folder in (start.resolve(), *start.resolve().parents):
        if (folder / MARKER).is_file():
            return folder
    return None


def discover() -> tuple[list[SharedLibrary], list[dict]]:
    """The shared libraries on this machine, and any that were found but could not be read."""
    folders = configured_folders(ENV)
    if folders is None:
        folders = [folder for folder in installed_plugin_folders() if (folder / MARKER).is_file()]
    found: list[SharedLibrary] = []
    problems: list[dict] = []
    for folder in folders:
        try:
            library = read_marker(folder)
        except RefsError as exc:
            problems.append({"path": str(folder), "reason": str(exc)})
            continue
        if any(other.name == library.name for other in found):
            problems.append({"path": str(folder), "reason": f"another shared library is already named '{library.name}'"})
            continue
        found.append(library)
    return found, problems
