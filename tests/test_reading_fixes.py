"""What makes a reference easier to read: code fenced, titles told apart, unchecked pages marked, no dead pictures."""

import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.refs.store import UNCHECKED_NOTE, mark_unchecked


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


def test_code_a_server_sent_as_text_is_fenced_and_prose_is_not(refs, tmp_path: Path):
    folder = tmp_path / "week1"
    folder.mkdir()
    (folder / "hw1.java.txt").write_text("import java.util.*;\n\nclass Flight { List<Flight> next; }\n", encoding="utf-8")
    (folder / "lec02_demo.txt").write_text(
        ".mode column\n.header ON\n\nCREATE TABLE payroll (\n  user_id INT,\n  name TEXT\n);\n\n"
        "SELECT * FROM payroll;\nSELECT name FROM payroll WHERE user_id = 1;\n", encoding="utf-8")
    (folder / "notes.txt").write_text("I'm James. Welcome to the course.\n\nA relation is a set of tuples.\n"
                                      "Tables show it in some order.\nThat order means nothing.\nMore prose here.\n",
                                      encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--title", "Week 1")["ref"]
    text = refs.path / ref / "text"
    assert "```java\nimport java.util.*;" in (text / "hw1.java.txt.md").read_text(encoding="utf-8")
    assert "```sql\n.mode column" in (text / "lec02_demo.txt.md").read_text(encoding="utf-8")
    assert "```" not in (text / "notes.txt.md").read_text(encoding="utf-8")


def test_a_page_titled_like_another_takes_its_own_heading(refs, tmp_path: Path):
    folder = tmp_path / "site"
    folder.mkdir()
    for name, heading in (("index.html", "Intro to SQL"), ("faqs.html", "Frequently Asked Questions"),
                          ("honesty.html", "Academic Honesty")):
        (folder / name).write_text(f"<html><head><title>Intro to SQL</title></head><body><article><h1>{heading}</h1>"
                                   + "<p>Some words about the course and its rules.</p>" * 5 + "</article></body></html>",
                                   encoding="utf-8")
    ref = refs("add", str(folder / "index.html"), "--kind", "course", "--title", "SQL")["ref"]
    refs("add", str(folder / "faqs.html"), str(folder / "honesty.html"), "--into", ref)
    titles = {entry["file"]: entry["title"] for entry in refs("show", ref)["files"]}
    assert titles["faqs.html.md"] == "Frequently Asked Questions" and titles["honesty.html.md"] == "Academic Honesty"
    assert titles["index.html.md"] == "Intro to SQL"


def test_pages_no_one_transcribed_say_so_until_they_are():
    body = "## Page 1\n\nDesigna datastructure\n\n## Page 2\n\n_No text on this page: it is a picture. See the original._\n"
    marked = mark_unchecked(body, set())
    assert marked.count(UNCHECKED_NOTE) == 1 and mark_unchecked(marked, set()) == marked
    assert UNCHECKED_NOTE not in mark_unchecked(marked, {1})


def test_check_fails_on_a_picture_that_leads_nowhere(refs, tmp_path: Path):
    page = tmp_path / "pset.md"
    page.write_text("# Problem Set\n\n![The glitch](dont-panic-glitch.png)\n\nWrite the queries.\n", encoding="utf-8")
    ref = refs("add", str(page), "--kind", "course", "--title", "PS")["ref"]
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))
    problems = run("refs", "check", "--path", str(checkout), ok=False)["problems"]
    assert any("leads to no file: dont-panic-glitch.png" in problem["problem"] for problem in problems)


def test_a_picture_a_markdown_file_shows_from_beside_it_is_kept(refs, tmp_path: Path):
    from PIL import Image

    folder = tmp_path / "sample-project"
    folder.mkdir()
    Image.new("RGB", (40, 30), (200, 0, 0)).save(folder / "diagram.png")
    (folder / "DESIGN.md").write_text("# Design\n\n## Diagram\n\n![Entity relationship diagram](diagram.png)\n\n"
                                      "Example syntax: `![alt](FILENAME)`\n", encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--title", "Sample")["ref"]
    text = (refs.path / ref / "text" / "DESIGN.md").read_text(encoding="utf-8")
    assert "](diagram.png)" not in text and "media/" in text
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))  # check passes: none dead


