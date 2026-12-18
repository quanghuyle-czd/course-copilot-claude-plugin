import json
import shutil
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter, markdown as markdown_links
from course_copilot.cli import main
from course_copilot.refs import parse
from course_copilot.refs.split import first_heading, split_long, split_markdown


@pytest.fixture
def lib(tmp_path: Path) -> Path:
    return tmp_path / "library"


@pytest.fixture
def refs(lib: Path):
    def run(*args: str, ok: bool = True) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(lib), *args])
        payload = json.loads(result.stdout)
        assert payload["ok"] is ok, payload
        assert result.exit_code == (0 if ok else 1)
        return payload

    return run


@pytest.fixture
def course_dir(tmp_path: Path) -> Path:
    """A small reference course: two markdown lessons, one in a subfolder, plus files to skip."""
    folder = tmp_path / "Intro Stats"
    (folder / "week 1").mkdir(parents=True)
    (folder / "overview.md").write_text(
        "---\ntitle: Course overview\n---\n# Overview\n\nThis course teaches descriptive statistics.\n"
    )
    (folder / "week 1" / "sampling.md").write_text(
        "# Sampling\n\nWhy we sample.\n\n## Sampling bias\n\nA biased sample misrepresents the population.\n\n"
        "```\n# not a heading\n```\n\n## Random sampling\n\nEvery member has an equal chance of selection.\n"
    )
    (folder / "video.mp4").write_bytes(b"\x00\x01")
    (folder / ".hidden.md").write_text("# Hidden\n\nSecret text.\n")
    return folder


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of text per page."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(count))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_epub(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf"/></rootfiles></container>',
        )
        archive.writestr(
            "OEBPS/content.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<metadata><dc:title>Thinking in Bets</dc:title><dc:creator>A. Author</dc:creator></metadata>"
            '<manifest><item id="c1" href="ch1.xhtml"/><item id="c2" href="ch2.xhtml"/></manifest>'
            '<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>',
        )
        archive.writestr("OEBPS/ch1.xhtml", "<html><body><h1>Decisions</h1><p>Outcomes are not decisions.</p></body></html>")
        archive.writestr("OEBPS/ch2.xhtml", "<html><body><h1>Calibration</h1><p>State your confidence.</p></body></html>")


def test_add_folder_writes_readable_markdown_with_metadata_and_links(refs, lib: Path, course_dir: Path):
    added = refs("add", str(course_dir), "--kind", "course")
    assert added["ref"] == "intro-stats"
    assert added["documents"] == 2
    assert added["ignored_files"] == 1  # the video; the hidden file is not even counted

    folder = lib / "intro-stats"
    # context.md says what the reference is; index.md, written by the tool alone, lists it.
    meta, _ = frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))
    assert meta["type"] == "reference" and meta["id"] == "intro-stats" and meta["kind"] == "course"
    index_meta, body = frontmatter.split((folder / "index.md").read_text(encoding="utf-8"))
    assert index_meta == {"type": "reference-index", "ref": "intro-stats"} and "(context.md)" in body
    assert "url" not in meta and str(course_dir) not in json.dumps(meta, default=str)  # no path on this computer
    # index.md links forward to every text file...
    assert "- [Course overview](text/overview.md)" in body
    assert "- [Sampling](<text/week 1/sampling.md>)" in body

    # ...and every text file points back to its reference, its index and its original.
    text = folder / "text" / "week 1" / "sampling.md"
    meta, body = frontmatter.split(text.read_text(encoding="utf-8"))
    assert meta == {
        "type": "reference-text",
        "ref": "intro-stats",
        "title": "Sampling",
        "content": "extracted",
        "original": "../../raw/week 1/sampling.md",
    }
    assert (text.parent / meta["original"]).resolve() == folder / "raw" / "week 1" / "sampling.md"
    assert body.lstrip().startswith("# Sampling")
    # The original's own metadata block is replaced in text/ but kept untouched in raw/.
    assert "Course overview" not in frontmatter.split((folder / "text" / "overview.md").read_text(encoding="utf-8"))[1]
    assert (folder / "raw" / "overview.md").read_text(encoding="utf-8").startswith("---\ntitle: Course overview")


def test_search_get_show_list(refs, course_dir: Path):
    refs("add", str(course_dir), "--kind", "course", "--author", "Dr. Example")

    # Natural-language punctuation must not break the query.
    hits = refs("search", "what's a biased sample? (population)")["results"]
    assert hits[0]["locator"] == "week 1/sampling.md › Sampling > Sampling bias"
    assert hits[0]["ref"] == "intro-stats"
    assert Path(hits[0]["path"]).is_file()

    section = refs("get", str(hits[0]["section"]))
    assert section["text"].startswith("A biased sample misrepresents the population.")
    assert "# not a heading" in section["text"]  # fenced code is not split as a heading
    assert section["author"] == "Dr. Example"
    assert refs("get", str(section["next"]))["locator"].endswith("Random sampling")

    assert refs("search", "biased", "--kind", "book")["results"] == []
    assert refs("search", "sampling descriptive", "--all")["results"] == []
    assert refs("search", "Secret")["results"] == []  # hidden files are not ingested

    outline = refs("show", "intro-stats")["sections"]
    assert [s["locator"] for s in outline] == [
        "overview.md › Overview",
        "week 1/sampling.md › Sampling",
        "week 1/sampling.md › Sampling > Sampling bias",
        "week 1/sampling.md › Sampling > Random sampling",
    ]
    listed = refs("list")["references"]
    assert [(r["ref"], r["kind"], r["sections"]) for r in listed] == [("intro-stats", "course", 4)]


def test_search_puts_full_matches_first_and_leaves_stray_matches_out(refs, course_dir: Path):
    refs("add", str(course_dir), "--kind", "course")
    # Every word present: the section about it, with nothing flagged.
    found = refs("search", "what is a biased sample of the population")
    assert found["results"][0]["locator"].endswith("Sampling bias") and "missing_words" not in found["results"][0]
    assert "note" not in found

    # Half the words or more: returned after any full matches, saying what is absent.
    found = refs("search", "random sampling of stratified clusters")
    assert [result["locator"].rsplit(" > ", 1)[-1] for result in found["results"]][0] == "Random sampling"
    assert found["results"][0]["missing_words"] == ["stratified", "clusters"]
    assert "No section contains all" in found["note"]

    # One stray word in common is not a match: the library has nothing on this.
    found = refs("search", "quantum chromodynamics course lattice")
    assert found["results"] == [] and "Nothing in the library matches" in found["note"]
    assert refs("search", "course")["results"][0]["locator"] == "overview.md › Overview"
    assert refs("search", "random sampling of stratified clusters", "--all")["results"] == []


def test_search_within_one_reference_returns_its_best_partial_matches(refs, course_dir: Path):
    refs("add", str(course_dir), "--kind", "course")
    # Across the library one shared word is not enough; asked of one reference, it is the best that reference has.
    assert refs("search", "quantum chromodynamics course lattice")["results"] == []
    found = refs("search", "quantum chromodynamics course lattice", "--ref", "intro-stats")
    assert found["results"][0]["locator"] == "overview.md › Overview"
    assert found["results"][0]["missing_words"] == ["quantum", "chromodynamics", "lattice"]
    assert "No section contains all" in found["note"]
    # Rows holding more of the words come before rows holding fewer.
    found = refs("search", "biased population quantum chromodynamics lattice", "--ref", "intro-stats")
    assert found["results"][0]["locator"].endswith("Sampling bias")
    assert found["results"][0]["missing_words"] == ["quantum", "chromodynamics", "lattice"]
    assert refs("search", "quantum chromodynamics", "--ref", "intro-stats")["results"] == []


def test_a_folder_is_named_by_its_readme_and_reports_what_it_could_not_take(refs, course_dir: Path):
    (course_dir / "README.md").write_text("# Statistics for the life sciences\n\nA first course.\n")
    (course_dir / "slides.key").write_bytes(b"keynote")
    added = refs("add", str(course_dir), "--kind", "course")
    assert added["title"] == "Statistics for the life sciences" and added["ref"] == "statistics-for-the-life-sciences"
    assert added["ignored_files"] == 2 and added["ignored"] == ["slides.key", "video.mp4"]


def test_duplicate_replace_and_remove(refs, lib: Path, course_dir: Path):
    refs("add", str(course_dir), "--kind", "course")
    assert "already exists" in refs("add", str(course_dir), "--kind", "course", ok=False)["error"]
    refs("add", str(course_dir), "--kind", "course", "--replace")
    assert len(refs("list")["references"]) == 1

    refs("remove", "intro-stats")
    assert not (lib / "intro-stats").exists()
    assert refs("list")["references"] == []
    assert refs("search", "sampling")["results"] == []
    assert "no reference" in refs("remove", "intro-stats", ok=False)["error"]
    # An id can never reach outside the library folder.
    assert "not a valid reference id" in refs("remove", "../library", ok=False)["error"]


