"""The instructor's own files, which are the course, and keeping the index of them up to date (`course materials`).

They are in the folder the course's own folder is in, arranged however their owner likes. A text file made from one is
its entry in the index: it links to it as `original`, its text is what the file says, and its metadata is what the course
notes about it. When the file changes, the text is made again and the notes stay (`refresh`, `sync`). Nothing here
changes one of their files. A file brought in from anywhere else is copied to the course's `sources/`. Material that
lives online has a small file there too, `<name>.link.md`, whose metadata gives its `url`; the text made from it has the
same `url`.

`.imported.json`, in the course's folder, remembers what each file was like when it was last indexed, so that a file
changed since, a new one, or one moved can be told apart. It holds fingerprints and names only. Without it, every file
counts as not recorded until `course materials done --all` notes it again.

Text someone has edited is never replaced without being asked to, since the edit may be all there is of it.

A material is named by its path from the instructor's folder (`files_home`), which is where a session is opened. Only the
folders the course lists under `materials` in course.yaml are looked through for new files.
"""

import hashlib
import json
import os
import re
import stat
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from course_copilot import frontmatter, homepage
from course_copilot.content import ContentError, find_node, with_title
from course_copilot.lock import locked
from course_copilot.markdown import first_h1, link_target, rewrite_links
from course_copilot.model import CORE_FIELDS, Course
from course_copilot.workspace import SOURCES_DIR, MEDIA_DIR, TEXT_DIR, Node, files_home, is_placeholder, is_stub, scan

RECORD = ".imported.json"
LINK_SUFFIX = ".link.md"
ONLINE_DIR = f"{SOURCES_DIR}/online"
# What systems and Office leave beside people's files.
_CLUTTER = {"thumbs.db", "desktop.ini"}
_POINTERS = ("AGENTS.md", "CLAUDE.md")  # at the top of the folder: for assistants, and no material
_TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".html", ".htm", ".srt", ".vtt", ".csv"}
_LFS_POINTER = re.compile(rb"\Aversion https://git-lfs\.github\.com/spec/v1\n(?:.*\n)*?oid sha256:([0-9a-f]{64})\n")


def is_clutter(name: str) -> bool:
    """Whether a file is not anyone's material: hidden, a system's, or Office's lock on an open document."""
    return name.startswith((".", "~$")) or name.lower() in _CLUTTER or bool(re.fullmatch(r"~WR\w*\.tmp", name, re.I))


def visible_files(folder: Path) -> list[Path]:
    """Every file under a folder that is someone's material, by path."""
    return [path for path in sorted(folder.rglob("*")) if path.is_file()
            and not any(is_clutter(part) for part in path.relative_to(folder).parts)] if folder.is_dir() else []


def fingerprint(path: Path) -> str:
    """The SHA-256 of a file, the same on every computer that has the course.

    Git may change the line endings of a text file and leave a pointer in place of a large one, so line
    endings do not count and a pointer gives the hash it names.
    """
    if path.suffix.lower() in _TEXT_SUFFIXES:
        return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    digest = hashlib.sha256()
    with path.open("rb") as file:
        first = file.read(1024)
        if pointer := _LFS_POINTER.match(first):
            return pointer.group(1).decode()
        digest.update(first)
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _is_away(path: Path) -> bool:
    """Whether a file's content is only in the cloud (iCloud, OneDrive), so that reading it would download it."""
    about = path.stat()
    return bool(getattr(about, "st_flags", 0) & 0x40000000  # macOS: SF_DATALESS
                or getattr(about, "st_file_attributes", 0) & 0x00401000)  # Windows: recall on access, or offline


def _here(path: Path) -> bool | None:
    """Whether a file is there; None when that cannot be told, or it is there in name only."""
    try:
        if stat.S_ISREG(path.stat().st_mode):
            return True
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError:
        return None
    return None if (path.parent / f".{path.name}.icloud").exists() else False


def _alike(path: str) -> str:
    """A path as systems that ignore case, or spell accents another way, compare it."""
    return unicodedata.normalize("NFC", path).casefold()


def _on_disk(folder: Path, rel: str) -> Path:
    """`rel` in `folder`, spelled as it is there, where the system takes other spellings for it too."""
    path = folder
    for part in Path(rel).parts:
        try:
            names = os.listdir(path)
        except OSError:
            return folder / rel
        if part not in names and (path / part).exists():
            part = next((name for name in names if _alike(name) == _alike(part)), part)
        path = path / part
    return path