def test_a_page_read_again_keeps_its_names_when_its_title_changes(refs, monkeypatch):
    from course_copilot.refs import parse

    pages = {"https://cs.example.edu/sql/": "Intro to SQL", "https://cs.example.edu/sql/faqs/": "Intro to SQL"}

    def page(title: str, heading: str) -> bytes:
        return (f"<html><head><title>{title}</title></head><body><article><h1>{heading}</h1>"
                + "<p>Words about the course and its rules.</p>" * 6 + "</article></body></html>").encode()

    monkeypatch.setattr("course_copilot.refs.ingest.fetch",
                        lambda url: parse.Fetched(url, page(pages[url], "FAQs" if "faqs" in url else "Home"), ".html"))
    ref = refs("add", *pages, "--kind", "course", "--title", "SQL")["ref"]
    before = sorted(p.name for p in (refs.path / ref / "text").glob("*.md"))
    raw_before = sorted(p.name for p in (refs.path / ref / "raw").iterdir())
    refs("add", "https://cs.example.edu/sql/faqs/", "--into", ref, "--replace")
    assert sorted(p.name for p in (refs.path / ref / "text").glob("*.md")) == before
    assert sorted(p.name for p in (refs.path / ref / "raw").iterdir()) == raw_before


def test_pictures_a_file_added_alone_shows_from_beside_it_are_kept(refs, tmp_path: Path):
    from PIL import Image

    folder = tmp_path / "handout"
    (folder / "pictures").mkdir(parents=True)
    Image.new("RGB", (40, 30), (0, 120, 0)).save(folder / "pictures" / "new_project.png")
    (folder / "setup.md").write_text("# Setup\n\n![New project dialog](pictures/new_project.png)\n", encoding="utf-8")
    ref = refs("add", str(folder / "setup.md"), "--kind", "course", "--title", "Setup")["ref"]
    text = (refs.path / ref / "text" / "setup.md").read_text(encoding="utf-8")
    assert "](pictures/new_project.png)" not in text and "](../media/" in text
    kept = [p for p in (refs.path / ref / "media").rglob("*.png")]
    assert len(kept) == 1
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", ref, "--path", str(checkout))  # check passes: none dead

    # An HTML file does the same; a picture that is not on disk keeps its link as written.
    (folder / "guide.html").write_text(
        "<html><head><title>Guide</title></head><body><h1>Guide</h1><p>Open the dialog.</p>"
        "<img src='pictures/new_project.png' alt='Dialog'><img src='pictures/gone.png' alt='Gone'></body></html>",
        encoding="utf-8")
    refs("add", str(folder / "guide.html"), "--into", ref)
    text = (refs.path / ref / "text" / "guide.html.md").read_text(encoding="utf-8")
    assert "pictures/gone.png" in text and "pictures/new_project.png" not in text and "](../media/" in text


def test_pictures_a_raw_markdown_file_shows_are_fetched_from_beside_it(refs, monkeypatch):
    import io

    from PIL import Image

    from course_copilot.refs import parse

    url = "https://raw.githubusercontent.com/owner/repo/main/docs/setup.md"
    monkeypatch.setattr("course_copilot.refs.ingest.fetch", lambda u: parse.Fetched(
        u, b"# Setup\n\n![New project dialog](pictures/new_project.png)\n\nThen build it.\n", ".md"))
    png = io.BytesIO()
    Image.new("RGB", (40, 30), (0, 0, 200)).save(png, format="PNG")
    asked = []
    monkeypatch.setattr("course_copilot.refs.ingest.fetch_image",
                        lambda u: asked.append(u) or (png.getvalue(), "png"))
    ref = refs("add", url, "--kind", "webpage", "--title", "Setup")["ref"]
    assert asked == ["https://raw.githubusercontent.com/owner/repo/main/docs/pictures/new_project.png"]
    text = next((refs.path / ref / "text").glob("*.md")).read_text(encoding="utf-8")
    assert "](pictures/new_project.png)" not in text and "](../media/" in text
    assert len(list((refs.path / ref / "media").rglob("*.png"))) == 1