def test_reindex_picks_up_hand_edits_and_deleted_folders(refs, lib: Path, course_dir: Path):
    refs("add", str(course_dir), "--kind", "course")
    refs("add", str(course_dir / "overview.md"), "--kind", "article", "--id", "extra")

    text = lib / "intro-stats" / "text" / "overview.md"
    text.write_text(text.read_text(encoding="utf-8") + "\n## Added by hand\n\nA note about heteroscedasticity.\n")
    context = lib / "intro-stats" / "context.md"
    context.write_text(context.read_text(encoding="utf-8").replace("title: Intro Stats", "title: Statistics 101"))
    shutil.rmtree(lib / "extra")

    result = refs("reindex")
    assert result["indexed"] == {"intro-stats": 5}
    assert result["dropped"] == ["extra"]
    hit = refs("search", "heteroscedasticity")["results"][0]
    assert hit["title"] == "Statistics 101"
    assert hit["locator"] == "overview.md › Overview > Added by hand"


def test_a_cloned_library_without_its_index_is_searchable(refs, lib: Path, course_dir: Path, tmp_path: Path):
    refs("add", str(course_dir), "--kind", "course")
    assert (lib / ".gitignore").read_text(encoding="utf-8").splitlines()[0] == "refs.db"

    # What git would carry: everything but the ignored index.
    (lib / "refs.db").unlink()
    result = refs("search", "biased sample")
    assert result["results"][0]["ref"] == "intro-stats"


def test_section_ids_survive_reindexing_and_edits_to_the_text(refs, lib: Path, course_dir: Path, tmp_path: Path):
    refs("add", str(course_dir), "--kind", "course")
    before = {entry["locator"]: entry["section"] for entry in refs("show", "intro-stats")["sections"]}
    assert len(set(before.values())) == len(before) == 4
    bias = before["week 1/sampling.md › Sampling > Sampling bias"]

    # Another reference arrives, the text under a heading is edited, and the whole index is rebuilt.
    refs("add", str(course_dir / "overview.md"), "--kind", "article", "--id", "extra")
    text = lib / "intro-stats" / "text" / "week 1" / "sampling.md"
    text.write_text(text.read_text(encoding="utf-8").replace("A biased sample", "Put simply, a biased sample"))
    (lib / "refs.db").unlink()
    refs("reindex")
    after = {entry["locator"]: entry["section"] for entry in refs("show", "intro-stats")["sections"]}
    assert after == before
    assert refs("get", bias)["text"].startswith("Put simply")
    assert refs("search", "biased")["results"][0]["section"] == bias

    # Sections that share a heading in one file still get ids of their own.
    twice = tmp_path / "twice.md"
    twice.write_text("# Notes\n\n## Example\n\nFirst example.\n\n## Example\n\nSecond example.\n")
    refs("add", str(twice), "--kind", "article", "--id", "twice")
    ids = [entry["section"] for entry in refs("show", "twice")["sections"]]
    assert len(set(ids)) == len(ids) == 2

    assert "search again" in refs("get", "0000000000", ok=False)["error"]


def test_a_broken_hand_edit_is_reported_and_never_makes_a_reference_vanish(refs, lib: Path, course_dir: Path):
    refs("add", str(course_dir), "--kind", "course")
    refs("add", str(course_dir / "overview.md"), "--kind", "article", "--id", "extra")
    index = lib / "intro-stats" / "context.md"  # where its metadata is
    good = index.read_text(encoding="utf-8")

    # A kind that does not exist: reindex fails and says why, and the old entries stay searchable.
    index.write_text(good.replace("kind: course", "kind: textbook"))
    result = refs("reindex", ok=False)
    assert "intro-stats" in result["error"]
    assert result["failed"][0]["ref"] == "intro-stats" and result["failed"][0]["still_searchable"] is True
    assert "kind must be one of" in result["failed"][0]["reason"]
    assert result["indexed"] == {"extra": 1} and result["dropped"] == []
    assert refs("search", "sampling bias")["results"][0]["ref"] == "intro-stats"
    assert refs("show", "intro-stats")["ref"] == "intro-stats"

    # Labels written by hand are read without regard to case.
    index.write_text(good.replace("kind: course", "kind: Course"))
    assert refs("reindex")["failed"] == []

    # A folder dropped into the library by hand is picked up the first time anything looks for it.
    (lib / "refs.db").unlink()
    assert {entry["ref"] for entry in refs("list")["references"]} == {"extra", "intro-stats"}

    # One that cannot be indexed at all is named wherever it would otherwise be silently missing.
    (lib / "refs.db").unlink()
    index.write_text(good.replace("kind: course", "kind: textbook"))
    listed = refs("list")
    assert [entry["ref"] for entry in listed["references"]] == ["extra"]
    assert listed["not_indexed"][0]["ref"] == "intro-stats"
    assert refs("search", "sampling")["not_indexed"][0]["ref"] == "intro-stats"
    assert "cannot be indexed" in refs("show", "intro-stats", ok=False)["error"]
    assert "already exists" in refs("add", str(course_dir), "--kind", "course", ok=False)["error"]


def test_pdf_sections_are_pages(refs, lib: Path, tmp_path: Path):
    pdf = tmp_path / "handbook.pdf"
    pdf.write_bytes(make_pdf(["Regression predicts an outcome", "Residuals measure the error"]))
    added = refs("add", str(pdf), "--kind", "book", "--title", "Stats Handbook")
    assert added["sections"] == 2
    hit = refs("search", "residuals")["results"][0]
    assert hit["locator"] == "handbook.pdf.md › Page 2"
    assert (lib / "stats-handbook" / "raw" / "handbook.pdf").read_bytes() == pdf.read_bytes()


def test_unreadable_pdf_is_reported(refs, tmp_path: Path):
    pdf = tmp_path / "broken.pdf"
    pdf.write_bytes(b"this is not a pdf")
    assert "broken.pdf" in refs("add", str(pdf), "--kind", "book", ok=False)["error"]


def test_epub_becomes_one_file_per_chapter(refs, lib: Path, tmp_path: Path):
    make_epub(tmp_path / "bets.epub")
    added = refs("add", str(tmp_path / "bets.epub"), "--kind", "book")
    assert (added["ref"], added["title"], added["documents"]) == ("thinking-in-bets", "Thinking in Bets", 2)
    assert refs("list")["references"][0]["author"] == "A. Author"
    hit = refs("search", "confidence")["results"][0]
    assert hit["locator"] == "bets.epub/OEBPS/ch2.xhtml.md › Calibration"
    meta, _ = frontmatter.split(Path(hit["path"]).read_text(encoding="utf-8"))
    assert (Path(hit["path"]).parent / meta["original"]).resolve() == lib / "thinking-in-bets" / "raw" / "bets.epub"


def test_html_file(refs, tmp_path: Path):
    page = tmp_path / "lesson.html"
    page.write_text(
        "<html><head><title>Variance</title><script>alert('x')</script></head>"
        "<body><h1>Variance</h1><p>Spread around the mean.</p><h2>Units</h2><p>Squared units.</p></body></html>"
    )
    refs("add", str(page), "--kind", "article")
    assert refs("search", "squared")["results"][0]["locator"] == "lesson.html.md › Variance > Units"
    assert refs("search", "alert")["results"] == []


def test_web_page_is_saved_as_a_snapshot(refs, lib: Path, monkeypatch):
    html = (
        "<html><head><title>Central limit theorem explained</title></head><body>"
        "<nav><a href='/'>Home</a><a href='/pricing'>Pricing</a></nav>"
        "<article><h1>Central limit theorem explained</h1>"
        + "<p>The mean of many independent samples tends towards a normal distribution, whatever the shape of the source.</p>" * 6
        + "</article><footer>Copyright</footer></body></html>"
    )
    monkeypatch.setattr("course_copilot.refs.ingest.fetch", lambda url: parse.Fetched(url, html.encode(), ".html"))
    added = refs("add", "https://example.com/clt", "--kind", "webpage")
    assert added["title"] == "Central limit theorem explained"
    folder = lib / added["ref"]
    assert frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))[0]["url"] == "https://example.com/clt"
    assert (folder / "raw" / "page.html").read_text(encoding="utf-8") == html
    assert refs("search", "normal distribution")["results"][0]["kind"] == "webpage"


def web_page(title: str, sentence: str) -> bytes:
    return (f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>"
            + f"<p>{sentence}</p>" * 6 + "</article></body></html>").encode()


def test_recordings_are_sent_to_link_and_never_fetched(refs, monkeypatch):
    def no_fetch(url):
        raise AssertionError("a recording must not be fetched")

    monkeypatch.setattr("course_copilot.refs.ingest.fetch", no_fetch)
    for url in ("https://www.youtube.com/watch?v=abc", "https://youtu.be/abc", "https://example.com/talk.mp4"):
        assert "course refs link" in refs("add", url, "--kind", "webpage", ok=False)["error"]
    assert "course refs link" in refs("add", "https://example.com/lecture-3", "--kind", "video", ok=False)["error"]
    assert refs("list")["references"] == []


def test_a_file_behind_a_url_is_downloaded_and_converted(refs, lib: Path, monkeypatch):
    pdf = make_pdf(["Bayes theorem relates conditional probabilities.", "Priors and posteriors."])
    monkeypatch.setattr("course_copilot.refs.ingest.fetch", lambda url: parse.Fetched(url, pdf, ".pdf"))
    url = "https://example.com/papers/Bayes%20notes.pdf?download=1"
    added = refs("add", url, "--kind", "article", "--title", "Bayes notes")
    assert (lib / added["ref"] / "raw" / "Bayes notes.pdf").read_bytes() == pdf
    hit = refs("search", "posteriors")["results"][0]
    assert hit["locator"] == "Bayes notes.pdf.md › Page 2" and hit["url"] == url
    assert refs("get", str(hit["section"]))["url"] == url


