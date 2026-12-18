"""Bring a figure from the reference library into a course, and keep a record of where it came from.

Whether a figure may be reused is the instructor's decision. What the tool does is make
it easy to credit: every borrowed asset is listed in text/credits.md with its source.
"""

import posixpath
import shutil
from pathlib import Path

from course_copilot import frontmatter
from course_copilot.content import find_node, place_course_wide
from course_copilot.markdown import link, link_target
from course_copilot.model import Course
from course_copilot.refs.store import Library
from course_copilot.kits import CREDITS_FILE
from course_copilot.workspace import MEDIA_DIR, scan

ASSETS_DIR = f"{MEDIA_DIR}/figures"
_HEADER = "| Asset | Source | Where in it | Link | Reference |\n| --- | --- | --- | --- | --- |"
_INTRO = """# Credits

Where the pictures and other assets borrowed for this course came from. A row is added each time
`course refs use` copies something in; edit a row to correct it, or add rows by hand.
"""


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def use_figure(library: Library, key: str, root: Path, course: Course, item: str | None = None) -> dict:
    """Copy one figure into the course and record its source. Returns what is needed to place and credit it."""
    root = root.resolve()
    figure = library.figure(key)
    source = Path(figure["image"])
    asset = f"{ASSETS_DIR}/{figure['ref']}/{source.name}"
    target = root / asset
    if target.exists() and target.read_bytes() != source.read_bytes():
        # Another picture of the same name from the same reference: keep both.
        asset = f"{ASSETS_DIR}/{figure['ref']}/{source.stem}-{figure['figure']}{source.suffix}"
        target = root / asset
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)

    online = figure.get("url") if "://" in str(figure.get("url") or "") else None
    named = f"*{figure['title']}*" + (f", {figure['author']}" if figure.get("author") else "")
    credit = f"Source: {named}, {figure['where']}." + (f" {online}" if online else "")

    path = root / CREDITS_FILE
    if path.is_file():
        text = path.read_text(encoding="utf-8").rstrip()
    else:
        text = frontmatter.join({"type": "credits"}, _INTRO).rstrip()
    if _HEADER.splitlines()[0] not in text:
        text += f"\n\n{_HEADER}"
    listed = f"](../{asset})" in text or f"](<../{asset}>)" in text
    if not listed:
        row = [link(source.name, f"../{asset}"), named, figure["where"], f"<{online}>" if online else "", f"`{figure['ref']}`"]
        text += "\n| " + " | ".join(row[:1] + [_cell(cell) for cell in row[1:]]) + " |"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8", newline="\n")
        place_course_wide(root, course, [CREDITS_FILE])

    place = asset
    result = {"figure": figure["figure"], "asset": asset}
    if item:
        nodes, _ = scan(root, course)
        node = find_node(nodes, item)
        place = posixpath.relpath(asset, posixpath.dirname(node.path))
        result["for"] = node.path
    alt = figure.get("description") or figure["where"]
    result.update({
        "markdown": f"![{alt.replace('[', '(').replace(']', ')')}]({link_target(place)})",
        "credit": credit,
        "credits_file": CREDITS_FILE,
        "already_listed": listed,
        "reference": figure["ref"],
        "next_step": (f"Put the credit line under the figure, and add `{figure['ref']}` to the `references` "
                      "field of the file that uses it."),
    })
    if not item:
        result["note"] = "the link is written from the course root; pass --in <file id> for one that works inside a file"
    return result
