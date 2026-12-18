"""Kits: files and term calendars that many courses start from, such as an institution's.

A preset gives a course its format. A kit gives it the context it is taught in: required
syllabus sections and policy statements, a department's style, and the dates of
each term. A kit can also carry its own course.yaml and style.md, so a format someone
likes can be saved and reused. Kits are layered over the preset in the order given, each
replacing files the earlier layers wrote.

The tool knows nothing about any institution. A kit is a folder:

    <kit-name>/
        kit.yaml        title and description; the folder's name is the kit's name
        files/          copied into the course as they are laid out here, such as text/integrity-policy.md
        calendars/      one file per term, such as 2026-fall.md: its dates in the metadata block

Kits are found in the own kits folder ($COURSE_KITS_DIR, or ~/.course-copilot/kits), which
`course kit save` writes to, and in the `kits/` folder of any installed Claude Code plugin
($COURSE_SHARED_KITS lists such folders instead, separated like PATH). Kits from plugins are
read-only; an own kit with the same name hides one from a plugin.

A course keeps its own copy of everything a kit gave it, so it works without the kit.
`kits.lock` at its root records which kit each copied file came from and what it looked like
when copied, so `course kit status` can tell the course's own edits from changes to the kit.
"""

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import yaml

from course_copilot import frontmatter
from course_copilot.errors import CourseCopilotError
from course_copilot.ids import ID_PATTERN, slugify
from course_copilot.plugins import configured_folders, installed_plugin_folders
from course_copilot.workspace import MANIFEST, STYLE_FILE, TEXT_DIR

KIT_FILE = "kit.yaml"
FILES_DIR = "files"
CALENDARS_DIR = "calendars"
LOCK_FILE = "kits.lock"
CALENDAR_FILE = f"{TEXT_DIR}/calendar.md"
CREDITS_FILE = f"{TEXT_DIR}/credits.md"
OWN = "own"
OWN_ENV = "COURSE_KITS_DIR"
SHARED_ENV = "COURSE_SHARED_KITS"

# Saved into a kit by default: a course's format, its style and its course-wide documents (the text files of
# type `document`, such as the syllabus and policies), not its content.
SAVED_BY_DEFAULT = (MANIFEST, "AGENTS.md", STYLE_FILE)
DOCUMENT_TYPE = "document"
# Belong to one course: never saved into a kit. The calendar is saved as a term instead.
NEVER_SAVED = (CREDITS_FILE, CALENDAR_FILE)

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class KitError(CourseCopilotError):
    """A problem with a kit, with applying one, or with a term calendar."""


# ---- finding kits ---------------------------------------------------------------------


@dataclass(frozen=True)
class Kit:
    name: str
    title: str
    description: str
    path: Path
    source: str  # "own", or the folder of the plugin it came from

    def files(self) -> list[tuple[str, Path]]:
        """What the kit copies into a course: (path in the course, file in the kit)."""
        folder = self.path / FILES_DIR
        if not folder.is_dir():
            return []
        return [(path.relative_to(folder).as_posix(), path) for path in sorted(folder.rglob("*"))
                if path.is_file() and not any(part.startswith(".") for part in path.relative_to(folder).parts)]

    def calendars(self) -> dict[str, Path]:
        """The terms the kit has calendars for, by name."""
        folder = self.path / CALENDARS_DIR
        if not folder.is_dir():
            return {}
        return {path.stem: path for path in sorted(folder.glob("*.md")) if ID_PATTERN.match(path.stem)}

    def as_dict(self) -> dict:
        return {"kit": self.name, "title": self.title, "description": self.description, "path": str(self.path),
                "from": self.source, "writable": self.source == OWN, "files": [rel for rel, _ in self.files()],
                "terms": list(self.calendars())}


def own_kits_dir() -> Path:
    configured = os.environ.get(OWN_ENV)
    return Path(configured) if configured else Path.home() / ".course-copilot" / "kits"


def _shared_kits_dirs() -> list[Path]:
    folders = configured_folders(SHARED_ENV)
    if folders is None:
        folders = [folder / "kits" for folder in installed_plugin_folders() if (folder / "kits").is_dir()]
    return folders


