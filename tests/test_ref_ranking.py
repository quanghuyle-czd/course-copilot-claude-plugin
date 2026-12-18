"""What a search puts first: text that answers over text that only matches, and no one course in place of the rest."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from course_copilot.cli import main
from course_copilot.refs.parse import CODE_LANGUAGES
from course_copilot.refs.store import CODE_WEIGHT, THIN_WEIGHT, search_weight

EXPLAINED = "A hash join reads the smaller input into a hash table, then probes it with each row of the larger input."


@pytest.fixture
def refs(tmp_path: Path):
    def run(*args: str) -> dict:
        result = CliRunner().invoke(main, ["refs", "--library", str(tmp_path / "library"), *args])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    return run


def add(refs, folder: Path, ref: str, files: dict[str, str]) -> None:
    source = folder / ref
    source.mkdir()
    for name, text in files.items():
        (source / name).write_text(text, encoding="utf-8")
    refs("add", str(source), "--kind", "course", "--id", ref, "--title", ref)


def files_of(found: dict) -> list[tuple[str, str]]:
    return [(result["ref"], result["locator"].split(" › ")[0]) for result in found["results"]]


def test_a_lecture_comes_before_code_and_title_pages_named_for_the_topic(refs, tmp_path):
    add(refs, tmp_path, "course-a", {"hash_join.cpp": "// hash join\nvoid hash_join();\n", "title.md": "# Hash join\n\nHash join\n",
                                     "lecture.md": f"# Hash join\n\n{EXPLAINED}\n"})
    assert files_of(refs("search", "hash join"))[0] == ("course-a", "lecture.md")
    assert files_of(refs("search", "void hash_join"))[0][1].startswith("hash_join.cpp")  # code is still found as code


def test_one_course_does_not_crowd_out_another(refs, tmp_path):
    add(refs, tmp_path, "course-a", {f"a{i}.md": f"# Hash join\n\n{EXPLAINED} Part {i}.\n" for i in range(12)})
    add(refs, tmp_path, "course-b", {"b.md": f"# Joins\n\nFirst, sorting. {EXPLAINED} " + "More on sorting and on cost. " * 12})
    first = [ref for ref, _ in files_of(refs("search", "hash join", "--limit", "5"))]
    assert "course-b" in first and len(first) == 5  # and what course-a has beyond its share fills the rest
    assert len(files_of(refs("search", "hash join", "--ref", "course-a"))) == 10  # asked alone, a course has no share


def test_one_file_does_not_crowd_out_another(refs, tmp_path):
    long = "".join(f"## Hash join {i}\n\n{EXPLAINED} Part {i}.\n\n" for i in range(12))
    add(refs, tmp_path, "course-a", {"long.md": f"# Lecture\n\n{long}", "other.md": f"# Joins\n\nReview. {EXPLAINED}\n"})
    add(refs, tmp_path, "course-b", {"b.md": f"# Hash join\n\n{EXPLAINED}\n"})
    assert ("course-a", "other.md") in files_of(refs("search", "hash join"))[:4]


@pytest.mark.parametrize("suffix", sorted(CODE_LANGUAGES))
def test_every_kind_of_code_counts_as_code(suffix):
    assert search_weight(f"src/join{suffix}.md", EXPLAINED) == CODE_WEIGHT


def test_what_counts_as_thin():
    assert search_weight("slides.pdf.md", "Hash join\n\n_Footer: 15-445 (Fall 2025)_\n") == THIN_WEIGHT
    assert search_weight("slides.pdf.md", EXPLAINED) == 1
