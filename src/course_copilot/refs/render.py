"""Render slide decks and Word files to PDF with LibreOffice, so their pages can be looked at.

Converted text says what a slide says. A diagram drawn from shapes, a layout, an
annotated figure exist only on the page, and a PDF of the file is the one form in
which an agent can look at that page. LibreOffice is optional: without it nothing
here fails, and the caller is told which files have no page view and why.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

RENDERED_SUFFIXES = (".pptx", ".docx")
NO_OFFICE = ("LibreOffice is not installed, so this file's pages cannot be looked at. Install LibreOffice, "
             "or export the file as a PDF with the same name and add that beside it")
_MAC_APP = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
_WINDOWS_FOLDERS = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")  # where its installer puts it; not on PATH
_BASE_TIMEOUT, _TIMEOUT_PER_FILE = 120, 45  # seconds: LibreOffice is slow to start and slower on big decks


def find_office() -> str | None:
    """The LibreOffice program to run, or None. $COURSE_SOFFICE names one explicitly."""
    chosen = os.environ.get("COURSE_SOFFICE")
    if chosen:
        return chosen if Path(chosen).is_file() else shutil.which(chosen)
    if found := shutil.which("soffice") or shutil.which("libreoffice"):
        return found
    installed = [Path(_MAC_APP)] + [
        Path(os.environ[name]) / "LibreOffice" / "program" / "soffice.exe" for name in _WINDOWS_FOLDERS if os.environ.get(name)
    ]
    return next((str(path) for path in installed if path.is_file()), None)


def render(files: list[Path]) -> dict[Path, bytes | str]:
    """A PDF of each file, as bytes, or the reason there is none."""
    office = find_office()
    if office is None:
        return {file: NO_OFFICE for file in files}

    results: dict[Path, bytes | str] = {}
    # One run per folder: LibreOffice writes every PDF into one output folder, named after its source.
    by_folder: dict[Path, list[Path]] = {}
    for file in files:
        group = by_folder.setdefault(file.parent, [])
        if any(other.stem == file.stem for other in group):
            results[file] = "another file of the same name in the same folder was rendered in its place"
        else:
            group.append(file)

    for group in by_folder.values():
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:  # Windows may still hold its files
            out, profile = Path(work) / "out", Path(work) / "profile"
            out.mkdir()
            # Its own profile, so a LibreOffice the user has open cannot swallow the request.
            command = [office, "--headless", f"-env:UserInstallation={profile.as_uri()}",
                       "--convert-to", "pdf", "--outdir", str(out), *(str(file) for file in group)]
            try:
                done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                                      timeout=_BASE_TIMEOUT + _TIMEOUT_PER_FILE * len(group))
                problem = (done.stderr or done.stdout).strip().splitlines()[-1:] if done.returncode else []
            except subprocess.TimeoutExpired:
                problem = ["LibreOffice took too long and was stopped"]
            except OSError as exc:
                problem = [f"LibreOffice could not be run ({exc})"]
            for file in group:
                pdf = out / f"{file.stem}.pdf"
                if pdf.is_file() and pdf.stat().st_size:
                    results[file] = pdf.read_bytes()
                else:
                    results[file] = "LibreOffice produced no PDF for this file" + (f": {problem[0]}" if problem else "")
    return results