def _png(color: tuple[int, int, int]) -> str:
    import base64
    import io

    from PIL import Image

    data = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(data, format="PNG")
    return base64.b64encode(data.getvalue()).decode()


def test_a_notebook_is_read_as_its_cells_and_outputs(refs, tmp_path: Path):
    """Written as the library's nb2md.py writes it, except that its pictures are kept."""
    long_output = "".join(f"row {n}\n" for n in range(1, 46))
    notebook = {
        "metadata": {"kernelspec": {"language": "python", "name": "python3"}},
        "nbformat": 4,
        "cells": [
            {"cell_type": "markdown", "source": ["# Homework 0\n", "\n", "Answer in SQL.\n"]},
            {"cell_type": "markdown", "source": "![schema](attachment:schema.png) and "
                                                "![lost](attachment:nowhere.png)",
             "attachments": {"schema.png": {"image/png": _png((200, 0, 0))}}},
            {"cell_type": "markdown", "source": f'<img src="data:image/png;base64,{_png((0, 200, 0))}" width=300>'},
            {"cell_type": "code", "source": "%%sql\nSELECT * FROM Users", "outputs": [
                {"output_type": "stream", "name": "stdout", "text": long_output}]},
            {"cell_type": "code", "source": ["x = 1 / 0"], "outputs": [
                {"output_type": "error", "ename": "ZeroDivisionError", "evalue": "division by zero",
                 "traceback": ["..."]}]},
            {"cell_type": "code", "source": "plot()", "outputs": [
                {"output_type": "display_data", "data": {"image/png": _png((0, 0, 200)),
                                                         "text/plain": "<Figure size 640x480 with 1 Axes>"}},
                {"output_type": "execute_result", "data": {"text/html": "<table></table>"}}]},
            {"cell_type": "code", "source": "", "outputs": []},
            {"cell_type": "raw", "source": "raw text"},
        ],
    }
    path = tmp_path / "hw0.ipynb"
    path.write_text(json.dumps(notebook), encoding="utf-8")
    added = refs("add", str(path), "--kind", "course", "--title", "Notebooks")
    ref = added["ref"]
    text = (refs.path / ref / "text" / "hw0.ipynb.md").read_text(encoding="utf-8")
    body = frontmatter.split(text)[1].lstrip("\n")
    assert body.startswith("# Homework 0\n\nAnswer in SQL.\n\n![schema](../media/hw0.ipynb/image-1.png) and "
                           "(a picture embedded in the notebook, lost, is not kept)\n\n"
                           "![](../media/hw0.ipynb/image-2.png)\n\n```sql\n%%sql\nSELECT * FROM Users\n```\n\n"
                           "Output:\n\n```text\nrow 1\n")
    assert "row 40\n… (5 more lines of output)\n```" in body and "row 41" not in body
    assert "```python\nx = 1 / 0\n```\n\nOutput:\n\n```text\nZeroDivisionError: division by zero\n```" in body
    assert ("```python\nplot()\n```\n\nOutput:\n\n```text\n(an HTML output is not kept)\n```\n\n"
            "![](../media/hw0.ipynb/image-3.png)") in body
    assert "Figure size" not in body and body.endswith("```\nraw text\n```\n")
    assert len(list((refs.path / ref / "media" / "hw0.ipynb").glob("*.png"))) == 3
    assert refs("search", "SELECT Users", "--ref", ref)["results"]


def test_a_notebook_that_is_not_json_is_skipped_with_a_reason(refs, tmp_path: Path):
    folder = tmp_path / "nbs"
    folder.mkdir()
    (folder / "broken.ipynb").write_text("{not json", encoding="utf-8")
    (folder / "notes.md").write_text("# Notes\n\nSome notes.\n", encoding="utf-8")
    added = refs("add", str(folder), "--kind", "course", "--title", "Nbs")
    assert any("not a readable Jupyter notebook" in s["reason"] for s in added["skipped"])


def _tar(members: dict[str, bytes], links: dict[str, str] | None = None, gz: bool = True) -> bytes:
    import io
    import tarfile

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz" if gz else "w") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            archive.addfile(info)
    return out.getvalue()