def test_several_pages_become_one_reference_and_more_can_be_added_later(refs, lib: Path, monkeypatch, tmp_path: Path):
    pages = {
        "https://stats.example.edu/": web_page("Stats 101", "The course homepage lists every lecture of the term."),
        "https://stats.example.edu/lec1": web_page("Lecture 1", "Descriptive statistics summarise a sample."),
        "https://stats.example.edu/lec2": web_page("Lecture 2", "Inference generalises from a sample."),
        "https://stats.example.edu/lec3": web_page("Lecture 3", "Regression relates two variables."),
    }

    def fetch(url):
        if url not in pages:
            raise parse.RefsError(f"cannot fetch {url}: HTTP Error 404: Not Found")
        return parse.Fetched(url, pages[url], ".html")

    monkeypatch.setattr("course_copilot.refs.ingest.fetch", fetch)
    home, lec1, lec2, lec3 = pages
    added = refs("add", home, lec1, "https://stats.example.edu/gone", "--kind", "course", "--title", "Stats 101")
    assert added["ref"] == "stats-101" and added["documents"] == 2
    assert added["failed_sources"][0]["source"].endswith("/gone") and "404" in added["failed_sources"][0]["reason"]
    folder = lib / "stats-101"
    assert (folder / "text" / "lecture-1.md").is_file() and (folder / "raw" / "lecture-1.html").is_file()
    assert frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))[0]["url"] == home

    # Later pages, and a local file, go into the same reference.
    handout = tmp_path / "handout.md"
    handout.write_text("# Handout\n\nA worked example of a confidence interval.\n")
    more = refs("add", lec2, str(handout), "--into", "stats-101")
    assert more["documents"] == 2 and more["title"] == "Stats 101" and len(more["added"]) == 2
    assert "[Lecture 2](text/lecture-2.md)" in (folder / "index.md").read_text(encoding="utf-8")
    assert len(refs("list")["references"]) == 1
    hit = refs("search", "inference generalises")["results"][0]
    assert hit["ref"] == "stats-101" and hit["url"] == lec2
    assert "url" not in refs("search", "confidence interval")["results"][0]  # a local file has no page of its own

    # The same page again is refused unless it is meant to replace the old copy.
    error = refs("add", lec2, "--into", "stats-101", ok=False)["error"]
    assert "already holds" in error and "text/lecture-2.md" in error
    pages[lec2] = web_page("Lecture 2", "Inference, revised, generalises from a sample to a population.")
    refs("add", lec2, lec3, "--into", "stats-101", "--replace")
    assert refs("search", "revised")["results"][0]["locator"].startswith("lecture-2.md")

    assert "do not apply" in refs("add", lec3, "--into", "stats-101", "--kind", "course", ok=False)["error"]
    assert "--kind is required" in refs("add", lec3, ok=False)["error"]
    assert "no reference with id" in refs("add", lec3, "--into", "nope", ok=False)["error"]


class FakeResponse:
    def __init__(self, url: str, content_type: str, data: bytes = b"data", encoding: str | None = None):
        from email.message import Message

        self.headers = Message()
        self.headers["Content-Type"] = content_type
        if encoding:
            self.headers["Content-Encoding"] = encoding
        self.url, self.data = url, data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self) -> str:
        return self.url

    def read(self, limit: int) -> bytes:
        return self.data[:limit]


@pytest.mark.parametrize(
    "url, content_type, expected",
    [
        ("https://example.com/a", "text/html; charset=latin-1", ".html"),
        ("https://example.com/a", "application/pdf", ".pdf"),
        ("https://example.com/a.pdf", "application/octet-stream", ".pdf"),
        ("https://example.com/README.md", "text/plain", ".md"),
        ("https://example.com/notes", "text/plain", ".txt"),
        ("https://example.com/a", "video/mp4", "course refs link"),
        ("https://example.com/a", "image/png", "cannot be converted"),
        ("https://example.com/a.zip", "application/octet-stream", ".zip"),
        ("https://example.com/a.tar", "application/octet-stream", ".tar"),
        ("https://example.com/a.7z", "application/octet-stream", "cannot be converted"),
        ("https://raw.githubusercontent.com/o/r/main/hw0.ipynb", "text/plain", ".ipynb"),
        ("https://example.com/hw0.ipynb", "application/json", ".ipynb"),
        ("https://example.com/files/hw1-sols.tar.gz", "application/gzip", ".gz"),
        ("https://example.com/files/data.tgz", "application/octet-stream", ".tgz"),
        ("https://example.com/files/data.tar", "application/x-tar", ".tar"),
    ],
)
def test_fetch_decides_what_a_url_holds(monkeypatch, url: str, content_type: str, expected: str):
    monkeypatch.setattr(parse.urllib.request, "urlopen", lambda request, timeout: FakeResponse(url, content_type))
    if expected.startswith("."):
        fetched = parse.fetch(url)
        assert fetched.suffix == expected and fetched.file_name().endswith(expected)
    else:
        with pytest.raises(parse.RefsError, match=expected):
            parse.fetch(url)


@pytest.mark.parametrize("encoding", ["gzip", None, "deflate", "x-gzip, identity"])
def test_fetch_unpacks_a_compressed_response(monkeypatch, encoding):
    """The Wayback Machine sends gzip unasked, sometimes without saying so; the stored text must be the page."""
    import gzip
    import zlib

    html = "<html><head><title>Java to Python</title></head><body><p>Café: a page.</p></body></html>".encode()
    data = zlib.compress(html) if encoding == "deflate" else gzip.compress(html)
    url = "https://web.archive.org/web/20240121150341id_/https://w4111.github.io/java2python"
    monkeypatch.setattr(parse.urllib.request, "urlopen",
                        lambda request, timeout: FakeResponse(url, "text/html; charset=utf-8", data, encoding))
    fetched = parse.fetch(url)
    assert fetched.data == html and "Café" in fetched.text()


def test_fetch_keeps_a_gzip_file_packed_for_the_archive_reader(monkeypatch):
    import gzip

    url, data = "https://example.com/files/lahman.db.gz", gzip.compress(b"x" * 100)
    monkeypatch.setattr(parse.urllib.request, "urlopen",
                        lambda request, timeout: FakeResponse(url, "application/gzip", data))
    assert parse.fetch(url).data == data


def test_fetch_keeps_a_plain_body_labelled_as_gzip_and_refuses_what_it_cannot_unpack(monkeypatch):
    url = "https://example.com/a"
    monkeypatch.setattr(parse.urllib.request, "urlopen",
                        lambda request, timeout: FakeResponse(url, "text/html", b"<p>plain</p>", "gzip"))
    assert parse.fetch(url).data == b"<p>plain</p>"
    monkeypatch.setattr(parse.urllib.request, "urlopen",
                        lambda request, timeout: FakeResponse(url, "text/html", b"\x0b\x01", "br"))
    with pytest.raises(parse.RefsError, match="'br'"):
        parse.fetch(url)


def test_missing_and_empty_sources_fail_clearly(refs, tmp_path: Path):
    assert "no such file" in refs("add", str(tmp_path / "nope"), "--kind", "book", ok=False)["error"]
    (tmp_path / "empty").mkdir()
    assert "no text to add" in refs("add", str(tmp_path / "empty"), "--kind", "course", ok=False)["error"]
    assert "no searchable words" in refs("search", "?!", ok=False)["error"]


def test_split_long_keeps_parts_under_the_limit():
    text = "\n\n".join(f"Paragraph {i} " + "word " * 30 for i in range(40)) + "\n\n" + "x" * 2500
    parts = split_long(text, max_chars=1000)
    assert all(len(part) <= 1000 for part in parts)
    assert "".join(parts).replace("\n", "").replace(" ", "") == text.replace("\n", "").replace(" ", "")


def test_split_markdown_heading_paths():
    sections = split_markdown("intro\n\n# A\n\n## B\n\ntext b\n\n# C #\n\ntext c\n", file="f.md")
    assert [(s.heading, s.body) for s in sections] == [("", "intro"), ("A > B", "text b"), ("C", "text c")]


def test_split_markdown_sees_a_fence_on_a_list_items_line():
    """One taken for plain text leaves its closing fence to open a block that hides every heading after it."""
    for opening in ("- ```sql", "1. ```", "2) ~~~", "- 1. ```java"):
        closing = "~~~" if "~" in opening else "```"
        text = f"# A\n\n{opening}\n  # a comment\n  {closing}\n\n## B\n\ntext b\n\n## C\n\ntext c\n"
        assert [s.heading for s in split_markdown(text, file="f.md")] == ["A", "A > B", "A > C"], opening
    assert first_heading("- ```\n# a comment\n```\n\n# Title\n") == "Title"


def test_split_markdown_closes_a_fence_only_with_its_own_kind():
    for inside in ("```", "~~~~", "````sql", "- ````"):  # shorter, another character, words after it, a list item
        text = f"# A\n\n````\n{inside}\n# code\n`````\n\n# B\n\ntext b\n"
        assert [s.heading for s in split_markdown(text, file="f.md")] == ["A", "B"], inside
    # Inline code that starts a line opens nothing.
    assert [s.heading for s in split_markdown("```x``` is code\n\n# B\n\ntext b\n", file="f.md")] == ["", "B"]