def placed(path: Path, home: Path) -> Path:
    """Where a file or folder is, as a path in `home` if it can be reached there, also through a link in it."""
    real = path.resolve()
    if real.is_relative_to(home):
        return _on_disk(home, real.relative_to(home).as_posix())
    named = Path(os.path.abspath(path))
    for above in named.parents:
        if above.resolve() == home:
            return home / named.relative_to(above)
    return real


def _rebase(path: str, old: Path, new: Path) -> str:
    """A relative path from `old` as one from `new`."""
    return Path(os.path.relpath(os.path.normpath(old / path), new)).as_posix()


def _within(material: str) -> bool:
    """Whether a material is in the instructor's folder. One that is not is never opened."""
    return not material.startswith("..") and not os.path.isabs(material)


def _body_hash(path: Path) -> str:
    """The fingerprint of a text file's text, without its metadata."""
    return _hash_text(frontmatter.split(path.read_text(encoding="utf-8"))[1])


def _hash_text(body: str) -> str:
    """Its first heading does not count: that is the title, which the course may set."""
    title = first_h1(body)
    rows = body.strip().splitlines()
    for position, row in enumerate(rows):
        if title is not None and row.startswith("#") and row[1:].strip() == title:
            del rows[position]
            break
    return hashlib.sha256("\n".join(rows).strip().encode("utf-8")).hexdigest()


def _plain(value: object) -> object:
    """A metadata value as the record holds it."""
    return json.loads(json.dumps(value, default=str))


def own_meta(meta: dict) -> dict:
    """What a file's own metadata says that the course has a use for."""
    return {key: value for key, value in meta.items() if key not in CORE_FIELDS and key not in ("original", "url")}


# --- the record ------------------------------------------------------------------------------------------------