def test_a_tar_gz_is_read_as_a_folder_and_unsafe_members_are_not_written(refs, tmp_path: Path):
    solutions = {f"q{n}.duckdb.sql": f"SELECT {n} AS answer FROM people;\n".encode() for n in range(1, 7)}
    unsafe = {"../escaped.sql": b"SELECT 'out';\n", "/etc/absolute.sql": b"SELECT 'abs';\n"}
    archive = tmp_path / "hw1-sols.tar.gz"
    archive.write_bytes(_tar({**solutions, **unsafe}, links={"linked.sql": "/etc/passwd"}))
    added = refs("add", str(archive), "--kind", "course", "--title", "Homework 1")
    text = refs.path / added["ref"] / "text"
    assert sorted(p.name for p in text.glob("*.md")) == sorted(f"{name}.md" for name in solutions)
    assert not (tmp_path / "escaped.sql").exists()
    assert "SELECT 3 AS answer" in (text / "q3.duckdb.sql.md").read_text(encoding="utf-8")

    # A plain tar, named as nothing in particular, is told by its bytes.
    plain = tmp_path / "bundle.bin"
    plain.write_bytes(_tar({"notes.md": b"# Notes\n\nTar notes.\n"}, gz=False))
    added = refs("add", str(plain), "--kind", "course", "--title", "Bundle")
    assert (refs.path / added["ref"] / "text" / "notes.md").is_file()


def test_a_gz_is_read_as_what_it_holds_whatever_its_name_says(refs, tmp_path: Path):
    import gzip

    lone = tmp_path / "people.csv.gz"
    lone.write_bytes(gzip.compress(b"name,age\nAda,36\nAlan,41\n"))
    added = refs("add", str(lone), "--kind", "course", "--title", "People")
    assert "Ada,36" in (refs.path / added["ref"] / "text" / "people.csv.md").read_text(encoding="utf-8")

    # Named as a gzipped database, really a gzipped tar of SQL files (as CMU's lahman-cmudb2025.db.gz is a tar).
    liar = tmp_path / "lahman.db.gz"
    liar.write_bytes(_tar({"schema.sql": b"CREATE TABLE people (id INT);\n"}))
    added = refs("add", str(liar), "--kind", "course", "--title", "Lahman")
    assert "CREATE TABLE people" in (refs.path / added["ref"] / "text" / "schema.sql.md").read_text(encoding="utf-8")


def test_a_gzip_that_unpacks_too_far_is_refused(refs, tmp_path: Path, monkeypatch):
    import gzip

    monkeypatch.setattr("course_copilot.refs.ingest.MAX_UNPACKED_BYTES", 1000)
    bomb = tmp_path / "zeros.txt.gz"
    bomb.write_bytes(gzip.compress(b"0" * 5000))
    assert "unpacks to more than" in refs("add", str(bomb), "--kind", "course", ok=False)["error"]


def _database(path: Path, people: int) -> Path:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(path)) as db:
        db.executescript("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT, note TEXT, photo BLOB);"
                         "CREATE TABLE teams (id INTEGER PRIMARY KEY, name TEXT);"
                         "CREATE INDEX people_by_name ON people(name);"
                         "CREATE VIEW named AS SELECT name FROM people;"
                         "CREATE TRIGGER no_empty BEFORE INSERT ON teams BEGIN SELECT RAISE(ABORT, 'x') "
                         "WHERE NEW.name = ''; END;")
        db.executemany("INSERT INTO people VALUES (?, ?, ?, ?)",
                       [(n, f"Person {n}", "It's a long note " * 80, b"\x00\x01") for n in range(1, people + 1)])
        db.execute("INSERT INTO teams VALUES (1, 'Cubs')")
        db.commit()
    return path


def test_a_small_sqlite_database_is_read_whole_as_sql(refs, tmp_path: Path):
    added = refs("add", str(_database(tmp_path / "league.db", 3)), "--kind", "course", "--title", "League")
    meta, body = frontmatter.split((refs.path / added["ref"] / "text" / "league.db.md").read_text(encoding="utf-8"))
    assert meta["held"] == "whole"
    assert "```sql\n-- league.db, whole, written out as SQL with sqlite3's iterdump." in body
    assert "INSERT INTO \"people\" VALUES(3,'Person 3'" in body and "CREATE TRIGGER no_empty" in body