def test_links_and_titles_skip_code_under_a_list_item():
    text = "- ```\n  # a comment\n  [a](in-code.md)\n  ```\n\n# Title\n\n[b](b.md)\n\n```\nnever closed\n\n[c](c.md)\n"
    assert markdown_links.first_h1(text) == "Title"
    assert markdown_links.relative_links(text) == ["b.md", "c.md"]


def test_angle_brackets_stay_bare_in_code_under_a_list_item():
    text = "- ```sql\n  <name>\n  ```\n<name>"
    assert parse._escape_angles(text) == "- ```sql\n  <name>\n  ```\n\\<name>"


def test_doc_path():
    assert parse.doc_path("a/b.md") == "a/b.md"
    assert parse.doc_path("a/b.pdf") == "a/b.pdf.md"


# ---- link-only references ---------------------------------------------------------

VIDEO = "https://videos.example.com/watch?v=abc123"


def test_link_keeps_notes_not_the_file_and_stays_unsearchable_until_filled_in(refs, lib: Path):
    linked = refs("link", VIDEO, "--kind", "video", "--title", "Bayes' rule, visually", "--author", "A. Teacher")
    assert (linked["ref"], linked["sections"], linked["link_only"]) == ("bayes-rule-visually", 0, True)
    assert "next_step" in linked

    folder = lib / "bayes-rule-visually"
    assert not (folder / "raw").exists()
    meta, _ = frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))
    body = (folder / "index.md").read_text(encoding="utf-8")
    assert (meta["url"], meta["link_only"]) == (VIDEO, True)
    assert f"<{VIDEO}>" in body and "Start with the [context](context.md)" in body

    notes = Path(linked["notes"])
    meta, body = frontmatter.split(notes.read_text(encoding="utf-8"))
    assert meta["url"] == VIDEO and meta["type"] == "reference"  # the context carries the reference's metadata
    assert (meta["content"], meta["based_on"]) == ("described", None)  # an account of the source, basis not yet given
    assert all(heading in body for heading in ("## Summary", "## Outline", "## Key points"))

    # The guidance comments in the empty outline are not content.
    assert refs("search", "timestamps summary outline")["results"] == []
    assert refs("list")["references"][0]["link_only"] is True


def test_filled_in_notes_must_say_what_they_are_based_on(refs, lib: Path):
    linked = refs("link", VIDEO, "--kind", "video", "--title", "Bayes Talk")
    notes = Path(linked["notes"])
    notes.write_text(notes.read_text(encoding="utf-8").replace(
        "<!-- Its parts in order, with timestamps or page numbers so a reader can jump to them. -->",
        "- 00:00 Why base rates matter\n- 04:30 The medical test example",
    ))

    result = refs("reindex")
    assert result["indexed"] == {"bayes-talk": 0}
    assert [entry["file"] for entry in result["skipped_files"]] == [str(notes)]
    assert "based_on is empty" in result["skipped_files"][0]["reason"]

    notes.write_text(notes.read_text(encoding="utf-8").replace("based_on:", "based_on: transcript", 1))
    result = refs("reindex")
    assert (result["indexed"], result["skipped_files"]) == ({"bayes-talk": 1}, [])

    hit = refs("search", "medical test example")["results"][0]
    assert hit["locator"] == "context.md › Bayes Talk > Outline"
    assert (hit["kind"], hit["link_only"], hit["content"], hit["based_on"]) == ("video", True, "described", "transcript")
    section = refs("get", str(hit["section"]))
    assert (section["url"], section["content"], section["based_on"]) == (VIDEO, "described", "transcript")
    assert refs("show", "bayes-talk")["sections"][0]["content"] == "described"

    notes.write_text(notes.read_text(encoding="utf-8").replace("based_on: transcript", "based_on: a hunch"))
    assert "based_on must be one of" in refs("reindex")["skipped_files"][0]["reason"]


def test_link_with_ready_made_notes(refs, tmp_path: Path):
    notes = tmp_path / "my-notes.md"
    notes.write_text("---\ndraft: true\n---\n## Summary\n\nA podcast episode on spaced practice.\n")
    args = ["link", "https://pod.example.com/ep/12", "--kind", "audio", "--title", "Episode 12", "--notes", str(notes)]
    assert "--based-on" in refs(*args, ok=False)["error"]

    linked = refs(*args, "--based-on", "notes")
    assert linked["sections"] == 1 and "next_step" not in linked
    hit = refs("search", "spaced practice")["results"][0]
    assert (hit["kind"], hit["based_on"]) == ("audio", "notes")
    assert "draft" not in Path(linked["notes"]).read_text(encoding="utf-8")  # the notes file's own metadata is dropped


def test_a_linked_source_and_its_notes_go_in_without_touching_a_file(refs, lib: Path):
    def piped(text: str, *args: str) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(lib), *args], input=text)
        payload = json.loads(result.stdout)
        assert payload["ok"] is True, payload
        return payload

    url = "https://www.youtube.com/watch?v=abc123"
    notes = "## Summary\n\nA talk on bootstrapping confidence intervals.\n"
    linked = piped(notes, "link", url, "--kind", "video", "--title", "Bootstrap talk",
                   "--based-on", "description", "--notes", "-")
    assert linked["sections"] == 1 and "next_step" not in linked
    hit = refs("search", "bootstrapping")["results"][0]
    assert (hit["content"], hit["based_on"], hit["link_only"]) == ("described", "description", True)

    # Linked first and described later: one command replaces the notes and makes them searchable.
    later = refs("link", "https://vimeo.com/42", "--kind", "video", "--title", "Permutation talk")
    assert "course refs notes permutation-talk" in later["next_step"]
    assert refs("search", "shuffling")["results"] == []
    added = piped("## Summary\n\nShuffling labels to test a hypothesis.\n", "notes", "permutation-talk", "-",
                  "--based-on", "transcript")
    assert added["sections"] == 1 and added["based_on"] == "transcript"
    assert refs("search", "shuffling")["results"][0]["ref"] == "permutation-talk"
    assert (lib / "permutation-talk" / "index.md").read_text(encoding="utf-8").count("(context.md)") == 1

    piped("00:01 Welcome to the talk\n00:40 Why resample at all\n03:10 The percentile method\n",
          "transcript", "bootstrap-talk", "-")
    assert refs("search", "percentile")["results"][0]["content"] == "extracted"
    assert "no reference with id" in refs("notes", "nope", "-", "--based-on", "notes", ok=False)["error"]


def test_text_read_some_other_way_is_added_with_where_it_came_from(refs, lib: Path):
    def piped(text: str, *args: str) -> dict:
        return json.loads(CliRunner().invoke(main, ["refs", "--library", str(lib), *args], input=text).stdout)

    said = ["--origin", "https://docs.example.com/d/syllabus"]
    added = piped("# STAT 200 syllabus\n\n## Grading\n\nTwo midterms and a final project.\n",
                  "add", "-", "--kind", "course", *said)
    assert added["ok"] and added["ref"] == "stat-200-syllabus" and added["sections"] == 1
    folder = lib / "stat-200-syllabus"
    meta, _ = frontmatter.split((folder / "context.md").read_text(encoding="utf-8"))
    body = (folder / "index.md").read_text(encoding="utf-8")
    assert meta["url"] == "https://docs.example.com/d/syllabus" and "not stored here" in body
    assert "obtained" not in meta and "connector" not in body  # where it came from, never how it was read
    assert not (folder / "raw").exists()
    text_meta = frontmatter.split((folder / "text" / "text.md").read_text(encoding="utf-8"))[0]
    assert text_meta["content"] == "extracted" and text_meta["url"] == "https://docs.example.com/d/syllabus"
    assert "obtained" not in text_meta and "original" not in text_meta
    hit = refs("search", "midterms final project")["results"][0]
    assert hit["url"] == "https://docs.example.com/d/syllabus" and hit["content"] == "extracted"

    # A further page of the same course, read the same way, joins the same reference.
    more = piped("# Week 1 notes\n\nSampling frames.\n", "add", "-", "--into", "stat-200-syllabus",
                 "--origin", "https://docs.example.com/d/week1")
    assert more["ok"] and Path(more["added"][0]).parts[-2:] == ("text", "week-1-notes.md")

    assert "needs --origin" in piped("# T\n\nx\n", "add", "-", "--kind", "article")["error"]
    assert "pass --title" in piped("no heading\n", "add", "-", "--kind", "article", *said)["error"]
    assert "one text" in piped("x", "add", "-", "other.md", "--kind", "article", *said)["error"]
    assert "cannot be mixed" in piped("x", "add", "-", "other.md", "--kind", "article")["error"]

    # The same from a file, for a shell with no way to pipe text in.
    written = lib.parent / "policy.md"
    written.write_text("# Late work policy\n\nDix pour cent par jour de retard.\n", encoding="utf-8")
    added = refs("add", str(written), "--kind", "article", "--origin", "https://lms.example.edu/p/9")
    assert added["ref"] == "late-work-policy" and not (lib / "late-work-policy" / "raw").exists()
    hit = refs("search", "retard")["results"][0]
    assert hit["url"] == "https://lms.example.edu/p/9"
    assert "one text" in refs("add", str(written), "other.md", "--kind", "article", *said, ok=False)["error"]


