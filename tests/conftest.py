"""Shared test setup."""

import os
import sys
from pathlib import Path

import pytest

# Stands in for LibreOffice: for each file it is given, writes a three-page PDF named after it.
# A file with "broken" in its name gets none, as when LibreOffice cannot open something.
FAKE_OFFICE = """#!{python}
import pathlib
import sys

from pypdf import PdfWriter

args = sys.argv[1:]
assert args[0] == "--headless" and args[2:4] == ["--convert-to", "pdf"], args
out = pathlib.Path(args[args.index("--outdir") + 1])
for name in args[args.index("--outdir") + 2:]:
    if "broken" in name:
        print("Error: source file could not be loaded", file=sys.stderr)
        continue
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=720, height=540)
    writer.write(out / (pathlib.Path(name).stem + ".pdf"))
"""


@pytest.fixture(autouse=True)
def no_office(monkeypatch):
    """Tests run as on a machine without LibreOffice, whatever this machine has installed."""
    monkeypatch.setenv("COURSE_SOFFICE", "/nonexistent/soffice")


@pytest.fixture(autouse=True)
def no_shared_libraries(monkeypatch):
    """Tests see no shared libraries, whatever plugins this machine has installed, unless they set some up."""
    monkeypatch.setenv("COURSE_SHARED_REFS", "")


@pytest.fixture(autouse=True)
def no_kits(tmp_path_factory, monkeypatch):
    """Tests see no kits but those they make: an empty own kits folder, and none from plugins."""
    monkeypatch.setenv("COURSE_KITS_DIR", str(tmp_path_factory.mktemp("own-kits")))
    monkeypatch.setenv("COURSE_SHARED_KITS", "")


@pytest.fixture
def office(tmp_path_factory, monkeypatch) -> Path:
    """A machine with LibreOffice: the stand-in above."""
    folder = tmp_path_factory.mktemp("office")
    program = folder / "soffice"
    program.write_text(FAKE_OFFICE.format(python=sys.executable), encoding="utf-8")
    program.chmod(0o755)
    if os.name == "nt":
        # Windows does not run a script by its first line, so a small launcher starts it with this Python.
        script, program = program, folder / "soffice.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    monkeypatch.setenv("COURSE_SOFFICE", str(program))
    return program
