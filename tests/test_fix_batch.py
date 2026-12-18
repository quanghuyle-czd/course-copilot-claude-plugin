"""`course refs fix --batch`: many pages' transcriptions in one call, the same as one at a time, indexed once."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.refs.store import Library

DECK = ("## Page 1\n\n**Group by**\n\n_An earlier build of the slide completed on page 2 (build 1 of 2)._ "
        "_What it shows:_\n\nname Revenue year\n\n## Page 2\n\n**Group by**\n\nAll rows.\n\n"
        "![Described: a grouped table.](../media/d/p2.png)\n\n## Page 3\n\nHaving filters groups.\n")
NOTES = "## Page 1\n\nB+ trees keep keys sorted.\n\n## Page 2\n\nA node splits when full.\n"
PAGES = [  # (file, page, transcription), two of one file one after the other
    ("d.pdf.md", 1, "| name | Revenue | year |\n|---|---|---|\n| Acme | 100000 | 1995 |"),
    ("d.pdf.md", 2, "**GROUP BY** gathers rows with equal keys."),
    ("notes.pdf.md", 2, "A **node** splits when it is full; its median key moves up."),
    ("d.pdf.md", 3, "`HAVING` filters whole groups."),
]


def make_library(root: Path) -> Library:
    lib = Library(root)
    folder = root / "deck"
    (folder / "text").mkdir(parents=True)
    (folder / "context.md").write_text(frontmatter.join({"type": "reference", "id": "deck", "title": "Deck",
                                                         "kind": "course", "origin": "x", "added": "2026-12-09"}, ""),
                                       encoding="utf-8")
    for name, body in [("d.pdf.md", DECK), ("notes.pdf.md", NOTES)]:
        (folder / "text" / name).write_text(frontmatter.join({"type": "reference-text", "content": "extracted"}, body),
                                            encoding="utf-8")
    lib.index("deck")
    return lib


def write_pages(folder: Path, pages=PAGES) -> list[dict]:
    folder.mkdir(exist_ok=True)
    entries = []
    for number, (file, page, text) in enumerate(pages):
        path = folder / f"{number}.md"
        path.write_text(text + "\n", encoding="utf-8")
        entries.append({"file": file, "page": page, "path": str(path)})
    return entries


def texts(root: Path) -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted((root / "deck" / "text").glob("*.md"))}


def test_a_batch_writes_what_the_same_fixes_one_at_a_time_write(tmp_path):
    one = make_library(tmp_path / "one")
    for file, page, text in PAGES:
        one.fix_page("deck", file, page, text + "\n")
    many = make_library(tmp_path / "many")
    result = many.fix_pages("deck", write_pages(tmp_path / "pages"))
    assert result["applied"] == len(PAGES) and result["failed"] == [] and result["links_lost"] == []
    assert texts(tmp_path / "many") == texts(tmp_path / "one")
    _, deck = frontmatter.split(texts(tmp_path / "many")["d.pdf.md"])
    # The build step under its pointer, the page's picture kept, the pages in their places.
    assert "(build 1 of 2)._ _What it shows:_\n\n| name | Revenue | year |" in deck
    assert "![Described: a grouped table.](../media/d/p2.png)" in deck and "`HAVING` filters" in deck
    for query in ["median key", "HAVING groups", "GROUP BY equal keys"]:
        assert ([r["section"] for r in many.search(query)["results"]] ==
                [r["section"] for r in one.search(query)["results"]] != [])


def test_the_index_is_built_once_for_the_whole_batch(tmp_path, monkeypatch):
    lib = make_library(tmp_path / "lib")
    calls = []
    original = Library.index
    monkeypatch.setattr(Library, "index", lambda self, ref_id, *a, **k: calls.append(ref_id) or original(
        self, ref_id, *a, **k))
    lib.fix_pages("deck", write_pages(tmp_path / "pages"))
    assert calls == ["deck"]
    calls.clear()
    lib.fix_page("deck", "d.pdf.md", 3, "Once more.")  # one page alone is indexed as before
    assert calls == ["deck"]
    calls.clear()
    assert lib.fix_pages("deck", [{"file": "nope.md", "page": 1, "path": "x"}])["applied"] == 0
    assert calls == []  # nothing changed, nothing to index


def test_a_bad_page_is_reported_and_the_others_still_apply(tmp_path):
    lib = make_library(tmp_path / "lib")
    good = write_pages(tmp_path / "pages")
    empty = tmp_path / "pages" / "empty.md"
    empty.write_text("  \n", encoding="utf-8")
    entries = [good[0], {"file": "d.pdf.md", "page": 9, "path": good[1]["path"]},
               {"file": "nope.pdf.md", "page": 1, "path": good[1]["path"]},
               {"file": "d.pdf.md", "page": 2, "path": str(tmp_path / "missing.md")},
               {"file": "d.pdf.md", "page": 2, "path": str(empty)},
               {"file": "d.pdf.md", "page": "2", "path": good[1]["path"]}, "d.pdf.md",
               good[2]]
    result = lib.fix_pages("deck", entries)
    assert result["applied"] == 2
    failed = [(entry["file"], entry["page"]) for entry in result["failed"]]
    assert failed == [("d.pdf.md", 9), ("nope.pdf.md", 1), ("d.pdf.md", 2), ("d.pdf.md", 2), ("d.pdf.md", "2"),
                      (None, None)]
    errors = [entry["error"] for entry in result["failed"]]
    assert "no page 9" in errors[0] and "not a text file" in errors[1] and "cannot read" in errors[2]
    assert "empty" in errors[3] and "page number" in errors[4] and "not an object" in errors[5]
    meta, _ = frontmatter.split(texts(tmp_path / "lib")["d.pdf.md"])
    assert meta["transcribed_pages"] == "1"
    assert "median key" in texts(tmp_path / "lib")["notes.pdf.md"]


def run(*args: str, ok: bool = True, stdin: str | None = None) -> dict:
    result = CliRunner().invoke(main, list(args), input=stdin)
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    assert result.exit_code == (0 if ok else 1)
    return payload


@pytest.fixture
def refs(tmp_path: Path):
    library = tmp_path / "library"

    def call(*args: str, ok: bool = True, stdin: str | None = None) -> dict:
        return run("refs", "--library", str(library), *args, ok=ok, stdin=stdin)

    call.path = library
    return call


def test_the_cli_batch_keeps_or_loses_links_as_single_fixes_do(refs, tmp_path: Path):
    from test_refs import make_pdf

    folder = tmp_path / "Course"
    folder.mkdir()
    (folder / "topic08.pdf").write_bytes(make_pdf(["Isolation levels", "JDBC PreparedStatements for HW6",
                                                   "HW6 and more"]))
    (folder / "hw6.md").write_text("# HW6\n\nWe use JDBC.\n", encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--no-render")["ref"]
    refs("link-text", ref, "topic08.pdf.md", "--page", "2", "--words", "for HW6", "--to", "hw6.md")
    refs("link-text", ref, "topic08.pdf.md", "--page", "3", "--words", "HW6", "--to", "hw6.md")
    entries = write_pages(tmp_path / "pages", [("topic08.pdf.md", 2, "**JDBC** PreparedStatements for HW6"),
                                               ("topic08.pdf.md", 3, "Homework six and more")])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(entries), encoding="utf-8")

    result = refs("fix", ref, "--batch", str(manifest))
    assert result["applied"] == 2 and result["failed"] == [] and result["links_kept"] == 1
    assert [(entry["file"], entry["page"], entry["words"], entry["to"]) for entry in result["links_lost"]] == [
        ("topic08.pdf.md", 3, "HW6", "hw6.md")]
    slides = (refs.path / ref / "text" / "topic08.pdf.md").read_text(encoding="utf-8")
    assert "**JDBC** PreparedStatements [for HW6](hw6.md)" in slides
    assert frontmatter.split(slides)[0]["transcribed_pages"] == "2-3"

    # From standard input; a bad page makes the call fail but still applies the rest.
    bad = [entries[0], {"file": "topic08.pdf.md", "page": 7, "path": entries[1]["path"]}]
    result = refs("fix", ref, "--batch", "-", stdin=json.dumps(bad), ok=False)
    assert result["applied"] == 1 and [entry["page"] for entry in result["failed"]] == [7]

    # Either one page or a batch.
    assert "not both" in refs("fix", ref, "topic08.pdf.md", entries[0]["path"], "--page", "2", "--batch",
                              str(manifest), ok=False)["error"]
    assert "--batch" in refs("fix", ref, "topic08.pdf.md", ok=False)["error"]
    manifest.write_text("{not json", encoding="utf-8")
    assert "not valid JSON" in refs("fix", ref, "--batch", str(manifest), ok=False)["error"]