def test_link_needs_a_url_and_respects_existing_ids(refs, tmp_path: Path):
    assert "http or https URL" in refs("link", str(tmp_path), "--kind", "video", "--title", "Local", ok=False)["error"]
    refs("link", VIDEO, "--kind", "video", "--title", "Same")
    assert "already exists" in refs("link", VIDEO, "--kind", "video", "--title", "Same", ok=False)["error"]
    refs("link", VIDEO, "--kind", "video", "--title", "Same", "--replace")


def test_an_index_from_another_version_is_rebuilt_from_the_files(refs, lib: Path, course_dir: Path):
    import sqlite3

    refs("add", str(course_dir), "--kind", "course")
    db = sqlite3.connect(lib / "refs.db")
    db.executescript("DROP TABLE sections; DROP TABLE refs; PRAGMA user_version = 1;")
    db.close()

    assert [r["ref"] for r in refs("list")["references"]] == ["intro-stats"]
    assert refs("search", "biased sample")["results"][0]["ref"] == "intro-stats"


# ---- transcripts ------------------------------------------------------------------

SRT = """1
00:00:01,000 --> 00:00:04,000
Welcome to the talk.

2
00:00:04,000 --> 00:00:09,000
Today: base rates.

3
00:03:10,500 --> 00:03:15,000
Now the medical test example.
"""


def test_transcript_is_extracted_text_with_links_to_the_moment(refs, tmp_path: Path):
    captions = tmp_path / "talk.srt"
    captions.write_text(SRT)
    url = "https://www.youtube.com/watch?v=abc123&list=xyz"
    linked = refs("link", url, "--kind", "video", "--title", "Bayes Talk", "--transcript", str(captions))

    meta, body = frontmatter.split(Path(linked["transcript"]).read_text(encoding="utf-8"))
    assert meta["content"] == "extracted" and "based_on" not in meta and meta["url"] == url and "original" not in meta
    assert ("## 00:01\n\n[Play from 00:01](https://www.youtube.com/watch?v=abc123&list=xyz&t=1s)\n\n"
            "Welcome to the talk. Today: base rates.") in body
    assert "## 03:10\n\n[Play from 03:10](https://www.youtube.com/watch?v=abc123&list=xyz&t=190s)" in body

    index = (Path(linked["path"]) / "index.md").read_text(encoding="utf-8")
    assert "(context.md)" in index and "(text/transcript.md)" in index

    hit = refs("search", "medical test")["results"][0]
    assert hit["locator"] == "transcript.md › Transcript of Bayes Talk > 03:10"
    assert hit["content"] == "extracted" and "based_on" not in hit and hit["link_only"] is True


def test_transcript_can_be_added_later_in_other_formats(refs, lib: Path, tmp_path: Path):
    refs("link", "https://lms.example.com/video/9", "--kind", "video", "--title", "Lecture 9")
    index = lib / "lecture-9" / "index.md"
    file = tmp_path / "transcript.txt"

    # Pasted text with a timestamp line before each passage; this host has no known "open at" link.
    file.write_text("0:00\nHello everyone.\n0:45\nLet us recap variance.\n4:00\nNow covariance.\n")
    added = refs("transcript", "lecture-9", str(file))
    body = Path(added["transcript"]).read_text(encoding="utf-8")
    assert "## 00:00\n\nHello everyone. Let us recap variance." in body and "## 04:00\n\nNow covariance." in body
    assert "Play from" not in body and added["sections"] == 2

    # WebVTT, with styling tags and a rolling caption that repeats the previous line.
    file.write_text("WEBVTT\n\n00:01.000 --> 00:03.000\n<v Ana>Hello <c>there</c>\n\n00:03.000 --> 00:05.000\nHello there\n")
    body = Path(refs("transcript", "lecture-9", str(file))["transcript"]).read_text(encoding="utf-8")
    assert body.rstrip().endswith("## 00:01\n\nHello there")

    # No timestamps at all: kept as written.
    file.write_text("Just prose about the 10:30 seminar, with no cues.\n")
    body = Path(refs("transcript", "lecture-9", str(file))["transcript"]).read_text(encoding="utf-8")
    assert "# Transcript of Lecture 9\n\nJust prose about the 10:30 seminar" in body

    assert index.read_text(encoding="utf-8").count("text/transcript.md") == 1  # listed once on the homepage, however often replaced
    assert "no reference" in refs("transcript", "nope", str(file), ok=False)["error"]


def test_links_to_a_moment_only_where_the_host_is_known():
    from course_copilot.refs.transcript import link_at

    assert link_at("https://youtu.be/abc123?t=5", 190) == "https://youtu.be/abc123?t=190s"
    assert link_at("https://vimeo.com/12345", 190) == "https://vimeo.com/12345#t=190s"
    assert link_at("https://cdn.example.com/talks/intro.mp4", 190) == "https://cdn.example.com/talks/intro.mp4#t=190"
    assert link_at("https://lms.example.com/video/9", 190) is None


# ---- slide decks ------------------------------------------------------------------


def picture(size: int = 64, seed: int = 1) -> bytes:
    """A PNG of noise, which does not compress: `size` 64 is about 12 KB, a real figure; 4 is an icon."""
    import io
    import random

    from PIL import Image

    noise = random.Random(seed).randbytes(size * size * 3)
    out = io.BytesIO()
    Image.frombytes("RGB", (size, size), noise).save(out, "PNG")
    return out.getvalue()


def make_deck(path: Path) -> None:
    import io

    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    logo = picture(seed=9)
    deck = Presentation()
    deck.core_properties.title = "Sampling methods"
    first = deck.slides.add_slide(deck.slide_layouts[1])  # title and content
    first.shapes.title.text = "Why sample?"
    body = first.placeholders[1].text_frame
    body.text = "Populations are large"
    sub = body.add_paragraph()
    sub.text = "Censuses are costly"
    sub.level = 1
    first.notes_slide.notes_text_frame.text = "Mention the 1936 Literary Digest poll."
    first.shapes.add_picture(io.BytesIO(logo), Inches(8), Inches(0))
    first.shapes.add_picture(io.BytesIO(picture(size=4)), Inches(0), Inches(0))  # a bullet icon

    second = deck.slides.add_slide(deck.slide_layouts[5])  # title only
    second.shapes.title.text = "Bias in pictures"
    second.shapes.add_picture(io.BytesIO(picture(seed=2)), Inches(1), Inches(2))
    second.shapes.add_picture(io.BytesIO(logo), Inches(8), Inches(0))  # the same logo again
    table = second.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    for (row, column), text in {(0, 0): "Method", (0, 1): "Risk", (1, 0): "Convenience", (1, 1): "High"}.items():
        table.cell(row, column).text = text
    second.notes_slide.notes_text_frame.text = "A telephone poll misses households without a landline."

    third = deck.slides.add_slide(deck.slide_layouts[5])
    third.shapes.title.text = "Response rates"
    data = CategoryChartData()
    data.categories = ["Mail", "Phone"]
    data.add_series("2010", (41, 28))
    data.add_series("2020", (33, 9.5))
    third.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data)
    deck.save(str(path))


def test_slide_deck_text_is_extracted_with_charts_as_tables(refs, lib: Path, tmp_path: Path):
    make_deck(tmp_path / "deck.pptx")
    added = refs("add", str(tmp_path / "deck.pptx"), "--kind", "course")
    assert (added["ref"], added["title"], added["documents"]) == ("sampling-methods", "Sampling methods", 1)
    slides = (lib / "sampling-methods" / "text" / "deck.pptx.md").read_text(encoding="utf-8")
    assert "## Slide 1: Why sample?\n\n- Populations are large\n  - Censuses are costly" in slides
    assert "### Speaker notes\n\nMention the 1936 Literary Digest poll." in slides
    assert "## Slide 2: Bias in pictures\n\n| Method | Risk |\n| --- | --- |\n| Convenience | High |" in slides
    # A chart comes through as its numbers, which a picture of it could only approximate.
    assert "| | 2010 | 2020 |\n| --- | --- | --- |\n| Mail | 41 | 33 |\n| Phone | 28 | 9.5 |" in slides
    hit = refs("search", "Literary Digest")["results"][0]
    assert (hit["locator"], hit["content"]) == ("deck.pptx.md › Slide 1: Why sample? > Speaker notes", "extracted")
    assert refs("search", "phone mail 2020")["results"][0]["locator"].endswith("Slide 3: Response rates")


