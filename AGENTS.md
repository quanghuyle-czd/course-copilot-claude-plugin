# course-copilot

This repo is the tool, not a course. It is a Claude Code plugin (skills and hooks) plus a Python CLI. Courses live in their own repos, one course per repo, and are marked by a `course.yaml` at the root. A course is laid out like a reference in the library: `text/` (every file, with a metadata block), `raw/` (originals), `media/` (pictures and other files), `context.md`, `style.md`, and an `index.md` whose `## Contents` is the outline, in the same form as a reference's, read and written by `refs/outline.py` for both.

## Layout

- `.claude-plugin/plugin.json`, `skills/`, `hooks/`: the plugin.
- `bin/course` and `bin/course.cmd`: wrappers that run the CLI from this repo's environment, for bash and for PowerShell or cmd. Claude Code puts an enabled plugin's `bin/` on the agent's `PATH`, so skills call plain `course` and users install nothing beyond `uv`. Keep `bin/course` executable in git and do not tell users to add it to their `PATH`.
- `src/course_copilot/`: the CLI and library.
  - `model/`: schema for `course.yaml`, which holds a course's settings, details and vocabulary, not its content.
  - `workspace.py`: find a course repo, read its text files and its outline, validate them.
  - `status.py`: where a course stands (`course status`), told to an agent when a session opens, and the hooks' mark of when a turn began, so the end-of-turn check looks only at what the turn changed.
  - `content.py`: create text files one at a time (`course add`), choose their ids, place them in the outline, read and rewrite the outline (`course outline`, `course organize`), and work out links and backlinks (`course links`).
  - `adopt.py`: bring existing material into a course, converting what is not markdown (`course adopt`, and `course add --from` entries that name a `source`).
  - `credits.py`: copy a figure from the library into a course and record its source (`course refs use`).
  - `homepage.py`: write a course's `index.md`, keeping its overview and writing its outline under `## Contents`.
  - `scaffold.py` and `templates/`: what `course init` writes. `templates/presets/<name>/` is one starting format; `templates/course/` is shared by all of them.
  - `kits.py`: kits, the files and term calendars courses start from, such as an institution's: finding them, laying them over a preset (`course init --kit`, `course kit apply`), tracking what each course changed (`kits.lock`, `course kit status`), saving a course as one (`course kit save`), and working out meeting dates from a term calendar (`course calendar`). The tool ships no kits; they are content, published from their own repos.
  - `plugins.py`: finds the folders of installed Claude Code plugins, where shared libraries and kits are published.
  - `conventions.md` and `conventions.py`: the conventions every course follows (`course conventions`): the details' fields, the sections of `context.md` and `style.md`, the kinds of file with the sections each holds, the outline, names, links and gaps. They reuse the reference library's words, so a course reads like the library's. The tool enforces none of it, except that it warns about the form of an `assessment` (`assessment.py`); a course's own `style.md` wins.
  - `assessment.py`: how each field of a graded file's `assessment` is written, so it can be searched: types, dates, likely misspellings, files it names, and `kind` against the kinds the course itself declares. Only ever warnings, in `course validate`, `course organize`, `course refs organize` and `course refs check`. The forms are kept here and in its messages, what each field means in `conventions.md`.
  - `frontmatter.py`, `markdown.py`, `ids.py`: metadata blocks, links and id slugs.
  - `refs/`: the reference library. `parse.py` converts sources to markdown (also used by `course adopt` and `course convert`), `store.py` writes each reference's folder and keeps the search index, `render.py` makes PDFs of decks and Word files with LibreOffice where it is installed, `images.py` keeps pictures as PNG or JPG, `page_images.py` makes a picture of each PDF page (`media/pages/`) when a reference is shared, `ingest.py` ties them together. `outline.py` reads and writes a reference's outline, its files in units in its `index.md` with when tags, `topics` on units, items and parts, and each graded file's `assessment` (`course refs organize`, `course refs outline`); it checks only that files and pages exist and the shape is right, and leaves what a when, a topic or an assessment says to the library's conventions. It also derives, never stores, the `week` of a when or a due `at` ("week N", or a date counted from the course's `starts` detail), and finds where outlines teach a topic (`course refs topics`). `shared.py` finds the read-only shared libraries (named in `COURSE_SHARED_REFS`, or installed as plugins; a connector is planned), and `publish.py` makes and checks one from a checkout of its repo (`course refs share`, `course refs check`). A course holds the papers it uses as parts of it; a book stands by itself at the library's top, and every course that uses it links the one. `work_key` in `store.py` tells that two references are one work: copies of a paper are given once in search, and a book is refused when the library already holds it.
  - `sources/`: placeholder for source-of-truth adapters.

## Principles

- Anything a person might want to read is a markdown file with a metadata block at the top. Databases are only indexes built from those files and must be rebuildable from them.
- Markdown files link to what they came from and what they belong to, so a reader can navigate in both directions.
- Every course, the user's own or a reference, has an `index.md` homepage giving an overview with links to its parts.
- The tool fixes only mechanics: ids, the metadata block, the outline's form, links. Anything about how a course is taught, including its structure, content types and what each holds, is declared by the course in its own repo. The shared words for it are a document, `conventions.md`, which the skills follow and a course overrides in its own files; code never relies on it. Do not hard-code a pedagogy in the code or the skills. The one exception is the `course-onboarding` skill, whose interview assumes a university course; what it learns is written into the course's own files.
- Text is for finding; the original is for looking. Converted text loses how a page looks, so every result should lead back to the original page or picture, and nothing is described by looking until a search has made it worth the cost.
- Material can arrive in any format. The CLI converts the formats it knows and never calls a connector or other service itself. Anything else comes in as markdown written out by whoever could read it, labelled with where it came from. What nobody can read yet becomes a stub that says so. Nothing is skipped silently.
- Files say where things came from, never how they were fetched or converted. Courses and references use the same fields: `url`, where it is online (never a path on someone's computer); `original`, the original kept under `raw/`, linked from the file; and, on a stub, `pending`, what is needed to bring it in. No tool, connector, browser or converter is named in a file, its metadata or its text; what a reader needs to know about the text's reliability (a page not checked against the original, captions corrected) is said about the text itself.

## Working here

- Run tests with `uv run pytest`. They must pass on Linux, macOS and Windows.
- Write for all three systems. Read and write text as UTF-8 with `\n` line endings, named explicitly (`encoding="utf-8"`, `newline="\n"`). Paths stored in files or printed inside a course or reference use `/`. Do not shell out to anything a bare Windows lacks; the hook calls `uv` directly, not a shell script. Skills may show bash, but anything piped in must also be accepted as a file.
- Every CLI command prints JSON on stdout and uses the exit code for success or failure. A problem the user can act on is raised as a subclass of `CourseCopilotError` (`errors.py`); the CLI reports it once for every command, so commands do not catch it themselves. Anything else that escapes is reported as a bug.
- Validation problems are `Problem` records naming the file they are about; code reads `path` and `involves`, never the message text.
- Commands act on the course repo they are run in; do not add a "which course" argument.
- When the `course.yaml` schema changes, update the presets under `templates/presets/` and the skills that describe it.
