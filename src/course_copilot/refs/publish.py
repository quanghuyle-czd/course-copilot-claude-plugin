"""Make and maintain a shared library: the checkout of its repo, where curated references are published.

Everyone else reads a shared library as installed (see `shared.py`); these functions are for
whoever looks after it. They work on a checkout of its repo, found by its library.yaml, and
never run git: committing, reviewing and pushing stay with the person or their agent.
"""

import json
import re
import shutil
import tempfile
from pathlib import Path

import yaml

from course_copilot import assessment, frontmatter
from course_copilot.ids import slugify
from course_copilot.markdown import link
from course_copilot.refs import KIND_FOLDERS, KINDS, RefsError
from course_copilot.refs.outline import ASSESSMENT
from course_copilot.refs.page_images import make as make_pages, outdated as outdated_pages
from course_copilot.refs.shared import MARKER, read_marker
from course_copilot.refs.store import (CONTEXT_FILE, DB_NAME, INDEX_FILE, OWN, TEXT_DIR, Library, _ref_folders,
                                      broken_pictures, convert_media, kind_folders_in, mark_unchecked_pages, slim_media,
                                      unviewable_media, without_parts)

PLUGIN_FILE = ".claude-plugin/plugin.json"
# Folders a plugin may hold beside its references, such as kits: not references, and not mistakes.
PLUGIN_FOLDERS = frozenset({"kits", "skills", "hooks", "commands", "agents", "bin"})
HOME_FILE = "index.md"

_HEADINGS = {"course": "Courses", "book": "Books", "article": "Articles", "webpage": "Web pages",
             "video": "Videos", "audio": "Audio", "other": "Other"}
_GENERATED = ("<!-- Generated from library.yaml and each reference's index.md by `course refs share` and "
              "`course refs check --fix`. Edit those, not this file. -->")