def test_figures_are_found_by_the_text_around_them_then_by_their_description(refs, lib: Path, tmp_path: Path):
    make_deck(tmp_path / "deck.pptx")
    added = refs("add", str(tmp_path / "deck.pptx"), "--kind", "course")
    folder = lib / "sampling-methods"
    # The logo counts once however often it appears, and the bullet icon is too small to be a figure.
    assert added["figures"] == 2
    assert sorted(path.name for path in (folder / "media" / "deck.pptx").iterdir()) == [
        "slide-01-1.png", "slide-01-2.png", "slide-02-1.png"]
    # Each figure is shown in its slide, once; its alt text waits for someone to look at it.
    meta, body = frontmatter.split((folder / "text" / "deck.pptx.md").read_text(encoding="utf-8"))
    assert not (folder / "text" / "deck.pptx.figures.md").exists() and meta["content"] == "extracted"
    slide = body.split("## Slide 2: Bias in pictures")[1].split("## Slide 3")[0]
    assert "![](../media/deck.pptx/slide-02-1.png)" in slide and body.count("slide-01-1.png") == 1
    assert "slide-01-2.png" not in body  # the icon is saved, not shown as a figure

    # Nobody has looked at it yet, but the slide's own words already lead to it.
    found = refs("search", "telephone poll landline", "--figures")["results"]
    assert len(found) == 1
    figure = found[0]
    assert figure["where"] == "Slide 2: Bias in pictures" and figure["described"] is False
    assert Path(figure["image"]).read_bytes() == picture(seed=2) and "description" not in figure
    assert "households without a landline" in figure["context"]
    assert refs("search", "telephone poll landline")["results"][0]["section"] != figure["figure"]  # text is separate
    assert refs("search", "venn diagram", "--figures")["results"] == []

    # Once someone looks and says what it shows, it is found by that too, under the same id.
    described = refs("figure", figure["figure"], "--describe", "A Venn  diagram of who owns a landline\nand who was polled.")
    assert described["described"] and described["description"] == "A Venn diagram of who owns a landline and who was polled."
    assert ("![Described: A Venn diagram of who owns a landline and who was polled.](../media/deck.pptx/slide-02-1.png)"
            in (folder / "text" / "deck.pptx.md").read_text(encoding="utf-8"))
    again = refs("search", "venn diagram", "--figures")["results"][0]
    assert again["figure"] == figure["figure"] and again["described"] is True
    (lib / "refs.db").unlink()
    refs("reindex")
    assert refs("figure", figure["figure"])["description"].startswith("A Venn diagram")
    shown = refs("show", "sampling-methods")
    assert (shown["figures"], shown["figures_described"]) == (2, 1)
    assert "no figure with id" in refs("figure", "0000000000", ok=False)["error"]
    # A picture someone looked at and found carries nothing is no longer a figure.
    logo = next(f for f in refs("search", "literary digest poll", "--figures")["results"] if f["figure"] != figure["figure"])
    refs("figure", logo["figure"], "--describe", "Decorative.")
    assert refs("show", "sampling-methods")["figures"] == 1


def test_the_original_page_can_be_looked_at_when_there_is_a_pdf_of_it(refs, lib: Path, tmp_path: Path):
    from pypdf import PdfWriter

    # A PDF: its pages are kept, so any result can point at the page itself.
    scan = tmp_path / "paper.pdf"
    scan.write_bytes(make_pdf(["Sampling frames are lists.", "Strata reduce variance."]))
    refs("add", str(scan), "--kind", "article", "--id", "paper")
    hit = refs("search", "strata variance")["results"][0]
    assert hit["view"] == {"file": str(lib / "paper" / "raw" / "paper.pdf"), "page": 2}
    assert refs("get", hit["section"])["view"]["page"] == 2

    # A deck alone cannot be looked at. With a PDF of it beside it, slide N is page N.
    folder = tmp_path / "lecture"
    folder.mkdir()
    make_deck(folder / "deck.pptx")
    refs("add", str(folder / "deck.pptx"), "--kind", "course", "--id", "alone")
    assert "view" not in refs("search", "Literary Digest", "--ref", "alone")["results"][0]

    exported = PdfWriter()
    for _ in range(3):
        exported.add_blank_page(width=720, height=540)
    exported.write(folder / "deck.pdf")
    added = refs("add", str(folder), "--kind", "course", "--id", "paired")
    assert added["page_views"] == ["deck.pdf"] and added["documents"] == 1  # the PDF adds no text of its own
    pdf = str(lib / "paired" / "raw" / "deck.pdf")
    assert refs("search", "telephone poll", "--ref", "paired")["results"][0]["view"] == {"file": pdf, "page": 2}
    assert refs("search", "landline", "--figures", "--ref", "paired")["results"][0]["view"] == {"file": pdf, "page": 2}

    # The PDF can also arrive later, into the reference that already holds the deck.
    later = refs("add", str(folder / "deck.pdf"), "--into", "alone")
    assert later["page_views"] == ["deck.pdf"] and later["documents"] == 0
    assert refs("search", "Literary Digest", "--ref", "alone")["results"][0]["view"]["page"] == 1


def test_decks_and_word_files_are_rendered_for_looking_at_where_libreoffice_exists(refs, lib: Path, tmp_path: Path, office):
    import docx

    folder = tmp_path / "week"
    folder.mkdir()
    make_deck(folder / "deck.pptx")
    make_deck(folder / "broken deck.pptx")
    handout = docx.Document()
    handout.add_heading("Handout", 1)
    handout.add_paragraph("Stratified sampling divides the population first.")
    handout.save(folder / "handout.docx")
    (folder / "handout.pdf").write_bytes(make_pdf(["An export the user made themselves."]))

    added = refs("add", str(folder), "--kind", "course", "--id", "week")
    # The deck gets a PDF made for it; the handout already had one, which is kept as it is; neither adds text.
    assert added["page_views"] == ["deck.pdf", "handout.pdf"] and added["documents"] == 3
    assert (lib / "week" / "raw" / "handout.pdf").read_bytes() == make_pdf(["An export the user made themselves."])
    assert added["no_page_view"] == [{"files": ["broken deck.pptx"],
                                      "reason": "LibreOffice produced no PDF for this file"}]
    hit = refs("search", "Literary Digest", "--ref", "week")["results"]
    views = {result["locator"].split(" › ")[0]: result.get("view") for result in hit}
    assert views["deck.pptx.md"] == {"file": str(lib / "week" / "raw" / "deck.pdf"), "page": 1}
    assert views["broken deck.pptx.md"] is None
    figures = refs("search", "telephone landline", "--figures", "--ref", "week")["results"]
    assert [figure["view"]["page"] for figure in figures if Path(figure["image"]).parent.name == "deck.pptx"] == [2]
    assert "page" not in refs("search", "stratified", "--ref", "week")["results"][0]["view"]  # a document has no slides

    # It can be skipped, and a deck added on its own is rendered too.
    skipped = refs("add", str(folder / "deck.pptx"), "--kind", "course", "--id", "fast", "--no-render")
    assert "page_views" not in skipped and skipped["no_page_view"][0]["reason"] == "rendering was turned off"
    assert refs("add", str(folder / "deck.pptx"), "--kind", "course", "--id", "single")["page_views"] == ["deck.pdf"]


def test_a_hidden_slide_shifts_the_pages_after_it_and_a_mismatch_gives_no_page(refs, lib: Path, tmp_path: Path, office):
    from pptx import Presentation

    def deck(path: Path, titles: list[str], hidden: int | None = None) -> None:
        made = Presentation()
        for number, title in enumerate(titles, 1):
            slide = made.slides.add_slide(made.slide_layouts[1])
            slide.shapes.title.text = title
            slide.placeholders[1].text_frame.text = f"Notes on {title.lower()}"
            if number == hidden:
                slide.element.set("show", "0")
        made.save(str(path))

    def page(ref: str, words: str):
        return refs("search", words, "--ref", ref, "--all")["results"][0].get("view", {}).get("page")

    # The stand-in, like LibreOffice, writes three pages. Four slides with one hidden fit: the hidden one is left out.
    deck(tmp_path / "four.pptx", ["Alpha", "Bravo", "Charlie", "Delta"], hidden=2)
    refs("add", str(tmp_path / "four.pptx"), "--kind", "course", "--id", "four")
    meta = frontmatter.split((lib / "four" / "text" / "four.pptx.md").read_text(encoding="utf-8"))[0]
    assert (meta["slides"], meta["hidden_slides"]) == (4, [2])
    assert [page("four", word) for word in ("alpha", "bravo", "charlie", "delta")] == [1, None, 2, 3]
    assert "Hidden slide" in refs("search", "bravo", "--ref", "four")["results"][0]["snippet"]

    # Five slides and three pages fit no rule, so the file is offered without a page that might be wrong.
    deck(tmp_path / "five.pptx", ["Echo", "Foxtrot", "Golf", "Hotel", "India"])
    refs("add", str(tmp_path / "five.pptx"), "--kind", "course", "--id", "five")
    hit = refs("search", "golf", "--ref", "five")["results"][0]
    assert hit["view"] == {"file": str(lib / "five" / "raw" / "five.pdf")}


def test_without_libreoffice_nothing_fails_and_the_gap_is_named(refs, tmp_path: Path):
    make_deck(tmp_path / "deck.pptx")
    added = refs("add", str(tmp_path / "deck.pptx"), "--kind", "course")
    assert added["figures"] == 2 and "page_views" not in added
    assert added["no_page_view"][0]["files"] == ["deck.pptx"]
    assert "LibreOffice is not installed" in added["no_page_view"][0]["reason"]
    assert "export the file as a PDF" in added["no_page_view"][0]["reason"]