def test_a_large_sqlite_database_is_held_as_its_schema_and_first_rows(refs, tmp_path: Path):
    added = refs("add", str(_database(tmp_path / "league.sqlite", 3000)), "--kind", "course", "--title", "League")
    meta, body = frontmatter.split(
        (refs.path / added["ref"] / "text" / "league.sqlite.md").read_text(encoding="utf-8"))
    # 200 rows of each table would make the SQL too long, so fewer are held; the schema is whole all the same.
    assert meta["held"] == "schema and first 100 rows of each table, of 3,001 rows"
    assert f"-- league.sqlite: its {meta['held']}." in body
    assert "-- people: 3,000 rows; the first 100:" in body and "-- teams: 1 rows; the first 1:" in body
    assert "VALUES(100, 'Person 100', 'It''s a long note" in body and "'Person 101'" not in body
    assert "X'0001'" in body
    for statement in ("CREATE TABLE people", "CREATE INDEX people_by_name", "CREATE VIEW named",
                      "CREATE TRIGGER no_empty"):
        assert statement in body
    assert len(body.encode()) <= 200_000 + 1000


def test_a_duckdb_file_is_refused_by_name_whatever_it_is_called(refs, tmp_path: Path):
    duck = tmp_path / "lahman.db"
    duck.write_bytes(b"\x00" * 8 + b"DUCK" + b"\x00" * 100)
    error = refs("add", str(duck), "--kind", "course", ok=False)["error"]
    assert "lahman.db is a DuckDB database" in error
    other = tmp_path / "data.sqlite"
    other.write_bytes(b"not a database at all")
    assert "not a SQLite database" in refs("add", str(other), "--kind", "course", ok=False)["error"]


def test_a_long_csv_is_held_as_its_header_and_first_rows(refs, tmp_path: Path):
    big = tmp_path / "batting.csv"
    big.write_text("player,year,runs\n" + "".join(f"p{n},2024,{n % 90}\n" for n in range(1, 50_001)),
                   encoding="utf-8")
    assert big.stat().st_size > 200_000
    small = tmp_path / "teams.tsv"
    small.write_text("team\tcity\nCubs\tChicago\n", encoding="utf-8")
    added = refs("add", str(big), str(small), "--kind", "course", "--title", "Baseball")
    text = refs.path / added["ref"] / "text"
    meta, body = frontmatter.split((text / "batting.csv.md").read_text(encoding="utf-8"))
    assert meta["held"] == "header and first 200 of 50,000 rows"
    assert "This file holds its header and first 200 of 50,000 rows.\n\n```csv\nplayer,year,runs\np1,2024,1\n" in body
    assert "p200,2024," in body and "p201," not in body
    meta, body = frontmatter.split((text / "teams.tsv.md").read_text(encoding="utf-8"))
    assert "held" not in meta and "Cubs\tChicago" in body  # a short one stays whole


def test_raw_keeps_only_what_is_held_of_a_cut_file(refs, tmp_path: Path):
    rows = "player,year\n" + "".join(f"p{n},2024\n" for n in range(1, 30_001))
    big = tmp_path / "batting.csv"
    big.write_text(rows, encoding="utf-8")
    _database(tmp_path / "league.sqlite", 3000)
    _database(tmp_path / "small.db", 3)
    added = refs("add", str(big), str(tmp_path / "league.sqlite"), str(tmp_path / "small.db"),
                 "--kind", "course", "--title", "Baseball")
    folder = refs.path / added["ref"]

    # A cut CSV: raw/ holds its header and the rows held, under its own name; the text still says what the whole had.
    meta, _ = frontmatter.split((folder / "text" / "batting.csv.md").read_text(encoding="utf-8"))
    assert meta["original"] == "../raw/batting.csv" and meta["held"] == "header and first 200 of 30,000 rows"
    kept = (folder / "raw" / "batting.csv").read_text(encoding="utf-8").splitlines()
    assert len(kept) == 201 and kept[0] == "player,year" and kept[-1] == "p200,2024"

    # A cut database: raw/ holds the SQL that was written, not the database.
    meta, body = frontmatter.split((folder / "text" / "league.sqlite.md").read_text(encoding="utf-8"))
    assert meta["original"] == "../raw/league.sqlite.sql" and "of 3,001 rows" in meta["held"]
    assert not (folder / "raw" / "league.sqlite").exists()
    assert (folder / "raw" / "league.sqlite.sql").read_text(encoding="utf-8") in body

    # A whole one keeps its original.
    meta, _ = frontmatter.split((folder / "text" / "small.db.md").read_text(encoding="utf-8"))
    assert meta["original"] == "../raw/small.db" and meta["held"] == "whole"
    assert (folder / "raw" / "small.db").read_bytes() == (tmp_path / "small.db").read_bytes()

    # A member of an archive that is cut is kept the same way.
    archive = tmp_path / "data.tar.gz"
    archive.write_bytes(_tar({"pitching.csv": rows.replace("p", "q").encode()}))
    refs("add", str(archive), "--into", added["ref"])
    kept = next(folder.joinpath("raw").rglob("pitching.csv")).read_text(encoding="utf-8").splitlines()
    assert len(kept) == 201


