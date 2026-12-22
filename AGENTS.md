# course-copilot

This repo is the tool, not a course. It is a Claude Code plugin (skills and hooks) plus a Python CLI. The instructor's files are the course, and agents work on them directly. The tool keeps an index of them and context about them in a folder named `course-copilot/` (`COURSE_DIR`) beside them, a repo of its own, marked by a `course.yaml` at its root. The CLI never changes one of their files. The index is laid out like a course in the reference library: `text/` (every file, with a metadata block), `sources/` (copies of files from elsewhere, and links to online material; a reference has `raw/` instead), `media/` (pictures and other files), `context.md`, `style.md`, and an `index.md` whose `## Contents` is the outline, read and written by `outline.py`. The reference library itself is hosted, behind an MCP server the user adds as a connector; the plugin does not connect to it, works without it, and this CLI has no library code.

## Layout

- `.claude-plugin/plugin.json`, `skills/`, `hooks/`: the plugin.
- `bin/course` and `bin/course.cmd`: wrappers that run the CLI from this repo's environment, for bash and for PowerShell or cmd. Claude Code puts an enabled plugin's `bin/` on the agent's `PATH`, so skills call plain `course` and users install nothing beyond `uv`. Keep `bin/course` executable in git and do not tell users to add it to their `PATH`.
- `src/course_copilot/`: the CLI and library.
  - `model/`: schema for `course.yaml`, which holds a course's settings and vocabulary, not its content; its details are in the metadata block of `context.md`, where a reference has them too.
  - `workspace.py`: find a course repo, read its text files and its outline, validate them.
  - `status.py`: where a course stands (`course status`), told to an agent when a session opens, and the hooks' mark of when a turn began, so the end-of-turn check looks only at what the turn changed.
  - `content.py`: create text files one at a time (`course add`), choose their ids, place them in the outline, read and rewrite the outline (`course outline`, `course organize`), and work out links and backlinks (`course links`).
  - `adopt.py`: bring existing material into a course, converting what is not markdown (`course adopt`, and `course add --from` entries that name a `source`).
  - `materials.py`: the instructor's own files, beside the course's folder, theirs to arrange and edit: which have changed, moved or are new since they were indexed, making the text of a changed one again while keeping its metadata (`refresh`, and `sync`, which the session-start and stop hooks run), tying a new file to its planned entry (`index_as`), and the `.link.md` files of online material (`course materials`). Text someone edited is never replaced unasked. It never changes one of their files. Materials are named by their path from the instructor's folder (`files_home`).
  - `lock.py`: one change to an index at a time, however many sessions are open on it. Anything that writes the index or `.imported.json` holds it (`@locked`).
  - `textfile.py`: reads people's text files whatever system saved them.
  - `homepage.py`: write a course's `index.md`, keeping its overview and writing its outline under `## Contents`.
  - `scaffold.py` and `templates/`: what `course init` writes. `templates/presets/<name>/` is one starting format; `templates/course/` is shared by all of them.
  - `calendar.py`: a course's term calendar, `text/calendar.md`: reading and checking its dates, and laying out the term week by week with every meeting's date (`course calendar`).
  - `conventions.md` and `conventions.py`: the conventions every course follows (`course conventions`): the details' fields, the sections of `context.md` and `style.md`, the kinds of file with the sections each holds, the outline, names, links and gaps. They reuse the reference library's words, so a course reads like the library's. The tool enforces none of it, except that it warns about the form of an `assessment` (`assessment.py`); a course's own `style.md` wins.
  - `assessment.py`: how each field of a graded file's `assessment` is written, so it can be searched: types, dates, likely misspellings, files it names, and `kind` against the kinds the course itself declares. Only ever warnings, in `course validate` and `course organize`. The forms are kept here and in its messages, what each field means in `conventions.md`.
  - `frontmatter.py`, `markdown.py`, `ids.py`: metadata blocks, links and id slugs.
  - `outline.py`: reads and writes the outline, a course's files in units in its `index.md` with when tags, `topics` on units, items and parts, and each graded file's `assessment`; it checks only that files and pages exist and the shape is right, and leaves what a when, a topic or an assessment says to the conventions. It also derives, never stores, the `week` of a when or a due `at` ("week N", or a date counted from the `starts` detail in `context.md`).
  - `convert/`: reading other formats as markdown, for `course adopt`, `course add --from` and `course convert`. `parse.py` converts a file, `pages.py` tidies a PDF's pages, `glyphs.py` turns symbol-font codes and styled math letters into characters, `images.py` keeps pictures as PNG or JPG, `transcript.py` turns captions into a timed transcript, and `render.py` makes PDFs of decks and Word files with LibreOffice where it is installed.