def read_kit(folder: Path, source: str) -> Kit:
    path = folder / KIT_FILE
    if not ID_PATTERN.match(folder.name):
        raise KitError(f"{folder}: a kit's folder name is its name, so it must be lowercase letters, digits and hyphens")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise KitError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise KitError(f"{path}: must be a set of `key: value` lines")
    return Kit(name=folder.name, title=str(data.get("title") or folder.name),
               description=str(data.get("description") or "").strip(), path=folder.resolve(), source=source)


def _kits_in(kits_dir: Path, source: str, problems: list[dict]) -> list[Kit]:
    found = []
    for folder in sorted(kits_dir.iterdir()) if kits_dir.is_dir() else []:
        if folder.is_dir() and (folder / KIT_FILE).is_file():
            try:
                found.append(read_kit(folder, source))
            except KitError as exc:
                problems.append({"path": str(folder), "reason": str(exc)})
    return found


def available() -> dict:
    """Every kit on this machine. Own kits hide kits of the same name from plugins."""
    problems: list[dict] = []
    kits: dict[str, Kit] = {}
    hidden: list[dict] = []
    for kits_dir in _shared_kits_dirs():
        for kit in _kits_in(kits_dir, str(kits_dir.parent), problems):
            kits.setdefault(kit.name, kit)
    for kit in _kits_in(own_kits_dir(), OWN, problems):
        if kit.name in kits:
            hidden.append({"kit": kit.name, "hides": str(kits[kit.name].path)})
        kits[kit.name] = kit
    return {"kits": kits, "hidden": hidden, "problems": problems}


def find_kit(name: str) -> Kit:
    kits = available()["kits"]
    if name not in kits:
        known = ", ".join(sorted(kits)) or "none"
        raise KitError(f"no kit named '{name}' (kits here: {known}); `course kit list` shows them")
    return kits[name]


# ---- copying kits into a course -------------------------------------------------------


def _render(data: bytes, title: str) -> bytes:
    """A kit file as it goes into a course: the course title filled in and `\n` line endings, where the file is text."""
    try:
        text = data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return data
    text = text.replace("{{course_title_yaml}}", json.dumps(title, ensure_ascii=False))
    return text.replace("{{course_title}}", title).encode("utf-8")