def test_empty_files_in_a_folder_or_archive_are_skipped_and_named(refs, tmp_path: Path):
    import zipfile

    folder = tmp_path / "cyberchase"
    folder.mkdir()
    (folder / "1.sql").write_bytes(b"")
    (folder / "2.sql").write_text("  \n\n\t\n", encoding="utf-8")
    (folder / "3.sql").write_text("SELECT title FROM episodes;\n", encoding="utf-8")
    added = refs("add", str(folder), "--kind", "course", "--title", "Cyberchase")
    assert sorted(entry["file"] for entry in added["skipped"] if entry["reason"] == "empty") == ["1.sql", "2.sql"]
    text = refs.path / added["ref"] / "text"
    assert [p.name for p in text.glob("*.sql.md")] == ["3.sql.md"]
    assert not (refs.path / added["ref"] / "raw" / "1.sql").exists()

    for packing in ("zip", "tar"):
        archive = tmp_path / f"problem.{'zip' if packing == 'zip' else 'tar.gz'}"
        if packing == "zip":
            with zipfile.ZipFile(archive, "w") as packed:
                packed.writestr("problem/1.sql", "")
                packed.writestr("problem/2.sql", "﻿\n")
                packed.writestr("problem/README.md", "# Problem\n\nWrite queries.\n")
        else:
            archive.write_bytes(_tar({"problem/1.sql": b"", "problem/README.md": b"# Problem\n\nWrite queries.\n"}))
        added = refs("add", str(archive), "--kind", "course", "--title", f"Problem {packing}")
        assert {entry["file"] for entry in added["skipped"] if entry["reason"] == "empty"} >= {"1.sql"}
        assert [p.name for p in (refs.path / added["ref"] / "text").glob("*.sql.md")] == []


def _photo(size: tuple[int, int], transparent: bool = False) -> bytes:
    """A PNG that looks like a photograph to the slimming rules: smooth colour everywhere, with grain."""
    import io

    from PIL import Image

    across = Image.linear_gradient("L").rotate(90).resize(size)
    down = Image.linear_gradient("L").resize(size)
    grain = Image.effect_noise(size, 40)
    picture = Image.merge("RGB", (across, down, grain))
    if transparent:
        picture.putalpha(128)
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def _diagram(size: tuple[int, int]) -> bytes:
    import io

    from PIL import Image, ImageDraw

    picture = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(picture)
    for n in range(0, size[0], 200):
        draw.rectangle((n + 20, 40, n + 160, 200), outline="black", width=4, fill=(200, 220, 255))
        draw.line((n + 160, 120, n + 220, size[1] - 20), fill="black", width=3)
        draw.text((n + 40, 100), f"Table {n // 200}", fill="black")
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def test_pictures_are_slimmed_by_clear_rules():
    import io

    from PIL import Image

    from course_copilot.refs import images

    name, data = images.slimmed("page-58-1.png", _photo((2400, 1600)))
    assert name == "page-58-1.jpg" and Image.open(io.BytesIO(data)).size == (1600, 1067)  # a photo: JPG, shrunk
    name, data = images.slimmed("arch.png", _diagram((3200, 1000)))
    assert name == "arch.png" and Image.open(io.BytesIO(data)).size == (1600, 500)  # a diagram: shrunk, still PNG
    assert images.slimmed("glass.png", _photo((1000, 700), transparent=True)) is None  # transparent: stays PNG
    assert images.slimmed("small.png", _diagram((800, 400))) is None  # nothing to gain
    photo = Image.open(io.BytesIO(_photo((2000, 1000)))).convert("RGB")
    out = io.BytesIO()
    photo.save(out, "JPEG", quality=95)
    name, data = images.slimmed("staff.jpg", out.getvalue())
    assert name == "staff.jpg" and max(Image.open(io.BytesIO(data)).size) == 1600


