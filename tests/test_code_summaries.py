"""A course's code reads as code, templates included, and can carry a summary above it that survives a re-add."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.refs.store import summary_in
from course_copilot.cli import main


def run(*args: str, ok: bool = True) -> dict:
    result = CliRunner().invoke(main, list(args))
    payload = json.loads(result.stdout)
    assert payload["ok"] is ok, payload
    return payload


@pytest.fixture
def refs(tmp_path: Path):
    library = tmp_path / "library"

    def call(*args: str, ok: bool = True) -> dict:
        return run("refs", "--library", str(library), *args, ok=ok)

    call.path = library
    return call


TEMPLATE = """@import crud.Book

@param Book book

<html>
  <body>
    <form action="" method="POST">
      <input type="text" id="title" name="title" value="${book.title}"/>
      <input type="submit" value="Save"/>
    </form>
  </body>
</html>
"""


@pytest.fixture
def demo(tmp_path: Path) -> Path:
    folder = tmp_path / "crud-demo"
    (folder / "jte").mkdir(parents=True)
    (folder / "jte" / "edit.html").write_text(TEMPLATE, encoding="utf-8")
    (folder / "about.html").write_text("<html><body><h1>About</h1><p>A plain page.</p></body></html>", encoding="utf-8")
    (folder / "App.java").write_text("class App {\n  // TODO: add the delete route\n}\n", encoding="utf-8")
    (folder / "README.md").write_text("# CRUD demo\n\nA small web app.\n", encoding="utf-8")
    return folder


def text_of(refs, ref: str, file: str) -> str:
    return (refs.path / ref / "text" / file).read_text(encoding="utf-8")


def test_a_page_template_is_read_as_code_and_a_plain_page_as_a_page(refs, demo: Path):
    ref = refs("add", str(demo), "--kind", "course", "--title", "Demo")["ref"]
    template = text_of(refs, ref, "jte/edit.html.md")
    assert "```html\n@import crud.Book" in template and 'value="${book.title}"' in template
    assert "```" not in text_of(refs, ref, "about.html.md") and "A plain page." in text_of(refs, ref, "about.html.md")


def test_a_file_with_no_text_is_reported_as_skipped_not_added(refs, tmp_path: Path):
    folder = tmp_path / "site"
    folder.mkdir()
    (folder / "empty.html").write_text("<html><head><style>p { color: red; }</style></head><body></body></html>",
                                       encoding="utf-8")
    (folder / "page.md").write_text("# Page\n\nWords.\n", encoding="utf-8")
    added = refs("add", str(folder), "--kind", "course", "--title", "Site")
    assert added["sources"][0]["files"] == ["page.md"]
    assert {"file": "empty.html", "reason": "no text after conversion"} in added["skipped"]


def test_a_summary_sits_above_the_code_is_searchable_and_survives_a_re_add(refs, demo: Path, tmp_path: Path):
    ref = refs("add", str(demo), "--kind", "course", "--title", "Demo")["ref"]
    summary = tmp_path / "summary.md"
    summary.write_text("The web app's routes; students add the delete route.\n", encoding="utf-8")
    refs("summarize", ref, "App.java.md", str(summary))
    meta, body = frontmatter.split(text_of(refs, ref, "App.java.md"))
    assert "summary" not in meta  # the text is its one record
    assert summary_in(body) == "The web app's routes; students add the delete route."
    assert body.index("# App.java") < body.index("## Summary") < body.index("## Code") < body.index("```java")
    hit = refs("search", "delete route students", "--ref", ref)["results"][0]
    assert hit["locator"].endswith("Summary") and hit["content"] == "described" and hit["based_on"] == "viewing"
    code = refs("search", "TODO", "--ref", ref)["results"][0]
    assert code["locator"].endswith("Code") and code["content"] == "extracted"

    summary.write_text("- The routes of a CRUD app\n- TODO: the delete route\n", encoding="utf-8")
    refs("summarize", ref, "App.java.md", str(summary))  # again: replaced, not added twice
    assert text_of(refs, ref, "App.java.md").count("## Summary") == 1

    refs("add", str(demo / "App.java"), "--into", ref, "--replace")
    meta, body = frontmatter.split(text_of(refs, ref, "App.java.md"))
    assert "TODO: the delete route" in summary_in(body) and body.count("## Summary") == 1 and "class App" in body
    assert "summary" not in meta


def test_a_summary_is_only_for_a_source_file_not_in_pages(refs, demo: Path, tmp_path: Path):
    ref = refs("add", str(demo), "--kind", "course", "--title", "Demo")["ref"]
    note = tmp_path / "gone.md"
    note.write_text("# Old exams\n\nBehind a sign-in.\n", encoding="utf-8")
    refs("write", ref, str(note), "--name", "missing-exams.md", "--title", "Missing: exams", "--based-on", "description",
         "--role", "missing")
    summary = tmp_path / "summary.md"
    summary.write_text("A summary.\n", encoding="utf-8")
    assert "not text taken from the source" in refs("summarize", ref, "missing-exams.md", str(summary), ok=False)["error"]
    summary.write_text("# A heading\n\nText.\n", encoding="utf-8")
    assert "no headings" in refs("summarize", ref, "App.java.md", str(summary), ok=False)["error"]


def test_a_summary_can_be_taken_away(refs, demo: Path, tmp_path: Path):
    ref = refs("add", str(demo), "--kind", "course", "--title", "Demo")["ref"]
    summary = tmp_path / "summary.md"
    summary.write_text("The CRUD app's routes.\n", encoding="utf-8")
    refs("summarize", ref, "App.java.md", str(summary))
    removed = refs("summarize", ref, "App.java.md", "--remove")
    meta, body = frontmatter.split(text_of(refs, ref, "App.java.md"))
    assert removed["removed"] is True and "summary" not in meta
    assert "## Summary" not in body and "## Code" not in body and "class App" in body
    assert refs("summarize", ref, "App.java.md", "--remove")["removed"] is False