@dataclass
class Record:
    """What `.imported.json` holds. In the file, paths are from the course's folder, so they mean the same in a copy of it.

    `texts`: for a text file, by its path under text/, the `material` it was made from, that file's `sha256` and `size`
    then, and `text`, the fingerprint of the text it gave (empty if nobody noted it); then the `title` the file gave
    itself, the `pictures` taken from it, by name, and the metadata it `given`. `gone` marks one whose file is no longer
    at that path, though another is.
    `kept`: the files with no text of their own that have been dealt with, each with its `sha256` and `size` then.
    """

    root: Path
    texts: dict[str, dict] = field(default_factory=dict)
    kept: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def load(cls, root: Path) -> "Record":
        path = root / RECORD
        if not path.is_file():
            return cls(root)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            texts, kept = data["texts"], data["kept"]
            if not all(isinstance(entry["material"], str) for entry in texts.values()) or not all(
                    isinstance(entry, dict) for part in (texts, kept) for entry in part.values()):
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ContentError(f"{RECORD} cannot be read (a merge may have left it half done). Delete it and run `course materials done --all`") from exc
        home = files_home(root)
        for entry in texts.values():
            entry["material"] = _rebase(entry["material"], root, home)
        return cls(root, texts, {_rebase(material, root, home): entry for material, entry in kept.items()})

    def save(self) -> None:
        # A text or material that is gone needs no memory, except a moved material's, which finds its new place.
        self.texts = {file: entry for file, entry in self.texts.items() if (self.root / TEXT_DIR / file).is_file()}
        if not self.texts and not self.kept and not (self.root / RECORD).exists():
            return
        path = self.root / RECORD
        home = files_home(self.root)
        texts = {file: {**entry, "material": _rebase(entry["material"], home, self.root)} for file, entry in self.texts.items()}
        kept = {_rebase(material, home, self.root): entry for material, entry in self.kept.items()}
        whole = path.with_name(f"{RECORD}.{os.getpid()}")  # so that nobody ever finds half of one
        whole.write_text(json.dumps({"texts": texts, "kept": kept}, indent=1, sort_keys=True,
                                    ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        os.replace(whole, path)

    def now(self, material: str) -> dict:
        path = files_home(self.root) / material
        return {"sha256": fingerprint(path), "size": path.stat().st_size}

    def imported(self, file: str, material: str, title: str | None, pictures: list[str], given: dict) -> None:
        """Note that a text file now holds what its material says."""
        self.texts[file] = {"material": material, **self.now(material), "text": _body_hash(self.root / TEXT_DIR / file),
                            "title": title or "", "pictures": sorted(pictures)}
        if given:
            self.texts[file]["given"] = _plain(given)
        self.kept.pop(material, None)

    def keep(self, material: str) -> None:
        """Note that a file with no text of its own has been dealt with."""
        self.kept[material] = self.now(material)


# --- where things are ------------------------------------------------------------------------------------------


def original_of(root: Path, node: Node) -> str | None:
    """The material a text file says it was made from, if any. It may be gone, or out of reach in a copy of the course."""
    original = node.meta.get("original")
    if not isinstance(original, str) or not original.strip() or "://" in original:
        return None
    return _rebase(original, (root / node.path).parent, files_home(root))


def followed_files(root: Path, course: Course) -> list[str]:
    """Every file in the places the course looks for new material: the folders it lists, and its own `sources/`."""
    home = files_home(root)
    files = visible_files(root / SOURCES_DIR)
    for entry in course.materials if home != root else []:  # a copy shared on its own has none of them
        path = _on_disk(home, entry)
        found = [path] if path.is_file() else visible_files(path)
        files += [file for file in found if not file.is_relative_to(root) and not (file.parent == home and file.name in _POINTERS)]
    return list(dict.fromkeys(file.relative_to(home).as_posix() for file in files))


def _link_url(path: Path) -> str | None:
    try:
        url = frontmatter.split(path.read_text(encoding="utf-8"))[0].get("url")
    except (OSError, ValueError):
        return None
    return url if isinstance(url, str) and url.strip() else None


def write_link(root: Path, course: Course, text_file: str, title: str, url: str, read: bool) -> str | None:
    """Give online material its file under the course's sources/, unless one there has the same URL already."""
    if any(_link_url(files_home(root) / file) == url for file in followed_files(root, course) if file.endswith(LINK_SUFFIX)):
        return None
    path = root / ONLINE_DIR / f"{text_file.removesuffix('.md').replace('/', '-')}{LINK_SUFFIX}"
    if path.exists():
        return None  # it links somewhere else, and is not this tool's to change
    meta: dict = {"url": url}
    if read:
        meta["read"] = date.today()
    text = Path(os.path.relpath(root / TEXT_DIR / text_file, path.parent)).as_posix()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frontmatter.join(meta, f"# {title}\n\nThis material is online: <{url}>\n\n"
                                           f"In the course: [{title}]({link_target(text)})"),
                    encoding="utf-8", newline="\n")
    return path.relative_to(root).as_posix()


def place_for(root: Path, wanted: str, source: Path, taken: dict[str, Path]) -> str:
    """Where under sources/ to keep a copy of `source`: `wanted`, or that name with a number if another file has it.

    `taken` are the places given out so far, which are not written yet.
    """
    stem, suffix = os.path.splitext(wanted)
    for number in range(1, 10_000):
        place = f"{SOURCES_DIR}/{wanted if number == 1 else f'{stem} {number}{suffix}'}"
        there = taken.get(place.lower()) or ((root / place) if (root / place).exists() else None)
        if there is None or (there.is_file() and fingerprint(there) == fingerprint(source)):
            taken[place.lower()] = source
            return place
    raise ContentError(f"{SOURCES_DIR}/{wanted}: too many files of that name")


# --- what has changed ------------------------------------------------------------------------------------------


@dataclass
class _Sought:
    """Something the index knows that is not where it was: a file, with the texts made from it."""

    material: str
    sha256: str
    size: int | None
    nodes: list[Node]  # none for a file with no text of its own
    replaced: bool = False  # another file is there now


def _look(material: str, size: int | None) -> tuple[str, int | None]:
    return os.path.splitext(material)[1].lower(), size


def _search(root: Path, looks: set) -> list[str]:
    """Files anywhere in the instructor's folder of these kinds and sizes."""
    home = files_home(root)
    return [file.relative_to(home).as_posix() for file in visible_files(home)
            if _look(file.name, file.stat().st_size) in looks and not file.is_relative_to(root)]


def _pair(sought: list[_Sought], pool: dict[str, list[str]], followed: set[str]) -> list[tuple[_Sought, str]]:
    """Which file each thing sought is now, one to one. Among files with the same content, the likeliest: one in a folder
    whose other files moved the same way, then one of the same name, then in order."""
    folder = os.path.dirname
    by_hash: dict[str, list[_Sought]] = {}
    for each in sorted(sought, key=lambda each: (not each.nodes, each.material)):
        by_hash.setdefault(each.sha256, []).append(each)
    moves = Counter((folder(group[0].material), folder(pool[sha][0])) for sha, group in by_hash.items()
                    if len(group) == 1 and len(pool.get(sha, [])) == 1)
    pairs = []
    for sha, group in by_hash.items():
        files = sorted(pool.get(sha, []))
        ranked = sorted((not each.nodes, file not in followed, -moves[folder(each.material), folder(file)],
                         os.path.basename(each.material) != os.path.basename(file), folder(each.material) != folder(file),
                         abs(i - j), i, j) for i, each in enumerate(group) for j, file in enumerate(files))
        some, taken = set(), set()
        for *_, i, j in ranked:
            if i not in some and j not in taken:
                some.add(i)
                taken.add(j)
                pairs.append((group[i], files[j]))
    return pairs


def survey(root: Path, course: Course) -> dict:
    """What of the instructor's files the course has not caught up with.

    `changed`: a file differs from when it was indexed; `new`: a file in a folder the course follows that nothing is
    made from and nobody has said to leave; `moved`: a file is somewhere else, unchanged (`text` is null for one with no
    text of its own); `missing`: a text file's original is gone (`copy`: a file with the same content elsewhere, when a new
    file where it was may be the real one, renamed and changed); `not_here`: the same, when none of them are here, as in a
    copy of the course shared without them; `not_recorded`: originals the course cannot check, because it never noted what
    they were like; `unreadable`: files that are there and cannot be opened. `online`: material kept elsewhere, which only
    whoever can open it can check, with the date it was last read.
    """
    root = root.resolve()
    home = files_home(root)
    record = Record.load(root)
    nodes, _ = scan(root, course)
    sources: dict[str, list[Node]] = {}
    for node in nodes:
        if material := original_of(root, node):
            sources.setdefault(material, []).append(node)
    by_url: dict[str, Node] = {node.meta["url"]: node for node in reversed(nodes) if isinstance(node.meta.get("url"), str)}
    found: dict[str, list] = {key: [] for key in
                              ("changed", "new", "moved", "missing", "not_here", "not_recorded", "unreadable", "online")}
    hashes: dict[str, str | None] = {}

    def now(material: str, known: dict | None = None) -> str | None:
        if material not in hashes:
            path = home / material
            try:
                # Finding out for certain would download it, so one of the same size counts as the same.
                same = known and known.get("sha256") and _is_away(path) and path.stat().st_size == known.get("size")
                hashes[material] = known["sha256"] if same else fingerprint(path)
            except OSError:
                hashes[material] = None
                found["unreadable"].append(material)
        return hashes[material]

    sought: list[_Sought] = []
    settled: set[str] = set()  # files that are what some text was made from
    present = False
    for material, made in sources.items():
        here = _here(home / material) if _within(material) else False
        present = present or here is not False
        if here is None:
            found["unreadable"].append(material)
            continue
        looking: dict[str, _Sought] = {}
        for node in made:
            entry = record.texts.get(node.file)
            known = entry if entry and (entry.get("material") == material
                                        or here and entry.get("sha256") and now(material) == entry["sha256"]) else None
            if known is None or not known.get("sha256"):
                if here:
                    found["not_recorded"].append(material)
                    settled.add(material)
                else:
                    looking.setdefault("", _Sought(material, "", None, [])).nodes.append(node)
            elif here and (current := now(material, known)) in (None, known["sha256"]):
                settled.add(material)
            else:
                looking.setdefault(known["sha256"], _Sought(material, known["sha256"], known.get("size"), [], here)).nodes.append(node)
        sought += looking.values()

    # A file that is there but differs was changed, unless what is there now is another one the index knows, moved.
    while True:
        wanted: dict[str, set[str]] = {}
        for each in sought:
            wanted.setdefault(each.sha256, set()).add(each.material)
        stay = [each for each in sought if each.replaced and not wanted.get(hashes[each.material], set()) - {each.material}
                and not any(record.texts[node.file].get("gone") for node in each.nodes)]
        if not stay:
            break
        for each in stay:
            settled.add(each.material)
            for node in each.nodes:
                known = record.texts[node.file]
                found["changed"].append({
                    "material": each.material, "text": node.path,
                    "text_edited": _body_hash(root / node.path) != known["text"] if known.get("text") else None})
        sought = [each for each in sought if each not in stay]

    sought += [_Sought(material, entry["sha256"], entry.get("size"), []) for material, entry in record.kept.items()
               if entry.get("sha256") and _here(home / material) is False]
    followed = followed_files(root, course)
    # A file may have been moved to a folder nobody follows, so what is gone is looked for everywhere.
    looks = {_look(each.material, each.size) for each in sought if each.size is not None}
    elsewhere = [file for file in _search(root, looks) if file not in followed] if looks else []
    spelled = {_alike(material): material for material in sources}
    kept = {_alike(material) for material in record.kept}
    pool: dict[str, list[str]] = {}
    unclaimed: list[str] = []
    for material in followed + elsewhere:
        if material in settled or (material in sources and not any(each.material == material for each in sought)):
            continue
        if (other := spelled.get(_alike(material), material)) != material and _here(home / other) \
                and os.path.samefile(home / other, home / material):
            found["moved"] += [{"from": other, "material": material, "text": node.path} for node in sources[other]]
            continue
        if material.endswith(LINK_SUFFIX) and (url := _link_url(home / material)):
            if node := by_url.get(url):
                read = record.kept.get(material, {}).get("read") \
                    or frontmatter.split((home / material).read_text(encoding="utf-8"))[0].get("read")
                found["online"].append({"material": material, "url": url, "text": node.path, "last_read": read})
                continue
        if material not in sources and _alike(material) in kept:
            continue
        unclaimed.append(material)
        # Only what could be something sought is read: a new recording may be large, or in the cloud.
        if _look(material, (home / material).stat().st_size) in looks and (current := now(material)):
            pool.setdefault(current, []).append(material)

    pairs = _pair(sought, pool, set(followed))
    taken = {file for _, file in pairs}
    new = [file for file in unclaimed if file not in taken and file not in elsewhere and file not in sources]
    copies: dict[int, str] = {}
    for each, file in pairs:
        near = _look(each.material, None), os.path.dirname(each.material)
        if file in elsewhere and any((_look(other, None), os.path.dirname(other)) == near for other in new):
            copies[id(each)] = file  # perhaps only a copy, of a file since renamed and changed
            continue
        found["moved"] += [{"from": each.material, "material": file, "text": node.path} for node in each.nodes] \
            or [{"from": each.material, "material": file, "text": None}]
    settled_now = {id(each) for each, _ in pairs} - set(copies)
    missing = [{"material": each.material, "text": node.path, **({"copy": copies[id(each)]} if id(each) in copies else {})}
               for each in sought if id(each) not in settled_now for node in each.nodes]
    found["new"] = new
    present = present or any(not (home / file).is_relative_to(root) for file in followed)
    found["missing" if present or found["moved"] else "not_here"] = missing
    for key in ("not_recorded", "unreadable"):
        found[key] = list(dict.fromkeys(found[key]))
    return found


# --- acting on it ----------------------------------------------------------------------------------------------


def _find(root: Path, course: Course, item: str) -> tuple[str, list[Node]]:
    """A material, by its path or by the id or path of the text made from it, and the texts made from it."""
    nodes, _ = scan(root, course)
    for node in nodes:
        if item in (node.id, node.path, node.file):
            if material := original_of(root, node):
                return material, [node]
            raise ContentError(f"{node.path} has no original in the course" + (
                "; its material is online, so read it again there and update the text"
                if node.meta.get("url") else ""))
    home = files_home(root)
    for path in (Path(item), home / item, root / item):
        path = placed(path, home)
        if path.is_file() and path.is_relative_to(home):
            material = path.relative_to(home).as_posix()
            return material, [node for node in nodes if original_of(root, node) == material]
    raise ContentError(f"no material or text file '{item}'; `course materials list` shows what there is")


class TextEdited(ContentError):
    """The index's text of a file was edited, or may have been, so it is not replaced unasked."""


def _merged(meta: dict, given: dict, last: dict | None) -> dict:
    """The course's notes about a file, with what the file itself says where that is new. A note someone changed stays."""
    if last is None:
        return {**meta, **{key: value for key, value in given.items() if key not in meta}}
    now, merged = _plain(given), dict(meta)
    for key, value in given.items():
        if key not in meta or last.get(key) != now[key]:
            merged[key] = value
    for key in last:
        if key not in given and key in merged and _plain(merged[key]) == last[key]:
            del merged[key]
    return merged


def _remake(root: Path, record: Record, nodes: list[Node], node: Node, material: str, replace_edits: bool = False) -> dict:
    """Make one text again from its file, and note it."""
    from course_copilot.adopt import MEDIA_BASE, load_source, relink  # imported here: adopt builds on this module

    home = files_home(root)
    path = home / material
    mapping = {home / source: each.path for each in nodes if (source := original_of(root, each))}
    live = root / node.path
    text = live.read_text(encoding="utf-8")
    meta, body = frontmatter.split(text)
    known = record.texts.get(node.file, {})
    url = meta.get("url")
    loaded = load_source(path, url if isinstance(url, str) else None)
    folder = f"{MEDIA_DIR}/{node.id}"
    up = "../" * (len(Path(node.path).parts) - 1)
    # A title the course gave it stays, until the file gives itself another.
    given_title = (loaded.title or "").strip()
    title = given_title if given_title and given_title != known.get("title", given_title) else node.title
    new = with_title(relink(loaded.body, path, live, root, mapping).replace(MEDIA_BASE, f"{up}{folder}/"), title)
    edited = _hash_text(body) != known["text"] if known.get("text") else None
    # Text that already says what the file says is no edit: something stopped before that was noted.
    if edited is not False and not replace_edits and _hash_text(body) != _hash_text(new):
        was = "was edited" if edited else "may have been edited (nothing noted what it was)"
        raise TextEdited(f"{node.path} {was} since it was made from {material}, so it was left as it is. Ask the user; "
                         f"--replace-edits makes it again from the file, and `course materials done` keeps it")
    given = own_meta(loaded.meta)
    names = [name for name, _ in loaded.media]
    for name, data in loaded.media:
        (root / folder / name).parent.mkdir(parents=True, exist_ok=True)
        (root / folder / name).write_bytes(data)
    live.write_text(frontmatter.update(text, _merged(meta, given, known.get("given", {} if known.get("text") else None)), new),
                    encoding="utf-8", newline="\n")
    record.imported(node.file, material, given_title, names, given)
    record.save()
    for name in set(known.get("pictures", [])) - set(names):
        (root / folder / name).unlink(missing_ok=True)
    return {"text": node.path, "title": title, "changed": new.strip() != body.strip()}


@locked
def refresh(root: Path, course: Course, item: str, replace_edits: bool = False) -> dict:
    """Make the text of a changed material again, keeping the notes in its metadata.

    Text that was edited, or may have been, is left alone unless `replace_edits` is given. What cannot be read
    changes nothing.
    """
    root = root.resolve()
    record = Record.load(root)
    material, made = _find(root, course, item)
    path = files_home(root) / material
    if len(made) > 1 or not made or item not in (made[0].id, made[0].path, made[0].file):
        made = [node for node in made if not record.texts.get(node.file, {}).get("gone")]
    if not _within(material) or not path.is_file() or any(record.texts.get(node.file, {}).get("gone") for node in made):
        raise ContentError(f"{material} is not there any more; if it was moved, `course materials list` shows where to")
    if path.name.endswith(LINK_SUFFIX):
        raise ContentError(f"{material} says where online material is: read it there, update its text, and then run "
                           f"`course materials done` on it")
    if not made:
        raise ContentError(f"nothing in the course is made from {material}; bring it in with `course adopt`")
    nodes, _ = scan(root, course)
    results = [_remake(root, record, nodes, node, material, replace_edits) for node in made]
    homepage.refresh(root, course)
    return {"material": material, "refreshed": results}


@locked
def sync(root: Path, course: Course, seconds: float | None = None) -> dict:
    """Bring the index up to date with the instructor's files, as far as that needs nobody's judgement.

    Text is made again from files that changed, and text whose file moved is pointed at its new place. `left`: text that
    was edited, so replacing it is for the user to say; `failed`: files that could not be read, whose text is as it was;
    `waiting`: changed files not reached within `seconds`.
    """
    root = root.resolve()
    until = None if seconds is None else time.monotonic() + seconds
    found = survey(root, course)
    result: dict[str, list] = {"refreshed": [], "relinked": [], "left": [], "failed": [], "waiting": []}
    if found["moved"]:
        result["relinked"] = _settle(root, course, found, [move["material"] for move in found["moved"]]).get("relinked", [])
    nodes = scan(root, course)[0] if found["changed"] else []
    by_path = {node.path: node for node in nodes}
    record = Record.load(root)
    for change in found["changed"]:
        node = by_path[change["text"]]
        material = original_of(root, node) or change["material"]
        if until is not None and time.monotonic() > until:
            result["left" if change["text_edited"] else "waiting"].append(material)
            continue
        try:
            _remake(root, record, nodes, node, material)
            result["refreshed"].append(material)
        except TextEdited:
            result["left"].append(material)
        except (ContentError, OSError, ValueError) as exc:
            result["failed"].append({"material": material, "why": str(exc)})
    if result["refreshed"]:
        homepage.refresh(root, course)
    return {key: list(value) for key, value in result.items() if value}


def standing(root: Path) -> dict[str, list[int] | None]:
    """The size and time of every file the index is made from: a cheap look, to see after a turn what it touched."""
    home = files_home(root)
    found: dict[str, list[int] | None] = {}
    for entry in Record.load(root).texts.values():
        try:
            about = (home / entry["material"]).stat()
            found[entry["material"]] = [about.st_size, about.st_mtime_ns]
        except OSError:
            found[entry["material"]] = None
    return found


def edit_note(root: Path, rel: str) -> str | None:
    """What to tell an agent that edited a text file by hand, when the edit belongs in the instructor's file instead."""
    if files_home(root) == root:
        return None  # a copy of the index on its own: their files are not here to edit
    file = rel.removeprefix(f"{TEXT_DIR}/")
    try:
        meta, body = frontmatter.split((root / rel).read_text(encoding="utf-8"))
        known = Record.load(root).texts.get(file)
    except (OSError, ValueError, ContentError):
        return None
    if known and known["text"]:
        return None if _hash_text(body) == known["text"] else (
            f"{rel} is the index's text of {known['material']}, and only its metadata is for editing. Put this change in that "
            f"file instead, then run `course materials refresh {file.removesuffix('.md')} --replace-edits`.")
    if meta.get("original") or meta.get("url") or meta.get("type") in ("calendar", "credits") or is_stub(meta) \
            or is_placeholder(body):
        return None
    return (f"{rel} now holds course content that is in no file of the user's. Write it in their folder instead, and index that "
            f"with `course adopt <file> --for {file.removesuffix('.md')}` (after emptying this below its heading).")


@locked
def index_as(root: Path, course: Course, source: Path, item: str, replace_edits: bool = False) -> dict:
    """Make a file the one a planned entry stands for: the entry keeps its place, title and
    notes, and gains the file's text. Text someone wrote in the entry is not replaced unless `replace_edits`."""
    from course_copilot.adopt import CONTENT_SUFFIXES, load_source

    root = root.resolve()
    home = files_home(root)
    path = placed(source, home)
    nodes, _ = scan(root, course)
    node = find_node(nodes, item)
    if not path.is_file() or path.suffix.lower() not in CONTENT_SUFFIXES or path.name.endswith(LINK_SUFFIX):
        raise ContentError(f"{source}: name one file the tool can read ({', '.join(CONTENT_SUFFIXES)})")
    if path.is_relative_to(root):
        raise ContentError(f"{source}: this is in the course's own folder; name the user's file")
    record = Record.load(root)
    known = record.texts.get(node.file, {})
    current = original_of(root, node)
    if current and not known.get("gone") and _within(current) and (home / current).is_file() \
            and not os.path.samefile(home / current, path):
        raise ContentError(f"{node.path} already stands for {current}")
    for other in nodes:
        if other.path != node.path and (place := original_of(root, other)) and home / place == path \
                and not record.texts.get(other.file, {}).get("gone"):
            raise ContentError(f"{source} is already in the index, as {other.path}")
    text = (root / node.path).read_text(encoding="utf-8")
    meta, body = frontmatter.split(text)
    from_file = bool(known.get("text")) and _hash_text(body) == known["text"]
    if not replace_edits and not from_file and not is_placeholder(body):
        raise ContentError(f"{node.path} has text that was written or edited in the index, which this would replace. Move what "
                           f"is worth keeping into the file, then run this again with --replace-edits")
    load_source(path)  # so that a file that cannot be read changes nothing
    if path.is_relative_to(home):
        material = path.relative_to(home).as_posix()
    else:
        place = place_for(root, path.name, path, {})
        (root / place).parent.mkdir(parents=True, exist_ok=True)
        if not (root / place).exists():
            (root / place).write_bytes(path.read_bytes())
        material = (root / place).relative_to(home).as_posix()
    meta.pop("pending", None)
    meta["original"] = Path(os.path.relpath(home / material, (root / node.path).parent)).as_posix()
    (root / node.path).write_text(frontmatter.update(text, meta, body), encoding="utf-8", newline="\n")
    record.texts[node.file] = {"material": material, "sha256": "", "size": 0, "text": _hash_text(body),
                               **{key: known[key] for key in ("given", "pictures") if key in known}}
    if not from_file:
        record.texts[node.file].pop("given", None)
    record.save()
    return {"id": node.id, **refresh(root, course, node.id, replace_edits=True)}


def _set_original(root: Path, text: str, material: str | None) -> None:
    """Point a text file at where its original is now, or at none."""
    path = root / text
    whole = path.read_text(encoding="utf-8")
    meta, body = frontmatter.split(whole)
    if material is None:
        meta.pop("original", None)
    else:
        meta["original"] = Path(os.path.relpath(files_home(root) / material, path.parent)).as_posix()
    path.write_text(frontmatter.update(whole, meta, body), encoding="utf-8", newline="\n")


def _relink(root: Path, course: Course, record: Record, moved: dict[str, str]) -> None:
    """Point links and paths in the texts at where files have moved to: `moved` gives each one's new place by its old."""
    home = files_home(root)
    places = {os.path.normpath(home / old): home / new for old, new in moved.items()}
    for node in scan(root, course)[0]:
        path = root / node.path

        def change(link: str) -> str | None:
            place = places.get(os.path.normpath(path.parent / link))
            return Path(os.path.relpath(place, path.parent)).as_posix() if place else None

        def in_meta(value: object) -> object:
            if isinstance(value, list):
                return [in_meta(each) for each in value]
            return (change(value) or value) if isinstance(value, str) and value.startswith("../") else value

        text = path.read_text(encoding="utf-8")
        try:
            meta, body = frontmatter.split(text)
        except ValueError:
            continue  # `course validate` says what is wrong with it
        new = rewrite_links(body, change)
        given = {key: value if key == "original" else in_meta(value) for key, value in meta.items()}
        if new == body and given == meta:
            continue
        path.write_text(frontmatter.update(text, given, new), encoding="utf-8", newline="\n")
        known = record.texts.get(node.file)
        if known and known.get("text") == _hash_text(body):
            known["text"] = _hash_text(new)  # still what the file says, and not an edit


@locked
def done(root: Path, course: Course, items: list[str], everything: bool = False) -> dict:
    """Note materials as dealt with as they are now, so they are not reported until they change again.

    A moved file's text is pointed at its new place, and online material is noted as read today. A text whose
    original is gone on purpose stops naming it, when it is given by name.
    """
    root = root.resolve()
    return _settle(root, course, survey(root, course), None, items, everything)


def _settle(root: Path, course: Course, found: dict, materials: list[str] | None, items: list[str] = (),
            everything: bool = False) -> dict:
    """`done`, for what a survey `found`: `materials` as it names them, or the `items` someone typed."""
    home = files_home(root)
    record = Record.load(root)
    moved: dict[str, list[dict]] = {}
    for move in found["moved"]:
        moved.setdefault(move["material"], []).append(move)
    missing: dict[str, list[str]] = {}
    for entry in found["missing"] + found["not_here"]:
        missing.setdefault(entry["material"], []).append(entry["text"])
    online = {entry["material"] for entry in found["online"]}
    made: dict[str, list[str]] = {}
    for node in scan(root, course)[0]:
        if material := original_of(root, node):
            made.setdefault(material, []).append(node.file)
    known = set(followed_files(root, course)) | set(moved) | set(missing) | set(made) | set(record.kept)

    chosen: list[str] = list(materials or [])
    if everything:
        chosen = [entry["material"] for entry in found["changed"]] + found["new"] + list(moved) + found["not_recorded"]
    for item in items:
        for base in (Path.cwd(), home, root):
            rel = Path(os.path.relpath(os.path.normpath(base.resolve() / item), home)).as_posix()
            if rel not in known and (home / rel).exists():
                rel = _on_disk(home, rel).relative_to(home).as_posix() if _within(rel) and rel != "." else rel
            within = [rel] if rel in known else sorted(
                file for file in known if _within(file) and (file.startswith(f"{rel}/") or rel == ".") and (home / file).is_file())
            if not within and _within(rel) and (home / rel).is_file():
                within = [rel]  # in a folder nobody follows, and worth remembering all the same
            if within:
                chosen += within
                break
        else:
            raise ContentError(f"no material '{item}'; `course materials list` shows what there is")
    chosen = list(dict.fromkeys(chosen))

    result: dict = {"done": chosen}
    for material in chosen:
        if material in moved:
            for move in moved[material]:
                if move["text"] is None:
                    record.kept[material] = record.kept.pop(move["from"])
                    continue
                _set_original(root, move["text"], material)
                file = move["text"].removeprefix(f"{TEXT_DIR}/")
                if file in record.texts:
                    record.texts[file]["material"] = material
                    record.texts[file].pop("gone", None)
                result.setdefault("relinked", []).append(move["text"])
            for text in missing.get(material, []):  # what was made from the file that was there before
                if (file := text.removeprefix(f"{TEXT_DIR}/")) in record.texts:
                    record.texts[file]["gone"] = True
        elif material in missing:
            for text in missing[material]:
                _set_original(root, text, None)
                record.texts.pop(text.removeprefix(f"{TEXT_DIR}/"), None)
            result.setdefault("no_original_now", []).extend(missing[material])
        elif material in made:
            for file in made[material]:
                before = record.texts.get(file, {"text": ""})  # for one never noted, nobody can say if it was edited
                record.texts[file] = {**before, "material": material, **record.now(material)}
        elif material in online:
            path = home / material
            if path.is_relative_to(root):
                text = path.read_text(encoding="utf-8")
                meta, body = frontmatter.split(text)
                path.write_text(frontmatter.update(text, {**meta, "read": date.today()}, body), encoding="utf-8", newline="\n")
            else:  # the instructor's own, which is not written in
                record.kept[material] = {**record.now(material), "read": date.today().isoformat()}
        elif (home / material).is_file():
            record.keep(material)
        else:
            record.kept.pop(material, None)
    if places := {move["from"]: material for material in chosen for move in moved.get(material, [])}:
        record.save()  # what is known so far, should the rest not finish
        _relink(root, course, record, places)
    record.save()
    return result