def test_copies_of_a_picture_become_one_and_large_ones_shrink(refs, tmp_path: Path):
    folder = tmp_path / "psets"
    banner = _photo((1024, 1024))
    for problem in ("census-taker", "the-private-eye"):
        (folder / problem).mkdir(parents=True)
        (folder / problem / "banner.png").write_bytes(banner)
        (folder / problem / "README.md").write_text(f"# {problem}\n\n![Banner](banner.png)\n\nSolve it.\n",
                                                    encoding="utf-8")
    added = refs("add", str(folder), "--kind", "course", "--title", "Problem sets")
    assert added["figures_slimmed"]["copies_merged"] == 1 and added["figures_slimmed"]["shrunk"] == 1
    ref = refs.path / added["ref"]
    kept = [path.relative_to(ref).as_posix() for path in (ref / "media").rglob("*") if path.is_file()
            and not path.name.startswith(".")]
    assert kept == ["media/census-taker/README/image-1.jpg"]
    for problem in ("census-taker", "the-private-eye"):
        text = (ref / "text" / problem / "README.md").read_text(encoding="utf-8")
        assert "](../../media/census-taker/README/image-1.jpg)" in text
    assert len(refs("search", "Banner", "--figures", "--ref", added["ref"])["results"]) == 1


def test_convert_figures_slims_a_reference_already_held_keeping_one_description(refs, tmp_path: Path):
    from course_copilot.refs.store import slim_media

    folder = tmp_path / "lectures"
    folder.mkdir()
    for n in (1, 2, 3):
        (folder / f"title-{n}.png").write_bytes(_diagram((1200, 300)))  # one title slide, kept three times
    (folder / "photo.png").write_bytes(_photo((2400, 1600)))
    for n in (1, 2):
        (folder / f"lec{n}.md").write_text(f"# Lecture {n}\n\n![](title-{n}.png)\n\n![Staff](photo.png)\n",
                                           encoding="utf-8")
    (folder / "lec3.md").write_text("# Lecture 3\n\n![Title](title-3.png)\n", encoding="utf-8")
    added = refs("add", str(folder), "--kind", "course", "--title", "Lectures", "--no-render")
    ref = refs.path / added["ref"]
    # Held as it was before slimming existed: put the copies back as they were, and describe two differently.
    for path in list((ref / "media").rglob("*.*")):
        if not path.name.startswith("."):
            path.unlink()
    for n in (1, 2, 3):
        (ref / "media" / f"lec{n}" / "image-1.png").parent.mkdir(parents=True, exist_ok=True)
        (ref / "media" / f"lec{n}" / "image-1.png").write_bytes(_diagram((1200, 300)))
    (ref / "media" / "lec1" / "image-2.png").write_bytes(_photo((2400, 1600)))
    for n in (1, 2, 3):
        text = ref / "text" / f"lec{n}.md"
        body = text.read_text(encoding="utf-8")
        body = re.sub(r"!\[[^\]]*\]\(\.\./media/[^)]*title[^)]*\)|!\[[^\]]*\]\(\.\./media/lec\d/image-1\.png\)",
                      f"![{'Described: The course title.' if n == 1 else 'Described: A title slide.' if n == 3 else 'Described: Decorative'}]"
                      f"(../media/lec{n}/image-1.png)", body)
        body = re.sub(r"!\[Staff\]\([^)]*\)", "![Staff](../media/lec1/image-2.png)", body)
        text.write_text(body, encoding="utf-8")
    run("refs", "--library", str(refs.path), "reindex")
    before = sum(path.stat().st_size for path in (ref / "media").rglob("*.png"))

    dry = refs("convert-figures", added["ref"], "--dry-run")
    assert dry["dry_run"] and len(dry["merged"]) == 2 and dry["saved_mb"] > 0
    assert sum(path.stat().st_size for path in (ref / "media").rglob("*.png")) == before  # nothing written

    done = refs("convert-figures", added["ref"])
    assert {entry["into"] for entry in done["merged"]} == {"media/lec1/image-1.png"}
    assert done["shrunk"][-1]["to"] == "media/lec1/image-2.jpg"
    assert done["descriptions_dropped"] == [{"picture": "media/lec1/image-1.png", "kept": "The course title.",
                                             "dropped": ["A title slide.", "Decorative"]}]
    for n in (1, 2, 3):
        body = (ref / "text" / f"lec{n}.md").read_text(encoding="utf-8")
        assert "![Described: The course title.](../media/lec1/image-1.png)" in body
    assert "![Staff](../media/lec1/image-2.jpg)" in (ref / "text" / "lec2.md").read_text(encoding="utf-8")
    assert not (ref / "media" / "lec2").exists() and not (ref / "media" / "lec3").exists()
    figures = refs("search", "course title", "--figures", "--ref", added["ref"])["results"]
    assert len(figures) == 1 and figures[0]["description"] == "The course title."
    assert slim_media(ref)["merged"] == [] and slim_media(ref)["shrunk"] == []  # done once, nothing more to do
    checkout = tmp_path / "shared"
    run("refs", "new-library", str(checkout), "--title", "Shared")
    run("refs", "--library", str(refs.path), "share", added["ref"], "--path", str(checkout))  # check passes