def _hash(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def read_lock(root: Path) -> dict:
    path = root / LOCK_FILE
    if not path.is_file():
        return {"title": None, "kits": {}}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise KitError(f"{LOCK_FILE}: {exc}") from exc
    kits = data.get("kits") if isinstance(data, dict) else None
    return {"title": data.get("title") if isinstance(data, dict) else None, "kits": kits if isinstance(kits, dict) else {}}


def _write_lock(root: Path, lock: dict) -> None:
    header = ("# Written by course-copilot. Which kit each file came from, and what it looked like when copied,\n"
              "# so `course kit status` can tell this course's edits from changes to the kit. Do not edit by hand.\n")
    body = yaml.safe_dump(lock, sort_keys=False, allow_unicode=True, default_flow_style=False)
    (root / LOCK_FILE).write_text(header + body, encoding="utf-8", newline="\n")


def _course_title(root: Path) -> str:
    try:
        data = yaml.safe_load((root / MANIFEST).read_text(encoding="utf-8")) or {}
        return str(data.get("title") or "")
    except (OSError, yaml.YAMLError, AttributeError):
        return ""


def term_source(kits: list[Kit], term: str) -> tuple[Kit, Path]:
    """The calendar for `term`: from the last of `kits` that has one."""
    having = [kit for kit in kits if term in kit.calendars()]
    if not having:
        terms = {kit.name: list(kit.calendars()) for kit in kits}
        raise KitError(f"none of these kits has a calendar for '{term}'; they have: {terms}")
    return having[-1], having[-1].calendars()[term]


def _with_meets(data: bytes, current: Path | None, root: Path) -> bytes:
    """A term's calendar as one of the course's text files: typed `calendar`, and keeping the days the course meets
    from the one it replaces (`current`).

    With no `current`, this is the kit's calendar as the course would have it unedited: what kits.lock records and
    `course kit status` compares with, so typing it is not mistaken for an edit."""
    try:
        old = frontmatter.split(current.read_text(encoding="utf-8"))[0] if current and current.is_file() else {}
        meta, body = frontmatter.split(data.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return data
    if old.get("meets"):
        meta["meets"] = old["meets"]
    meta.setdefault("type", "calendar")
    meta.pop("status", None)  # courses no longer have statuses; a kit made before may still carry one
    return frontmatter.join(meta, body).encode("utf-8")


def apply_kits(root: Path, names: list[str], title: str | None = None, term: str | None = None,
               replace: bool = False, overwritable: set[str] = frozenset()) -> dict:
    """Copy kits into the course at `root`, in order, each over the ones before it.

    A file the course already has is left alone unless `replace` is set or it is in
    `overwritable` (files just written by `course init`). `term` copies that term's calendar,
    from the last kit that has one, to text/calendar.md, replacing the one there and keeping
    the days it says the course meets: asking for a term is asking to move the course to it.
    """
    root = root.resolve()
    kits = [find_kit(name) for name in names]
    title = title or _course_title(root)
    lock = read_lock(root)
    lock["title"] = title
    written: dict[str, str] = {}  # path in the course -> kit that wrote it
    kept: list[str] = []
    plan: dict[str, tuple[Kit, str, Path]] = {}  # path in the course -> (kit, path in the kit, file)
    for kit in kits:
        for rel, source in kit.files():
            plan[rel] = (kit, f"{FILES_DIR}/{rel}", source)
    if term is not None:
        kit, source = term_source(kits, term)
        plan[CALENDAR_FILE] = (kit, f"{CALENDARS_DIR}/{term}.md", source)

    for rel, (kit, kit_rel, source) in plan.items():
        data = _render(source.read_bytes(), title)
        dest = root / rel
        if rel == CALENDAR_FILE and term is not None:
            # The lock keeps the kit's version, so the carried-over `meets` shows as the course's own edit.
            moved = _with_meets(data, dest, root)
            data = _with_meets(data, None, root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(moved)
            written[rel] = kit.name
        elif dest.exists() and not (replace or rel in overwritable):
            if _hash(dest.read_bytes()) != _hash(data):
                kept.append(rel)
                continue
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            written[rel] = kit.name
        for files in lock["kits"].values():
            files.pop(rel, None)  # a path comes from one kit only: the last to give it
        # The title it was made with: the kit's version is compared after filling in the same one.
        lock["kits"].setdefault(kit.name, {})[rel] = {"from": kit_rel, "sha256": _hash(data), "title": title}
    lock["kits"] = {name: files for name, files in lock["kits"].items() if files}
    _write_lock(root, lock)
    result = {"kits": [kit.name for kit in kits], "written": sorted(written), "lock": LOCK_FILE}
    if kept:
        result["kept"] = sorted(kept)  # the course has its own version; `--replace` takes the kit's
    if term is not None:
        result["calendar"] = CALENDAR_FILE
        try:
            meets = read_calendar(root / CALENDAR_FILE).get("meets")
        except KitError as exc:
            meets, result["calendar_problem"] = True, str(exc)
        if not meets:
            result["next_step"] = (f"Set `meets` in {CALENDAR_FILE} to the days the class meets, such as [mon, wed], "
                                   f"then `course calendar` gives the date of every meeting.")
    return result


# ---- what has changed since -----------------------------------------------------------


def check_course(root: Path, written: list[str]) -> None:
    """Fail clearly when kits have left course.yaml unreadable, saying what they wrote."""
    from pydantic import ValidationError

    from course_copilot.workspace import load_course

    try:
        load_course(root)
    except (yaml.YAMLError, ValidationError, OSError) as exc:
        detail = str(exc).splitlines()[0]
        raise KitError(f"the kits were copied ({', '.join(written) or 'nothing new'}), but {MANIFEST} is not valid "
                       f"now ({detail}); run `course validate` for details, and fix it or apply another kit") from exc


def status(root: Path) -> dict:
    """For each file a kit gave the course: whether the course or the kit has changed it since."""
    root = root.resolve()
    lock = read_lock(root)
    kits = available()["kits"]
    title = lock.get("title") or _course_title(root)
    files = []
    for name, entries in lock["kits"].items():
        kit = kits.get(name)
        for rel, entry in entries.items():
            item = {"file": rel, "kit": name}
            dest = root / rel
            ours = _hash(dest.read_bytes()) if dest.is_file() else None
            source = kit.path / entry["from"] if kit else None
            made_with = entry.get("title") or title
            theirs = (_hash(_kit_version(root, entry, _render(source.read_bytes(), made_with)))
                      if source and source.is_file() else None)
            if source is not None:
                item["kit_file"] = str(source)
            if kit is None:
                item["state"] = "kit_not_installed"
            elif theirs is None:
                item["state"] = "gone_from_kit"
            elif ours is None:
                item["state"] = "removed_here"
            else:
                edited, changed = ours != entry["sha256"], theirs != entry["sha256"]
                item["state"] = {(False, False): "current", (False, True): "kit_changed", (True, False): "edited",
                                 (True, True): "both_changed"}[(edited, changed)]
                if changed and ours == theirs:
                    item["state"] = "current"  # the same change made in both places
            files.append(item)
    counts: dict[str, int] = {}
    for item in files:
        counts[item["state"]] = counts.get(item["state"], 0) + 1
    return {"files": files, "counts": counts}


def _kit_version(root: Path, entry: dict, data: bytes) -> bytes:
    """A kit file as the course has it unedited: a term's calendar typed as one of its text files."""
    return _with_meets(data, None, root) if str(entry.get("from", "")).startswith(f"{CALENDARS_DIR}/") else data


def update(root: Path) -> dict:
    """Take the kit's new version of every file the course has not edited. The rest is reported."""
    root = root.resolve()
    found = status(root)
    lock = read_lock(root)
    title = lock.get("title") or _course_title(root)
    updated = []
    for item in found["files"]:
        if item["state"] != "kit_changed":
            continue
        entry = lock["kits"][item["kit"]][item["file"]]
        data = _kit_version(root, entry, _render(Path(item["kit_file"]).read_bytes(), entry.get("title") or title))
        (root / item["file"]).write_bytes(data)
        entry["sha256"] = _hash(data)
        updated.append(item["file"])
    if updated:
        _write_lock(root, lock)
    result = {"updated": updated}
    if merge := [item for item in found["files"] if item["state"] == "both_changed"]:
        # Changed here and in the kit: someone must decide what to keep. Compare with `kit_file`.
        result["to_merge"] = merge
    return result


# ---- saving a course as a kit ---------------------------------------------------------


_TITLE_LINE = re.compile(r"^(?:\s*#|title:)")


def _untitle(data: bytes, rel: str, title: str) -> tuple[bytes, bool]:
    """Put the title placeholder back where the course's title names the course, so the kit fits any course.

    Only headings and `title:` lines are changed: elsewhere the same words may be ordinary
    prose, such as "Statistics majors" in a course called Statistics. Returns the new text,
    and whether the title still appears elsewhere, for someone to check.
    """
    try:
        text = data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return data, False
    if not title:
        return text.encode("utf-8"), False
    if rel == MANIFEST:
        text = re.sub(r"^title:.*$", "title: {{course_title_yaml}}", text, count=1, flags=re.MULTILINE)
    lines = [line.replace(title, "{{course_title}}") if _TITLE_LINE.match(line) else line
             for line in text.split("\n")]
    text = "\n".join(lines)
    return text.encode("utf-8"), title in text


def _documents(root: Path) -> list[str]:
    """The course's text files of type `document`: its syllabus, schedule, policies and the like."""
    found = []
    for path in sorted((root / TEXT_DIR).rglob("*.md")) if (root / TEXT_DIR).is_dir() else []:
        try:
            meta = frontmatter.split(path.read_text(encoding="utf-8"))[0]
        except (OSError, ValueError):
            continue
        if meta.get("type") == DOCUMENT_TYPE:
            found.append(path.relative_to(root).as_posix())
    return found


def save_kit(root: Path, name: str, title: str, description: str = "", to: Path | None = None,
             include: list[str] | None = None, replace: bool = False) -> dict:
    """Save the format and documents of the course at `root` as a kit."""
    root = root.resolve()
    if not ID_PATTERN.match(name):
        raise KitError(f"'{name}' is not a valid kit name; use lowercase letters, digits and hyphens")
    kits_dir = (to / "kits") if to is not None else own_kits_dir()
    dest = kits_dir / name
    if dest.exists():
        if not replace:
            raise KitError(f"{dest} already exists; pass --replace to overwrite it")
        shutil.rmtree(dest)
    course_title = _course_title(root)
    chosen = include or [*SAVED_BY_DEFAULT, *_documents(root)]
    copied: list[str] = []
    title_left: list[str] = []
    for entry in chosen:
        source = root / entry
        if not source.exists():
            if include:
                raise KitError(f"{entry}: no such file or folder in the course")
            continue
        paths = [source] if source.is_file() else sorted(path for path in source.rglob("*") if path.is_file())
        for path in paths:
            rel = path.relative_to(root).as_posix()
            if rel in NEVER_SAVED or any(part.startswith(".") for part in path.relative_to(root).parts):
                continue
            target = dest / FILES_DIR / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            data, left = _untitle(path.read_bytes(), rel, course_title)
            target.write_bytes(data)
            copied.append(rel)
            if left:
                title_left.append(rel)
    terms = []
    calendar = root / CALENDAR_FILE
    if calendar.is_file():
        meta, body = frontmatter.split(calendar.read_text(encoding="utf-8"))
        term = str(meta.get("term") or "")
        if ID_PATTERN.match(term):
            for key in ("meets", "type", "status"):  # the course's meeting days and its own record (and an old status), not the term's
                meta.pop(key, None)
            (dest / CALENDARS_DIR).mkdir(parents=True, exist_ok=True)
            (dest / CALENDARS_DIR / f"{term}.md").write_text(frontmatter.join(meta, body), encoding="utf-8",
                                                             newline="\n")
            terms.append(term)
    dest.mkdir(parents=True, exist_ok=True)
    with open(dest / KIT_FILE, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump({"title": title, "description": description}, f, sort_keys=False, allow_unicode=True)
    result = {"kit": name, "path": str(dest.resolve()), "files": copied, "terms": terms}
    if to is not None:
        plugin = to / ".claude-plugin" / "plugin.json"
        if not plugin.exists():
            plugin.parent.mkdir(parents=True, exist_ok=True)
            manifest = {"name": slugify(to.resolve().name) or "course-kits", "version": "0.1.0",
                        "description": "Kits for course-copilot: files and term calendars that courses start from."}
            plugin.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
            result["plugin"] = str(plugin)
        result["next_step"] = (f"Review, commit and push {to}. Published as a plugin, its kits are offered to "
                               f"everyone who installs it; raise the version in .claude-plugin/plugin.json each time.")
    if course_title:
        result["note"] = (f"The course title '{course_title}' was replaced by a placeholder in headings and titles, "
                          f"so the kit fits any course.")
    if title_left:
        # Left alone because it may be ordinary words; where it names the course, write {{course_title}} in the kit.
        result["title_left_in"] = title_left
    return result


# ---- term calendars -------------------------------------------------------------------


def _day(value: object, where: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise KitError(f"{where}: '{value}' is not a date; write it as YYYY-MM-DD") from exc


def _span(entry: object, where: str) -> tuple[date, date, str]:
    """One no-classes entry: a single `date`, or a `from` and `to`, with an optional `name`."""
    if not isinstance(entry, dict):
        raise KitError(f"{where}: each entry needs a `date`, or a `from` and a `to`")
    name = str(entry.get("name") or "").strip()
    if "date" in entry:
        day = _day(entry["date"], where)
        return day, day, name
    if "from" in entry and "to" in entry:
        first, last = _day(entry["from"], where), _day(entry["to"], where)
        if last < first:
            raise KitError(f"{where}: `to` is before `from`")
        return first, last, name
    raise KitError(f"{where}: each entry needs a `date`, or a `from` and a `to`")


def read_calendar(path: Path) -> dict:
    """A term calendar: its dates, checked. Raises KitError naming what is wrong."""
    rel = path.name
    try:
        meta, _ = frontmatter.split(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KitError(f"{rel}: {exc}") from exc
    for key in ("term", "starts", "ends"):
        if not meta.get(key):
            raise KitError(f"{rel}: the metadata block must give `{key}`")
    starts, ends = _day(meta["starts"], f"{rel}: starts"), _day(meta["ends"], f"{rel}: ends")
    if ends < starts:
        raise KitError(f"{rel}: `ends` is before `starts`")
    raw = meta.get("no_classes") or []
    if not isinstance(raw, list):
        raise KitError(f"{rel}: `no_classes` must be a list")
    no_classes = [_span(entry, f"{rel}: no_classes") for entry in raw]
    finals = _span(meta["finals"], f"{rel}: finals") if meta.get("finals") else None
    meets = meta.get("meets") or []
    if isinstance(meets, str):
        meets = [meets]
    meets = [str(day).strip().lower()[:3] for day in meets]
    if bad := [day for day in meets if day not in WEEKDAYS]:
        raise KitError(f"{rel}: `meets` must name days as {', '.join(WEEKDAYS)}; not {', '.join(bad)}")
    return {"term": str(meta["term"]), "title": str(meta.get("title") or meta["term"]), "starts": starts,
            "ends": ends, "no_classes": no_classes, "finals": finals, "meets": meets}


def calendar(root: Path) -> dict:
    """The course's term week by week: the dates it meets, and the meetings that fall on days without classes."""
    path = root / CALENDAR_FILE
    if not path.is_file():
        raise KitError(f"the course has no {CALENDAR_FILE}; get one from a kit with "
                       f"`course kit apply <kit> --term <term>`, or write one")
    cal = read_calendar(path)
    off = {}
    for first, last, name in cal["no_classes"]:
        day = first
        while day <= last:
            off.setdefault(day, name or "no classes")
            day += timedelta(days=1)
    finals = cal["finals"]
    meets = [WEEKDAYS.index(day) for day in cal["meets"]]
    weeks = []
    monday = cal["starts"] - timedelta(days=cal["starts"].weekday())
    number = 0
    while monday <= cal["ends"]:
        number += 1
        days = [monday + timedelta(days=offset) for offset in range(7)]
        in_term = [day for day in days if cal["starts"] <= day <= cal["ends"]]
        week = {"week": number, "from": in_term[0].isoformat(), "to": in_term[-1].isoformat(), "meetings": [],
                "no_classes": []}
        for day in in_term:
            if finals and finals[0] <= day <= finals[1]:
                week["finals"] = True
                continue
            if day in off:
                week["no_classes"].append({"date": day.isoformat(), "name": off[day],
                                           **({"would_meet": True} if day.weekday() in meets else {})})
            elif day.weekday() in meets:
                week["meetings"].append(day.isoformat())
        weeks.append(week)
        monday += timedelta(days=7)
    result = {"term": cal["term"], "title": cal["title"], "starts": cal["starts"].isoformat(),
              "ends": cal["ends"].isoformat(), "meets": cal["meets"], "weeks": weeks,
              "meetings": sum(len(week["meetings"]) for week in weeks)}
    if finals:
        result["finals"] = {"from": finals[0].isoformat(), "to": finals[1].isoformat()}
    if not meets:
        result["note"] = (f"{CALENDAR_FILE} does not say which days the class meets, so no meetings are listed. "
                          f"Set `meets`, such as [mon, wed].")
    return result
