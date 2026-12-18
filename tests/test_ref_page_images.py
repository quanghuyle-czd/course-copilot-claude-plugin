"""Pictures of a reference's PDF pages: made when it is shared, kept up to date, and left alone by the rest."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from PIL import Image

from course_copilot.cli import main
from course_copilot.refs import page_images as pages


def make_pdf(path: Path, *colors: str) -> Path:
    sheets = [Image.new("RGB", (400, 300), color) for color in colors]
    sheets[0].save(path, save_all=True, append_images=sheets[1:])
    return path


@pytest.fixture
def run(tmp_path: Path, monkeypatch):
    shared = tmp_path / "shared"
    monkeypatch.setenv("COURSE_SHARED_REFS", "")

    def run(*args: str, ok: bool = True) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(tmp_path / "own"), *args])
        payload = json.loads(result.stdout)
        assert payload["ok"] is ok, payload
        return payload

    run("new-library", str(shared), "--title", "Shared")
    run("add", str(make_pdf(tmp_path / "slides.pdf", "white", "white", "red")), "--kind", "course", "--id", "course-a")
    run.shared = shared
    run.folder = shared / "courses" / "course-a"
    return run


def share(run) -> dict:
    return run("share", "course-a", "--path", str(run.shared))


def test_sharing_makes_a_picture_of_each_page(run):
    assert share(run)["page_images"] == {"pages": 3}
    made = run.folder / "media" / "pages" / "slides.pdf"
    assert sorted(path.name for path in made.iterdir()) == ["page-1.webp", "page-2.webp", "page-3.webp"]
    with Image.open(made / "page-3.webp") as page:
        assert page.size == (1400, 1050) and page.getpixel((700, 500))[0] > 200 > 60 > page.getpixel((700, 500))[1]
    assert run("check", "--path", str(run.shared))["problems"] == []


def test_tidying_media_leaves_them_alone(run):
    share(run)
    fixed = run("check", "--fix", "--path", str(run.shared))  # converts WebP and merges twins, of figures
    assert "page_images" not in fixed and "figures_slimmed" not in fixed
    names = {path.name for path in (run.folder / "media" / "pages" / "slides.pdf").iterdir()}
    assert names == {"page-1.webp", "page-2.webp", "page-3.webp"}  # 1 and 2 are the same picture, and both stay


def test_only_a_changed_pdf_is_done_again(run, tmp_path):
    share(run)
    assert pages.make(run.folder) == {"pages": 0}
    make_pdf(run.folder / "raw" / "slides.pdf", "blue")
    problems = run("check", "--path", str(run.shared), ok=False)["problems"]
    assert len(problems) == 1 and "slides.pdf" in problems[0]["problem"]
    assert run("check", "--fix", "--path", str(run.shared))["page_images"] == {"courses/course-a": {"pages": 1}}
    assert [path.name for path in (run.folder / "media" / "pages" / "slides.pdf").iterdir()] == ["page-1.webp"]

    (run.folder / "raw" / "slides.pdf").unlink()
    pages.make(run.folder)
    assert not (run.folder / "media" / "pages").exists()


def test_a_search_result_names_its_page_picture(run, tmp_path, monkeypatch):
    from test_refs import make_pdf as make_text_pdf

    (tmp_path / "notes.pdf").write_bytes(make_text_pdf(["Nothing here", "Zanzibar sampling"]))
    run("add", str(tmp_path / "notes.pdf"), "--kind", "course",
        "--id", "course-b")
    run("rename", "course-b", "notes.pdf.md", "lecture-notes.pdf.md")  # the PDF keeps its name
    run("share", "course-b", "--path", str(run.shared))
    run("remove", "course-b")
    monkeypatch.setenv("COURSE_SHARED_REFS", str(run.shared))
    view = run("search", "zanzibar")["results"][0]["view"]
    assert view["page"] == 2 and Path(view["image"]) == (
        run.shared / "courses" / "course-b" / "media" / "pages" / "notes.pdf" / "page-2.webp")


def test_what_cannot_be_read_is_said_once(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "broken.pdf").write_bytes(b"not a pdf")
    (raw / "pointer.pdf").write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n")
    assert pages.make(tmp_path) == {"pages": 0, "unreadable": ["broken.pdf"]}
    assert pages.outdated(tmp_path) == []