def test_a_description_is_given_wherever_the_picture_is_shown(refs, tmp_path: Path):
    from course_copilot.refs.store import spread_descriptions

    folder = tmp_path / "decks"
    folder.mkdir()
    (folder / "a.png").write_bytes(_diagram((600, 300)))
    (folder / "lec1.md").write_text("# Lecture 1\n\n![](a.png)\n", encoding="utf-8")
    (folder / "lec2.md").write_text("# Lecture 2\n\n![](a.png)\n\nAgain: ![My words](a.png)\n", encoding="utf-8")
    ref = refs("add", str(folder), "--kind", "course", "--title", "Decks", "--no-render")["ref"]
    figure = refs("search", "Lecture", "--figures", "--ref", ref)["results"][0]["figure"]
    refs("figure", figure, "--describe", "A tree of three nodes.")
    texts = [refs.path / ref / "text" / f"lec{n}.md" for n in (1, 2)]
    for text in texts:
        assert text.read_text(encoding="utf-8").count("![Described: A tree of three nodes.](") == 1
    assert "![My words](" in texts[1].read_text(encoding="utf-8")  # words it has are kept

    # One described before this did so is filled in when the pictures are tidied.
    texts[1].write_text(texts[1].read_text(encoding="utf-8").replace("Described: A tree of three nodes.", ""), encoding="utf-8")
    assert refs("convert-figures", ref)["descriptions_copied"] == 1 and spread_descriptions(refs.path / ref) == 0


def test_a_page_read_again_keeps_its_descriptions_when_its_pictures_are_named_anew(refs, tmp_path: Path):
    from course_copilot.refs.store import Document, Library

    page = "# P4\n\nGo.\n\n![{}](../media/{}/image-1.png)\n"
    with Library(refs.path) as library:
        meta = {"id": "c", "kind": "course", "title": "C", "added": "2026-01-01"}
        library.write(meta, [Document("project-4.md", page.format("", "long name".replace(" ", "-")))], [],
                      [("long-name/image-1.png", _diagram((600, 300)))])
        text = library.ref_dir("c") / "text" / "project-4.md"
        text.write_text(text.read_text(encoding="utf-8").replace("![]", "![Described: A version chain.]"), encoding="utf-8")
        for name, size in (("project-4", (600, 300)), ("other", (300, 600))):  # the same picture, then another
            library.add_files("c", [Document("project-4.md", page.format("", name))], [],
                              [(f"{name}/image-1.png", _diagram(size))])
            assert ("![Described: A version chain.](../media/project-4/" in text.read_text(encoding="utf-8")) \
                == (name == "project-4")
