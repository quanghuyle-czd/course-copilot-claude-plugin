"""`course refs figure --batch`: many figures' descriptions in one call, the same as one at a time, indexed once."""

import json
from pathlib import Path

from click.testing import CliRunner

from course_copilot import frontmatter
from course_copilot.cli import main
from course_copilot.refs.store import Library

PAGES = ("## Page 1\n\nA hash table.\n\n![](../media/d/p1.png)\n\n## Page 2\n\nA tree.\n\n![](../media/d/p2.png)\n\n"
         "## Page 3\n\nThe logo.\n\n![](../media/d/p3.png)\n")


def make_library(root: Path) -> Library:
    lib = Library(root)
    folder = root / "deck"
    (folder / "text").mkdir(parents=True)
    (folder / "media" / "d").mkdir(parents=True)
    for n in (1, 2, 3):  # a tiny PNG each, distinct so each is its own figure
        (folder / "media" / "d" / f"p{n}.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([n]) * 3000)
    (folder / "context.md").write_text(frontmatter.join({"type": "reference", "id": "deck", "title": "Deck",
                                                         "kind": "course", "origin": "x", "added": "2026-12-09"}, ""),
                                       encoding="utf-8")
    (folder / "text" / "d.pdf.md").write_text(frontmatter.join({"type": "reference-text", "content": "extracted"}, PAGES),
                                              encoding="utf-8")
    lib.index("deck")
    return lib


def figure_ids(lib: Library) -> list[str]:
    return [row["key"] for row in lib.db.execute("SELECT key FROM figures ORDER BY file, label, image")]


DESCRIPTIONS = ["A hash table with four slots, keys A to D.", "A B+ tree with root 10 and two leaves.", "decorative"]


def test_batch_matches_one_at_a_time(tmp_path):
    one, many = make_library(tmp_path / "one"), make_library(tmp_path / "many")
    ids_one, ids_many = figure_ids(one), figure_ids(many)
    assert len(ids_one) == 3 and ids_one == ids_many
    for key, text in zip(ids_one, DESCRIPTIONS):
        one.describe_figure(key, text)
    calls = []
    original = many.index
    many.index = lambda ref_id, *a, **k: calls.append(ref_id) or original(ref_id, *a, **k)
    result = many.describe_figures([{"figure": k, "description": t} for k, t in zip(ids_many, DESCRIPTIONS)])
    assert result["applied"] == 3 and result["decorative"] == 1 and not result["failed"]
    assert calls == ["deck"]  # indexed once
    read = lambda lib: (lib.ref_dir("deck") / "text" / "d.pdf.md").read_text(encoding="utf-8")
    assert read(one) == read(many)
    assert figure_ids(one) == figure_ids(many)


def test_batch_reports_failures_and_applies_the_rest(tmp_path):
    lib = make_library(tmp_path)
    ids = figure_ids(lib)
    result = lib.describe_figures([{"figure": "nope", "description": "x y z"}, {"figure": ids[0], "description": ""},
                                   {"figure": ids[1], "description": DESCRIPTIONS[1]}, "junk"])
    assert result["applied"] == 1
    assert [f["figure"] for f in result["failed"]] == ["nope", ids[0], None]


def test_cli_batch(tmp_path):
    lib = make_library(tmp_path / "lib")
    ids = figure_ids(lib)
    lib.db.close()
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"figure": ids[0], "description": DESCRIPTIONS[0]},
                                    {"figure": "nope", "description": "x"}]), encoding="utf-8")
    out = CliRunner().invoke(main, ["refs", "--library", str(tmp_path / "lib"), "figure", "--batch", str(manifest)])
    result = json.loads(out.output)
    assert out.exit_code == 1 and result["applied"] == 1 and result["failed"][0]["figure"] == "nope"
    both = CliRunner().invoke(main, ["refs", "--library", str(tmp_path / "lib"), "figure", ids[0], "--batch", str(manifest)])
    assert both.exit_code != 0
