"""Each page of a reference's PDFs as a picture, so a reader can look at a page without opening the PDF.

They are in `media/pages/`, by the PDF's place under raw/: page 42 of raw/slides.pdf is
media/pages/slides.pdf/page-42.webp. They are made from the PDFs when a reference is shared, and can be made again at
any time, so they are not figures: no link leads to them, search does not list them, and the tidying of media/ leaves
them alone (two blank pages are two pages). `media/pages/.made-from.yaml` records which PDF each folder was made from,
by its contents, so only a PDF that is new or changed is done again.
"""

import hashlib
import io
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

PAGES = "media/pages"
RECORD = ".made-from.yaml"
LONGEST = 1400  # pixels on the longer side: small print and handwriting can be read, and models take no more
QUALITY = 75
_IMAGE = re.compile(rf"(?:^|/){PAGES}/.+/page-\d+\.webp$")
_LFS_POINTER = b"version https://git-lfs"
_pdfium = threading.Lock()  # PDFium takes one call at a time; encoding the pictures is what runs side by side


def is_page_image(path: str) -> bool:
    """Whether a file of a reference, by its path, is one of these rather than a figure."""
    return _IMAGE.search(path) is not None


def page_image(folder: Path, source: str, page: int) -> Path | None:
    """The picture of one page of raw/<source>, if it has been made."""
    path = folder / PAGES / source / f"page-{page}.webp"
    return path if path.is_file() else None


def _record(folder: Path) -> dict[str, str]:
    try:
        found = yaml.safe_load((folder / PAGES / RECORD).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return found if isinstance(found, dict) else {}


def _write_record(folder: Path, record: dict[str, str]) -> None:
    path = folder / PAGES / RECORD
    if not record:
        path.unlink(missing_ok=True)
        if path.parent.is_dir() and not any(path.parent.iterdir()):
            path.parent.rmdir()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(dict(sorted(record.items())), f, allow_unicode=True, sort_keys=False)


def _pdfs(folder: Path) -> dict[str, str]:
    """The reference's PDFs, by their place under raw/, each with what its contents hash to. One that a checkout
    without its large files holds only a pointer to is left out: nothing can be said of it."""
    raw = folder / "raw"
    found = {}
    for path in sorted(raw.rglob("*")) if raw.is_dir() else []:
        if path.suffix.lower() != ".pdf" or not path.is_file():
            continue
        with open(path, "rb") as f:
            if f.read(len(_LFS_POINTER)) == _LFS_POINTER:
                continue
            f.seek(0)
            found[path.relative_to(raw).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    return found


def outdated(folder: Path) -> list[str]:
    """The PDFs whose pages have no pictures yet, or pictures of what the PDF was before."""
    record = _record(folder)
    return [source for source, digest in _pdfs(folder).items() if record.get(source) != digest]


def drop(folder: Path, source: str) -> bool:
    """Take away the pictures of a PDF that is gone."""
    record = _record(folder)
    if record.pop(source, None) is None:
        return False
    shutil.rmtree(folder / PAGES / source, ignore_errors=True)
    _write_record(folder, record)
    return True


def make(folder: Path) -> dict:
    """Make the pictures that are missing or out of date, and take away those of PDFs no longer held.

    Returns how many pages were made, and the PDFs that could not be read."""
    raw, made, unreadable = folder / "raw", 0, []
    for source in [source for source in _record(folder) if not (raw / source).is_file()]:
        drop(folder, source)
    pdfs, record = _pdfs(folder), _record(folder)
    for source, digest in pdfs.items():
        if record.get(source) == digest:
            continue
        target = folder / PAGES / source
        shutil.rmtree(target, ignore_errors=True)
        count = _make_pages(raw / source, target)
        if count is None:
            shutil.rmtree(target, ignore_errors=True)
            unreadable.append(source)
        made += count or 0
        record[source] = digest  # an unreadable one too: trying again would change nothing
        _write_record(folder, record)
    return {"pages": made, **({"unreadable": unreadable} if unreadable else {})}


def _make_pages(pdf: Path, target: Path) -> int | None:
    import pypdfium2

    try:
        with _pdfium:
            document = pypdfium2.PdfDocument(pdf)
            count = len(document)
    except pypdfium2.PdfiumError:
        return None
    target.mkdir(parents=True, exist_ok=True)

    def one(number: int) -> None:
        with _pdfium:
            page = document[number]
            picture = page.render(scale=LONGEST / max(page.get_size())).to_pil().convert("RGB")
            page.close()
        data = io.BytesIO()
        picture.save(data, "WEBP", quality=QUALITY)
        (target / f"page-{number + 1}.webp").write_bytes(data.getvalue())

    try:
        with ThreadPoolExecutor() as workers:
            for _ in workers.map(one, range(count)):
                pass
    except pypdfium2.PdfiumError:
        return None
    finally:
        with _pdfium:
            document.close()
    return count