def test_figures_come_out_of_word_files_pdfs_and_web_pages(refs, lib: Path, tmp_path: Path, monkeypatch):
    import io

    import docx
    from docx.shared import Inches
    from PIL import Image
    from pypdf import PdfReader, PdfWriter

    handout = docx.Document()
    handout.add_heading("Lab 2", 1)
    handout.add_heading("Histograms", 2)
    handout.add_paragraph("Figure 1 shows a right-skewed histogram of household income.")
    handout.add_picture(io.BytesIO(picture(seed=3)), width=Inches(2))
    handout.save(tmp_path / "lab2.docx")
    assert refs("add", str(tmp_path / "lab2.docx"), "--kind", "course", "--id", "lab")["figures"] == 1
    figure = refs("search", "skewed histogram income", "--figures")["results"][0]
    assert (figure["ref"], figure["where"]) == ("lab", "Histograms") and Path(figure["image"]).is_file()

    # A PDF: pictures embedded in a page, with that page's text as their context.
    photo = io.BytesIO()
    Image.open(io.BytesIO(picture(seed=4))).save(photo, "PDF")
    writer = PdfWriter()
    for source in (io.BytesIO(make_pdf(["Boxplots compare groups."])), photo):
        for page in PdfReader(source).pages:
            writer.add_page(page)
    writer.write(tmp_path / "notes.pdf")
    assert refs("add", str(tmp_path / "notes.pdf"), "--kind", "article", "--id", "notes")["figures"] == 1
    figure = refs("search", "page", "--figures", "--ref", "notes")["results"][0]
    assert figure["where"] == "Page 2" and figure["view"]["page"] == 2

    # A web page: its pictures are downloaded once and the page's text points at the saved copies.
    html = ("<html><head><title>Scatterplots</title></head><body><article><h1>Scatterplots</h1>"
            + "<p>A scatterplot shows the relationship between two quantitative variables on one set of axes.</p>" * 4
            + "<img src='/img/scatter.png' alt='Height against weight'>"
            + "<p>Outliers stand apart from the overall pattern of the points.</p>" * 4
            + "<img src='https://ads.example.net/pixel.gif' alt=''></article></body></html>")
    asked = []

    def fetch_image(url):
        asked.append(url)
        return (picture(seed=5), "png") if url.endswith("scatter.png") else None

    monkeypatch.setattr("course_copilot.refs.ingest.fetch", lambda url: parse.Fetched(url, html.encode(), ".html"))
    monkeypatch.setattr("course_copilot.refs.ingest.fetch_image", fetch_image)
    added = refs("add", "https://stats.example.edu/plots/scatter", "--kind", "webpage", "--id", "web")
    assert "https://stats.example.edu/img/scatter.png" in asked and added["figures"] == 1
    assert (lib / "web" / "media" / "page" / "image-1.png").read_bytes() == picture(seed=5)
    assert "(../media/page/image-1.png)" in (lib / "web" / "text" / "page.md").read_text(encoding="utf-8")
    figure = refs("search", "height weight scatterplot", "--figures")["results"][0]
    assert figure["ref"] == "web" and figure["url"] == "https://stats.example.edu/plots/scatter"


def test_unreadable_slide_deck_is_reported(refs, tmp_path: Path):
    (tmp_path / "broken.pptx").write_bytes(b"not a deck")
    assert "cannot read this slide deck" in refs("add", str(tmp_path / "broken.pptx"), "--kind", "course", ok=False)["error"]



def test_a_web_page_keeps_its_headings_links_code_lists_and_math():
    html = """<html><head><title>HW3</title></head><body><nav><a href="/">Home</a></nav>
    <div id="toc">Contents</div><main><h1>HW3</h1><h2>Getting started</h2>
    <p>Get the <a href="hw3/data.zip">dataset</a> and name the column <code>total
    time</code>.</p><ol type="a"><li>Find tails</li><li>Count carriers</li></ol>
    <p>Schedule <span class="arithmatex">\\(R_1(X)\\)</span> then <span class="arithmatex">\\[W_2(Y)\\]</span></p>
    <pre><code class="language-sql">SELECT *
FROM flights;</code></pre></main><footer>UW</footer></body></html>"""
    markdown = parse.parse_web_page(html, "https://example.edu/cse344/topics/hw3.html").documents[0].markdown
    assert "## Getting started" in markdown and "Contents" not in markdown and "Home" not in markdown
    assert "[dataset](https://example.edu/cse344/topics/hw3/data.zip)" in markdown
    assert "`total time`" in markdown
    assert "a. Find tails" in markdown and "b. Count carriers" in markdown
    assert "$R_1(X)$" in markdown and "$$W_2(Y)$$" in markdown
    assert "```sql\nSELECT *\nFROM flights;\n```" in markdown


def test_add_says_which_files_each_source_became_and_records_a_downloads_address(refs, lib: Path, tmp_path: Path):
    first, second = tmp_path / "slides.md", tmp_path / "export.md"
    first.write_text("# Joins\n\nInner joins.\n", encoding="utf-8")
    second.write_text("# Worksheet\n\nPractice joins.\n", encoding="utf-8")
    added = refs("add", str(first), str(second), "--kind", "course", "--title", "Joins course",
                 "--source-url", f"{second}=https://docs.google.com/document/d/abc")
    assert added["sources"] == [{"source": str(first), "files": ["slides.md"]},
                                {"source": str(second), "files": ["export.md"]}]
    meta, _ = frontmatter.split((lib / added["ref"] / "text" / "export.md").read_text(encoding="utf-8"))
    assert meta["url"] == "https://docs.google.com/document/d/abc"
    # A later file of the same name is named apart, not refused; the address the reference holds is.
    again = tmp_path / "again"
    again.mkdir()
    (again / "slides.md").write_text("# Outer joins\n\nKeep unmatched rows.\n", encoding="utf-8")
    more = refs("add", str(again / "slides.md"), "--into", added["ref"])
    assert more["sources"][0]["files"] == ["slides-2.md"]
    error = refs("add", str(second), "--into", added["ref"], "--source-url",
                 f"{second}=https://docs.google.com/document/d/abc", ok=False)["error"]
    assert "already holds https://docs.google.com/document/d/abc" in error
    assert "not one of the sources" in refs("add", str(first), "--into", added["ref"], "--source-url",
                                            "elsewhere.md=https://x.org", ok=False)["error"]


def test_code_files_and_archives_of_them_are_kept_as_code(refs, lib: Path, tmp_path: Path):
    import io
    import zipfile

    starter = tmp_path / "hw2"
    starter.mkdir()
    (starter / "HW2.java").write_text("public class HW2 {\n  // join the flights\n}\n", encoding="utf-8")
    (starter / "schema.sql").write_text("CREATE TABLE Flights (fid INT);\n", encoding="utf-8")
    (starter / "data.json").write_text("[" + "1,\n" * 120_000 + "1]", encoding="utf-8")  # a dataset: too big
    (starter / "lib.jar").write_bytes(b"\x00binary")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in starter.iterdir():
            archive.write(path, f"programming/{path.name}")
        archive.writestr("../escape.sql", "DROP TABLE x;")
    zipped = tmp_path / "programming.zip"
    zipped.write_bytes(buffer.getvalue())
    notes = tmp_path / "notes.md"
    notes.write_text("# HW2\n\nJoins.\n", encoding="utf-8")

    added = refs("add", str(notes), str(zipped), "--kind", "course", "--title", "HW2")
    files = dict((s["source"], s["files"]) for s in added["sources"])[str(zipped)]
    assert sorted(files) == ["programming/HW2.java.md", "programming/schema.sql.md"]
    java = (lib / added["ref"] / "text" / "programming" / "HW2.java.md").read_text(encoding="utf-8")
    assert "```java\npublic class HW2 {" in java
    assert any("data.json" in entry["file"] and "dataset" in entry["reason"] for entry in added["skipped"])
    assert any(name.endswith("lib.jar") for name in added["ignored"])
    assert not (tmp_path / "escape.sql").exists() and not (lib / added["ref"] / "escape.sql").exists()
    assert refs("search", "join the flights")["results"][0]["locator"].startswith("programming/HW2.java.md")


def test_a_page_added_later_with_a_title_already_held_gets_a_name_of_its_own(refs, lib: Path, monkeypatch):
    pages = {
        "https://cs.example.edu/sql/": web_page("Intro to SQL", "The home page."),
        "https://cs.example.edu/sql/psets/1/": web_page("Intro to SQL", "Problem set 1 asks for ten queries."),
        "https://cs.example.edu/sql/psets/2/": web_page("Intro to SQL", "Problem set 2 asks for a schema."),
    }
    monkeypatch.setattr("course_copilot.refs.ingest.fetch", lambda url: parse.Fetched(url, pages[url], ".html"))
    home, one, two = pages
    ref = refs("add", home, one, "--kind", "course", "--title", "SQL")["ref"]
    added = refs("add", two, "--into", ref)  # once refused: it took the first page's name
    names = sorted(path.name for path in (lib / ref / "text").glob("*.md"))
    assert added["sources"][0]["files"][0] not in ("intro-to-sql.md", "intro-to-sql-2.md")
    assert len([name for name in names if name.startswith("intro-to-sql")]) == 3