## Used by the library tool

The tool that collects references into the reference library imports this package rather than copying it, so a reference keeps the same format as a course. Keep these importable under the same names, and change them only with that tool in mind: `assessment`, `frontmatter`, `errors`, `ids`, `markdown`'s link and fence helpers, `outline`'s reading, checking and writing, and from `convert`, `Document`, `ConvertError`, `parse.parse_file`, `parse.web_page_markdown`, `render`, `images`, `transcript` and `glyphs`. Names starting with `_` are private and may change.

## Principles

- Anything a person might want to read is a markdown file with a metadata block at the top. Databases are only indexes built from those files and must be rebuildable from them.
- Markdown files link to what they came from and what they belong to, so a reader can navigate in both directions.
- Every course, the user's own or a reference, has an `index.md` homepage giving an overview with links to its parts.
- The tool fixes only mechanics: ids, the metadata block, the outline's form, links. Anything about how a course is taught, including its structure, content types and what each holds, is declared by the course in its own repo. The shared words for it are a document, `conventions.md`, which the skills follow and a course overrides in its own files; code never relies on it. Do not hard-code a pedagogy in the code or the skills. The one exception is the `start-course` skill, whose interview assumes a university course; what it learns is written into the course's own files.
- Text is for finding; the original is for looking. Converted text loses how a page looks, so every result should lead back to the original page or picture, and nothing is described by looking until a search has made it worth the cost.
- Material can arrive in any format. The CLI converts the formats it knows and never calls a connector or other service itself. Anything else comes in as markdown written out by whoever could read it, labelled with where it came from. What nobody can read yet becomes a stub that says so. Nothing is skipped silently.
- Files say where things came from, never how they were fetched or converted. Courses and references use the same fields: `url`, where it is online (never a path on someone's computer); `original`, the file it was made from, linked from it (wherever the instructor keeps it, in a course; under `raw/` in a reference); and, on a stub, `pending`, what is needed to bring it in. No tool, connector, browser or converter is named in a file, its metadata or its text; what a reader needs to know about the text's reliability (a page not checked against the original, captions corrected) is said about the text itself.

## Working here

- Run tests with `uv run pytest`. They must pass on Linux, macOS and Windows.
- Write for all three systems. Read and write text as UTF-8 with `\n` line endings, named explicitly (`encoding="utf-8"`, `newline="\n"`). Paths stored in files or printed inside a course or reference use `/`. Do not shell out to anything a bare Windows lacks, except that the hooks run `bin/course` with `sh`, as Claude Code's own plugins do: on Windows that needs Git for Windows, and without uv the wrapper keeps the hooks quiet instead of failing after every edit. Skills may show bash, but anything piped in must also be accepted as a file.
- Every CLI command prints JSON on stdout and uses the exit code for success or failure. A problem the user can act on is raised as a subclass of `CourseCopilotError` (`errors.py`); the CLI reports it once for every command, so commands do not catch it themselves. Anything else that escapes is reported as a bug.
- Validation problems are `Problem` records naming the file they are about; code reads `path` and `involves`, never the message text.
- Commands act on the course they are run in, from its own folder or the instructor's folder around it; do not add a "which course" argument.
- When the `course.yaml` schema changes, update the presets under `templates/presets/` and the skills that describe it.