def _ref_meta(folder: Path) -> dict:
    try:
        meta, _ = frontmatter.split((folder / CONTEXT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return meta


def _assessment_warnings(folder: Path) -> list[dict]:
    """Each graded file of a reference whose `assessment` is in a form that cannot be searched."""
    text = folder / TEXT_DIR
    paths = {path.relative_to(text).as_posix(): path for path in sorted(text.rglob("*.md"))} if text.is_dir() else {}
    kinds = assessment.declared_kinds(_ref_meta(folder))
    found = []
    for file, path in paths.items():
        try:
            meta, _ = frontmatter.split(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # unreadable files are reported as left out of search
        found += [{"ref": folder.name, "file": str(path), "warning": f"assessment: {problem}"}
                  for problem in assessment.problems(meta.get(ASSESSMENT), kinds, paths)]
    return found


def homepage(root: Path) -> str:
    """The shared library's index.md: what it is, and every reference in it by kind, linked."""
    library = read_marker(root)
    description = ""
    data = yaml.safe_load((root / MARKER).read_text(encoding="utf-8")) or {}
    if isinstance(data, dict) and data.get("description"):
        description = f"{str(data['description']).strip()}\n\n"
    by_kind: dict[str, list[str]] = {}
    for folder in _ref_folders(root):
        meta = _ref_meta(folder)
        kind = str(meta.get("kind") or "other").strip().lower()
        place = folder.relative_to(root).as_posix()
        entry = f"- {link(str(meta.get('title') or folder.name), f'{place}/{INDEX_FILE}')}"
        if meta.get("author"):
            entry += f", {meta['author']}"
        entry += f" (`{folder.name}`)"
        by_kind.setdefault(kind if kind in KINDS else "other", []).append(entry)
    parts = [f"# {library.title}\n\n{description}{_GENERATED}"]
    for kind in KINDS:
        if kind in by_kind:
            parts.append(f"## {_HEADINGS[kind]}\n\n" + "\n".join(by_kind[kind]))
    if not by_kind:
        parts.append("No references yet. Add one to your own library, then share it from here with "
                     "`course refs share <id>`.")
    return frontmatter.join({"type": "reference-library", "library": library.name}, "\n\n".join(parts))


def _write_homepage(root: Path) -> None:
    (root / HOME_FILE).write_text(homepage(root), encoding="utf-8", newline="\n")


def new_library(folder: Path, title: str, name: str | None = None) -> dict:
    """Turn a folder, usually a fresh checkout of an empty repo, into a shared library."""
    if (folder / MARKER).exists():
        raise RefsError(f"{folder / MARKER} already exists: this folder is a shared library")
    name = name or slugify(folder.resolve().name) or slugify(title)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / MARKER, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump({"name": name, "title": title, "description": ""}, f, sort_keys=False, allow_unicode=True)
    library = read_marker(folder)  # checks the name
    plugin = folder / PLUGIN_FILE
    if not plugin.exists():
        plugin.parent.mkdir(parents=True, exist_ok=True)
        manifest = {"name": name, "version": "0.1.0",
                    "description": f"{title}: a shared reference library for course-copilot's `course refs`."}
        plugin.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text(f"{DB_NAME}\n{DB_NAME}-*\n", encoding="utf-8", newline="\n")
    _write_homepage(folder)
    return {
        "library": library.name,
        "title": library.title,
        "path": str(library.path),
        "files": [MARKER, PLUGIN_FILE, ".gitignore", HOME_FILE],
        "next_step": (f"Commit and push this folder. To let people install it, add it to a plugin marketplace as "
                      f"the plugin '{library.name}'; once installed, `course refs` searches it on that machine."),
    }


def _bump_version(root: Path) -> str | None:
    """Raise the plugin's patch version, so an update is offered to everyone who has it installed."""
    path = root / PLUGIN_FILE
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(manifest.get("version", "")))
    if not match:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    manifest["version"] = f"{major}.{minor}.{patch + 1}"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return manifest["version"]


def _filed_at(root: Path, ref_id: str, meta: dict, folders: list[Path]) -> Path:
    """Where a reference belongs in a shared library: under the folder for its kind, inside the folder of the
    reference it is part of when that one is shared here (courses/<course>/videos/<lecture>), else at the top. A
    book is always at the top: every course that uses it shares the one."""
    kind = str(meta.get("kind") or "other").strip().lower()
    place = KIND_FOLDERS.get(kind, KIND_FOLDERS["other"])
    whole = str(meta.get("part_of") or "").strip() if kind != "book" else ""
    parents = [folder for folder in folders if whole and folder.name == whole and ref_id not in folder.parts]
    return (parents[0] if parents else root) / place / ref_id


def _copy_in(library: Library, ref_id: str, root: Path) -> dict:
    """Copy one reference from the own library into the shared checkout at `root`, filed under its kind."""
    if not library.has_files(ref_id):
        raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    if library.library_of(ref_id) != OWN:
        raise RefsError(f"'{ref_id}' comes from the shared library '{library.library_of(ref_id)}' already. To change "
                        f"it, copy it with `course refs copy {ref_id}`, change the copy, then share that")
    source = library.ref_dir(ref_id)
    index = source / CONTEXT_FILE
    try:
        meta, _ = frontmatter.split(index.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RefsError(f"{index}: {exc}") from exc

    folders = _ref_folders(root)
    dest = _filed_at(root, ref_id, meta, folders)
    earlier = [folder for folder in folders if folder.name == ref_id]
    staging = root / f".sharing-{ref_id}"
    try:
        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(source, staging, ignore=without_parts(source))
        for folder in earlier:  # the shared copy, wherever it was filed, gives way to the new one, keeping its parts
            for kind in kind_folders_in(folder):
                shutil.move(str(kind), str(staging / kind.name))
            shutil.rmtree(folder)
        dest.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(dest)
    except OSError as exc:
        raise RefsError(f"could not copy {source} to {dest}: {exc}. Close anything using those files, "
                        f"then share it again") from exc
    copied = {"ref": ref_id, "path": str(dest), "replaced": bool(earlier), "page_images": make_pages(dest)}
    if dest.parent.parent != root:
        copied["part_of"] = dest.parent.parent.name
    return copied


def _finish(root: Path, copied: list[dict]) -> dict:
    """After copying references in: the homepage, one check of the whole library, one version raised."""
    _write_homepage(root)
    found = check(root)
    ids = {entry["ref"] for entry in copied}
    result: dict = {}
    if version := _bump_version(root):
        result["version"] = version
    problems = [problem for problem in found["problems"] if problem.get("ref") in ids]
    if problems:
        result["problems"] = problems  # copied, but `course refs check` will fail until these are fixed
    names = " ".join(sorted(ids))
    result["next_step"] = (f"Review, commit and push the changes in {root}. Once people update the plugin they "
                           f"have the shared copies; you can then remove your own with `course refs remove` "
                           f"({names}), which until then hide the shared ones.")
    return result


def _own_parts(library: Library, ref_id: str) -> list[str]:
    """The references of the own library that go with this one: those that are part of it, such as the papers a course
    uses, and the books it links, which stand by themselves."""
    parts = [ref["ref"] for ref in library.list(where={"part_of": ref_id})["references"]
             if ref["library"] == OWN and ref.get("part_of") == ref_id]
    linked = {use["ref"] for use in library.show(ref_id).get("uses", []) if use.get("in_library")}
    return parts + [ref["ref"] for ref in library.list(kind="book")["references"]
                    if ref["library"] == OWN and ref["ref"] in linked and ref["ref"] != ref_id]


def share(library: Library, ref_id: str, root: Path) -> dict:
    """Copy a reference from the own library into the shared library checked out at `root`, with its own parts, so a
    course arrives with the works it uses."""
    if parts := _own_parts(library, ref_id) if library.has_files(ref_id) else []:
        return share_many(library, [ref_id, *parts], root)
    target = read_marker(root)
    root = target.path
    copied = _copy_in(library, ref_id, root)
    return {**copied, "library": target.name, **_finish(root, [copied])}


def share_many(library: Library, ref_ids: list[str], root: Path) -> dict:
    """Copy several references in, then check the library and raise its version once."""
    target = read_marker(root)
    root = target.path
    for ref_id in ref_ids:  # every one must be shareable before any is copied
        if not library.has_files(ref_id):
            raise RefsError(f"no reference with id '{ref_id}'; `course refs list` shows what is in the library")
    ids = list(dict.fromkeys(ref_ids))
    # A part goes inside the reference it is part of, so that one is shared first.
    parts = {ref_id for ref_id in ids if _ref_meta(library.ref_dir(ref_id)).get("part_of") in ids}
    copied = [_copy_in(library, ref_id, root) for ref_id in [*(i for i in ids if i not in parts),
                                                              *(i for i in ids if i in parts)]]
    return {"library": target.name, "shared": copied, **_finish(root, copied)}


def check(root: Path, fix: bool = False) -> dict:
    """Everything wrong with a shared library checkout, for review before it is published."""
    target = read_marker(root)
    root = target.path
    problems: list[dict] = []
    folders = _ref_folders(root)
    kind_folders = set(KIND_FOLDERS.values())
    for path in sorted(root.iterdir()):
        if path.is_dir() and not path.name.startswith(".") and path.name not in PLUGIN_FOLDERS and path not in folders:
            if path.name in kind_folders:
                strays = [p for p in sorted(path.iterdir()) if not p.name.startswith(".") and p not in folders]
                problems += [{"path": str(p), "problem": f"not a reference: {path.name}/ holds only reference folders, "
                                                         f"each with an index.md and a lowercase id for a name"}
                             for p in strays]
                continue
            problems.append({"path": str(path), "problem": "not a reference: a reference is a folder with an index.md "
                                                           "and a lowercase id for a name, filed under the folder for "
                                                           f"its kind ({', '.join(sorted(kind_folders))})"})
    for folder in folders:  # a reference's own kind folders hold only its parts
        for kind in kind_folders_in(folder):
            problems += [{"path": str(p), "problem": f"not a reference: {kind.name}/ inside a reference holds only "
                                                     f"the references that are part of it, each a folder with an "
                                                     f"index.md and a lowercase id for a name"}
                         for p in sorted(kind.iterdir()) if not p.name.startswith(".") and p not in folders]
    upgraded = []
    page_images: dict[str, dict] = {}  # with --fix: each reference whose pages were made into pictures
    slimmed: dict[str, dict] = {}  # with --fix: each reference whose pictures were merged or shrunk
    for folder in folders:
        if unviewable_media(folder):
            if fix and convert_media(folder)["converted"]:
                upgraded.append(folder.relative_to(root).as_posix())
            for picture in unviewable_media(folder):
                problems.append({"ref": folder.name, "path": str(folder / picture),
                                 "problem": "a figure that is not PNG, JPG or an animated GIF, which browsers and image readers may not "
                                            "show; " + ("no converter here can read it: convert it by hand and point "
                                                        "its links at the new file" if fix else
                                                        "run `course refs check --fix` to convert it to PNG")})
        if fix:
            slim = slim_media(folder)  # one copy of each picture, none oversized
            if slim["merged"] or slim["shrunk"] or slim.get("descriptions_copied"):
                slimmed[folder.relative_to(root).as_posix()] = {
                    "copies_merged": len(slim["merged"]), "shrunk": len(slim["shrunk"]), "saved_mb": slim["saved_mb"],
                    **({"descriptions_dropped": slim["descriptions_dropped"]} if slim.get("descriptions_dropped") else {}),
                    **({"descriptions_copied": slim["descriptions_copied"]} if slim.get("descriptions_copied") else {})}
        if behind := outdated_pages(folder):
            if fix:
                page_images[folder.relative_to(root).as_posix()] = make_pages(folder)
            else:
                problems.append({"ref": folder.name, "path": str(folder / "media" / "pages"),
                                 "problem": f"pages not made into pictures, or changed since: {', '.join(behind[:5])}"
                                            f"{f' and {len(behind) - 5} more' if len(behind) > 5 else ''}; run "
                                            f"`course refs check --fix`"})
        for file, picture in broken_pictures(folder):
            problems.append({"ref": folder.name, "path": str(folder / file),
                             "problem": f"shows a picture that leads to no file: {picture}; store the picture under "
                                        f"media/ and point the link at it, or take the picture out"})
        if fix and mark_unchecked_pages(folder):
            upgraded.append(folder.relative_to(root).as_posix())
        elif not fix:
            for file in mark_unchecked_pages(folder, write=False):
                problems.append({"ref": folder.name, "path": str(folder / file),
                                 "problem": "its slide list is out of date with its pages or with the outlines of the "
                                            "course's lecture videos; run `course refs check --fix`"})
    seen: dict[str, Path] = {}
    for folder in folders:
        meta = _ref_meta(folder)
        kind = str(meta.get("kind") or "other").strip().lower()
        expected = _filed_at(root, folder.name, meta, folders)
        if kind == "book" and meta.get("part_of"):
            problems.append({"ref": folder.name, "path": str(folder),
                             "problem": f"a book that is part of {meta['part_of']}: a book stands by itself, and every "
                                        f"course that uses it links the one; take its part_of out"})
        if folder != expected:
            whole = f" that is part of {expected.parent.parent.name}" if expected.parent.parent != root else ""
            problems.append({"ref": folder.name, "path": str(folder),
                             "problem": f"filed in the wrong place: a {kind}{whole} belongs in "
                                        f"{expected.relative_to(root).as_posix()}/; move it there (git mv) and run "
                                        f"`course refs check --fix`"})
        if folder.name in seen:
            problems.append({"ref": folder.name, "path": str(folder),
                             "problem": f"two folders for one id, {seen[folder.name]} and {folder}; keep one"})
        seen.setdefault(folder.name, folder)
    for folder in folders:
        if any(folder.glob(f"{DB_NAME}*")):
            problems.append({"ref": folder.name, "problem": f"holds a {DB_NAME}, which is a local index; delete it"})
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        with Library(Path(scratch), shared=[target]) as index:
            result = index.reindex()
            missing = index.not_collected()
            broken = index.broken_links()
            borrowed = index.borrowed_works()
            books = [ids for ids in index.held_works("book").values() if len(ids) > 1]
    problems += [{"ref": entry["ref"], "problem": entry["reason"]} for entry in result["failed"]]
    problems += [{"ref": entry["ref"], "file": entry["file"], "problem": f"broken link: {entry['problem']} "
                                                                     f"(in: {entry['line']})"} for entry in broken]
    problems += [{"ref": other, "problem": f"the same book as {ids[0]}: the library holds a book once; keep one, and "
                                          f"point the links to the other at it"} for ids in books for other in ids[1:]]
    for entry in borrowed:
        held = f", which is part of {entry['held_by']}" if entry.get("held_by") else ""
        problems.append({"ref": entry["ref"], "file": entry["file"],
                         "problem": f"links {entry['target']}{held}, a work this course does not hold; a course holds "
                                    f"a copy of every paper it uses, as a part of it (`course refs link ... --part-of "
                                    f"{entry['ref']}`) (in: {entry['line']})"})
    for entry in result["skipped_files"]:
        file = Path(entry["file"])
        ref = file.relative_to(root).parts[0] if file.is_relative_to(root) else None
        problems.append({**({"ref": ref} if ref else {}), "file": entry["file"],
                         "problem": f"left out of search: {entry['reason']}"})
    home = root / HOME_FILE
    expected = homepage(root)
    current = home.read_text(encoding="utf-8") if home.is_file() else None
    fixed = []
    if current != expected:
        if fix:
            _write_homepage(root)
            fixed.append(HOME_FILE)
        else:
            problems.append({"path": str(home), "problem": "out of date with the references; run "
                                                           "`course refs check --fix` to rewrite it"})
    fixed += upgraded
    found = {"library": target.name, "path": str(target.path), "references": len(folders),
             "sections": sum(result["indexed"].values()), "problems": problems, **({"fixed": fixed} if fixed else {}),
             **({"figures_slimmed": slimmed} if slimmed else {}), **({"page_images": page_images} if page_images else {})}
    if warnings := [warning for folder in folders for warning in _assessment_warnings(folder)]:
        # Not problems: the library can be published as it is, but these cannot be searched or compared.
        found["warnings"] = warnings
    if missing:
        # Not a problem: a course may name a reading before it is collected. This is what is still to collect.
        found["not_collected"] = missing
    return found