def test_a_file_reached_twice_is_kept_once(refs, lib: Path, tmp_path: Path):
    pdf = make_pdf(["Week 1 source code printout: SELECT title FROM books;"])
    alone = tmp_path / "src1.pdf"
    alone.write_bytes(pdf)
    archive = tmp_path / "src1.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("src1/src1.pdf", pdf)
        zipped.writestr("src1/schema.sql", "CREATE TABLE books (title TEXT);\n")
    added = refs("add", str(alone), str(archive), "--kind", "course", "--title", "Week 1")
    files = [name for source in added["sources"] for name in source["files"]]
    assert sum(name.endswith(".pdf.md") for name in files) == 1 and any(name.endswith("schema.sql.md") for name in files)
    assert any("the same file as src1.pdf" in entry["reason"] for entry in added["skipped"])
    # And one the reference holds already, added again under another name.
    again = tmp_path / "printout.pdf"
    again.write_bytes(pdf)
    notes = tmp_path / "notes.md"
    notes.write_text("# Week 1 notes\n\nQueries on the books table.\n", encoding="utf-8")
    later = refs("add", str(again), str(notes), "--into", added["ref"])
    assert [name for source in later["sources"] for name in source["files"]] == ["notes.md"]
    assert any(entry["file"] == "printout.pdf" and "the same file as raw/src1.pdf" in entry["reason"]
               for entry in later["skipped"])


def test_a_keynote_deck_is_named_for_what_it_is(refs, tmp_path: Path):
    deck = tmp_path / "lecture0.key"
    deck.write_bytes(b"PK\x03\x04 not really a deck")
    folder = tmp_path / "week0"
    folder.mkdir()
    (folder / "lecture0.key").write_bytes(deck.read_bytes())
    from course_copilot.refs.parse import parse_file, RefsError as ParseError
    with pytest.raises(ParseError, match="Keynote deck"):
        parse_file(deck, "lecture0.key")


def test_an_address_written_as_plain_text_keeps_its_underscores():
    markdown, _ = parse.html_to_markdown(
        "<p>See https://drive.google.com/file/d/abc_def/view.</p>"
        "<p>(at https://example.org/a_b) and snake_case</p>"
        "<p><code>https://example.org/x_y</code> <a href='https://example.org/p_q'>kept</a></p>"
    )
    assert "<https://drive.google.com/file/d/abc_def/view>." in markdown
    assert "(at <https://example.org/a_b>)" in markdown
    assert "snake\\_case" in markdown  # ordinary text is escaped as before
    assert "`https://example.org/x_y`" in markdown
    assert "[kept](https://example.org/p_q)" in markdown


def test_html_keeps_what_markdown_would_lose():
    markdown, _ = parse.html_to_markdown(
        '<h3><img src="a b/x 1.png"></h3><h3><a id="_b1"></a>Part One</h3><h2></h2>'
        "<p><a href='#_b1'>to part one</a> <a href='#_gone'>nowhere</a></p>"
        "<p>Game ( <u>name</u>, publisher )</p>"
        "<p><strong>Students(</strong><strong><u>id</u></strong><strong>, name)</strong></p>"
        "<p>F<sup>h</sup> = 341<sup>3</sup>, H<sub>2</sub>O</p>"
        "<p>$$\\pi_{L}F$$ and snake_case</p>"
    )
    assert "![](a%20b/x%201.png)" in markdown  # out of the heading, and a target with no spaces
    assert "### Part One" in markdown and "[to part one](#part-one)" in markdown
    assert "nowhere" in markdown and "#_gone" not in markdown
    assert not any(line.strip("# ") == "" and line.startswith("#") for line in markdown.splitlines())
    assert "Game ( <u>name</u>, publisher )" in markdown
    assert "**Students(<u>id</u>, name)**" in markdown
    assert "F<sup>h</sup> = 341<sup>3</sup>, H<sub>2</sub>O" in markdown
    assert "$$\\pi_{L}F$$" in markdown and "snake\\_case" in markdown


def test_captions_keep_angle_brackets_that_are_speech():
    from course_copilot.refs.transcript import to_markdown

    captions = ("WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\n"
                '<v Dana>the syntax "CREATE INDEX <name> on <table>".</v>\n\n'
                "2\n00:00:04.000 --> 00:00:06.000\n<i>in italics</i> and <c.yellow>colour</c> A &amp; B\n")
    markdown = to_markdown(captions, "", "T")
    assert 'the syntax "CREATE INDEX \\<name> on \\<table>".' in markdown
    assert "in italics and colour A & B" in markdown and "<v" not in markdown and "<i>" not in markdown


def test_pdf_text_flags_symbols_it_cannot_read_and_keeps_placeholders():
    assert parse._unreadable_symbols("/ABCDEF+CambriaMath", '!"#')
    assert not parse._unreadable_symbols("/ABCDEF+CambriaMath", "⋈")
    assert parse._unreadable_symbols("/QVNNCK+SymbolMT", "s")
    assert not parse._unreadable_symbols("/BJHIXR+Calibri", "!")
    assert parse._note_unread("## Page 3\n\ntext", {3}).endswith(parse.UNREAD_NOTE)
    assert parse._note_unread("## Page 4\n\ntext", {3}) == "## Page 4\n\ntext"
    escaped = parse._escape_angles("CREATE VIEW <name> AS <query>; `<kept>` <https://x.org>\n```\n<also kept>\n```")
    assert escaped.startswith("CREATE VIEW \\<name> AS \\<query>; `<kept>` <https://x.org>")
    assert "\n<also kept>\n" in escaped


def test_a_link_target_with_a_space_is_found():
    from course_copilot.markdown import spaced_links

    text = '![](a%20b/c d.png) [t](x.md "title") [a](<a b.md>) [e](a%20b.md)\n```\n[c](in code.md)\n```'
    assert spaced_links(text) == ["a%20b/c d.png"]


def test_code_on_several_lines_outside_pre_stays_a_block():
    markdown, _ = parse.html_to_markdown('<p>Run:</p><code>MATCH (a)\nRETURN a.name_x</code><p>and <code>one_line</code></p>')
    assert "```\nMATCH (a)\nRETURN a.name_x\n```" in markdown
    assert "`one_line`" in markdown


def test_list_items_a_page_leaves_open_are_items_of_their_own():
    html = """<html><body><p>Grading:</p>
    <ul><li> Assignments: 35%
        <ul><li> PSET 1: 3%
            <li> PSET 2: 5%
        </ul>
    <li> Quizzes: 15% each
    <li><p> Project: 30%
    <li> Participation: 5%
    </ul>
    <ol><li> Why?
        <li> How?
    </ol><p>After.</p></body></html>"""
    for convert in (parse.web_page_markdown, parse.html_to_markdown):
        lines = [line.replace("*", "-", 1).replace("+", "-", 1).rstrip() for line in convert(html)[0].splitlines()
                 if line.strip()]
        assert lines == ["Grading:", "- Assignments: 35%", "  - PSET 1: 3%", "  - PSET 2: 5%", "- Quizzes: 15% each",
                         "- Project: 30%", "- Participation: 5%", "1. Why?", "2. How?", "After."]


def test_list_items_in_no_list_start_lines_of_their_own():
    markdown, _ = parse.web_page_markdown("<body><p>The reading is<li> <a href='https://x.org/a'>One</a>, by A"
                                          "<li> Two</p></body>")
    assert [line for line in markdown.splitlines() if line.strip()] == [
        "The reading is", "- [One](https://x.org/a), by A", "- Two"]


def test_closed_lists_are_written_as_before():
    html = ("<ul><li>A<ul><li>A1</li><li>A2</li></ul></li><li>B</li></ul>"
            "<ol><li>One<ul><li>x</li></ul></li><li>Two</li></ol>")
    assert parse.web_page_markdown(html)[0].splitlines() == [
        "- A", "  - A1", "  - A2", "- B", "", "1. One", "   - x", "2. Two"]


# ---- pages sent in parts --------------------------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures"


def test_code_a_gitbook_page_sends_late_is_kept_in_its_place():
    """Its code blocks come after the article, for a script to move, and only its script data names their language."""
    html = (FIXTURES / "gitbook-streamed.html").read_text(encoding="utf-8")
    markdown = parse.parse_web_page(html, "https://example.gitbook.io/project/iterators").documents[0].markdown
    assert markdown.splitlines() == [
        "# Iterators", "",
        "An iterator can go back to a mark:", "",
        "```java",
        "Iterator<Integer> iter = numbers();",
        "if (iter.hasNext()) {",
        "    iter.next(); // returns 1",
        "}",
        "```", "",
        "Run it:", "",
        "```bash", "$ java Main", "```", "",
        "It prints the plan:", "",
        "```", "-> Join (cost=6)", "        -> Scan (cost=3)", "```", "",
        "That is all.",
    ]


def test_parts_of_a_streamed_page_replace_what_shows_while_they_load():
    html = ("<body><main><h1>Notes</h1><!--$?--><template id='B:0'></template><p>Loading<!--$-->...<!--/$--></p><!--/$-->"
            "<p>After</p><!--$?--><template id='B:9'></template><p>Never came</p><!--/$--></main>"
            "<div hidden id='S:0'><p>First</p><template id='P:a'></template><p>Third</p></div>"
            "<div hidden id='S:a'><p>Second</p></div></body>")
    assert parse.web_page_markdown(html)[0].split("\n\n") == ["# Notes", "First", "Second", "Third", "After", "Never came"]
