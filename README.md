# course-copilot

An index and context layer that lets a coding agent work on a course where the instructor keeps it. The instructor's own slides, handouts and documents are the course; course-copilot adds one folder beside them that says what each file holds, how the course fits together and how it is taught. This repo is the tool.

It has three parts:

- a Claude Code plugin: skills for onboarding (creating a course or learning an existing one from its files), setting a course's format, outlining, writing, reviewing and finding references, and three hooks: when a session opens in a course's folder, the index is brought up to date with the files and the agent is told where the course stands (`course status`: its files, its problems counted, and which sections of `context.md` and `style.md` are still empty); after each edit, the homepage is refreshed and the edited file checked, stopping the agent only for a broken structure and passing gaps such as blank required fields back as notes; and when the agent finishes a turn, the index follows whatever files the turn changed, and every course file the turn changed, by any means, is checked the same way
- a course panel beside the chat in Claude Code: the outline, each file with what it is about, what is still to add, and buttons for common requests
- a Python CLI, `course`, that any agent with a shell can call; every command prints JSON

## Start a course

With the plugin enabled:

1. Open Claude Code in the folder where you keep the course's files, or in an empty folder for a new course.
2. If the folder holds your course, ask it to learn the course, or run `/course-copilot:learn-course`. It sorts the files itself, shows you the outline once, and sets it up when you agree. In an empty folder, ask it to set up a course, and it interviews you. Either way it adds one folder there, `course-copilot/`, and your files stay where they are.

Commands act on the course in the folder they run in. Nothing is downloaded besides the tool's Python packages on first run; the presets ship with the plugin.

Setup also puts a short `AGENTS.md` in your folder, unless you have one, which tells an assistant without the plugin where the index is, and a hidden `.claude/settings.json`, there and in `course-copilot/`, naming the plugin and its marketplace, so whoever you share either with, such as a co-instructor, is offered the plugin when they open it in Claude Code. A folder that already had these settings keeps them and gains two entries.

Without an agent, the same starting point is:

```bash
uv run course init ../my-course --title "My course" --preset semester
```

Presets are starting points: `semester` (weeks of lectures, labs and assignments, the default), `self-paced` (modules of lessons and quizzes) and `workshop` (a flat run of sessions and exercises). Everything a preset writes can be edited.

## The course panel

A session opened in a course's folder shows the course beside the chat. A press on a unit or a file opens it in place: a file shows what it is about, opens in Claude's viewer where the app has one, and lists what goes with it. The title of anything still to add is in amber, and the count at the top lists it all.

| Button | What it does |
|---|---|
| Audit all, and Audit on a unit | Asks for a review of the course, or of that unit: gaps, ordering, objectives not covered |
| Check files | Runs `course validate --strict` and shows what it found |
| New | Asks for a new unit, or a file of one of the course's types |
| Add files | Asks to add files you have, copied into the course or linked where they are |
| Compare | Asks how other courses teach what is in that unit, from the reference library |

Apart from Check files and opening a file, a button only writes a request in the message box; nothing happens until you send it. After you close the panel, "Course Panel" above the message box or `/course-panel` brings it back, and `/course-panel <folder>` shows a course from anywhere. It works in the desktop app and in a terminal, and needs a version of Claude Code that runs plugin modules. It does not appear in Claude chats or Cowork.

## What it needs

The tool runs on Linux, macOS and Windows. It needs [uv](https://docs.astral.sh/uv/) on your `PATH`; the first run builds its environment, which takes a few seconds, and later runs take a fraction of one. `bin/course` is the wrapper for macOS, Linux and Git Bash, and `bin/course.cmd` for PowerShell and cmd. On Windows, install [Git for Windows](https://gitforwindows.org/) so Claude Code has a bash shell: the plugin's hooks run in it. Without it Claude Code falls back to PowerShell, where the `course` tool still works but the hooks do not. If uv is missing, the hooks stay quiet, and a session opened in a course tells the agent, which can offer to install it.

Two optional programs let an agent look at pages as well as read them. Nothing fails without them; the tool says what could not be shown.

| Program | What it adds | Linux (Debian, Ubuntu) | macOS | Windows |
|---|---|---|---|---|
| [LibreOffice](https://www.libreoffice.org/) | `course convert --pdf` renders slide decks and Word files to PDF, so a diagram drawn on a slide can be seen | `apt-get install libreoffice-impress libreoffice-writer` | `brew install --cask libreoffice` | its installer; found in `Program Files` without being on `PATH` |
| poppler (`pdftoppm`) | Claude Code uses it to show a PDF page | `apt-get install poppler-utils` | `brew install poppler` | a poppler build with `pdftoppm` on `PATH` |

Set `COURSE_SOFFICE` to LibreOffice's `soffice` program if it is installed somewhere unusual.

## Term calendar

`text/calendar.md` holds the term's dates in its metadata block, and the days the class meets:

```yaml
---
title: Fall 2026
type: calendar
term: 2026-fall
starts: 2026-08-24
ends: 2026-12-11
meets: [mon, wed]
no_classes:
  - {date: 2026-09-07, name: Labor Day}
  - {from: 2026-11-25, to: 2026-11-27, name: Thanksgiving break}
finals: {from: 2026-12-07, to: 2026-12-11}
---
```

`course calendar` gives the date of every meeting, week by week, and the meetings that fall on days without classes. `course validate` checks the dates.

## What it adds to your folder

```
Databases 2025/          # your folder: the course itself
├── Week 1/lecture-1.pptx
├── Week 3/lab-3.docx    # new work is written here too, by you or the agent
├── Exams/
└── course-copilot/      # the index, and what to know about the course
```

`course-copilot/` is laid out like a course in the reference library, so the same tools and habits work on both:

```
my-course/
├── index.md       # homepage: hand-written overview, then the outline under "## Contents"
├── context.md     # what the course is: audience, prerequisites, outcomes, how it is taught
├── style.md       # how it is written and taught, with exemplars, and kinds of file it builds its own way
├── course.yaml    # settings: types and which folders belong to the course
├── AGENTS.md      # the rules every agent follows in this repo
├── text/          # the text of each of your files, linked to it, with notes about it: <id>.md
├── sources/       # links to online material (.link.md), and copies of files brought in from elsewhere
├── media/         # pictures taken from your files, and others the text links to
```

The outline is the course's order and grouping, in the same form as a reference's: a `### ` heading per unit, a line per file, the files that go with one indented beneath it, and tags saying when it happens, whether it is optional, its track and its topics.

```markdown
## Contents

### Course-wide

- [Syllabus](text/syllabus.md)

### Week 1. Sampling

Topics: sampling

- [Why we sample](text/why-we-sample.md) · week 1 Mon
- [Drawing samples](text/drawing-samples.md) · 2027-01-15 · topics: random samples
  - [Drawing samples: solutions](text/drawing-samples-solutions.md)
```

`course outline` gives it as data, and `course organize` takes it back, checked whole; `course add` and `course adopt` place what they make. Each course declares its own format in `course.yaml`:

```yaml
types:
  lecture: {required: [objectives, duration]}
  lab:     {required: [objectives]}
```

`overview`, `syllabus`, `schedule`, `resource`, `missing`, `calendar` and `credits` are types every course has. What each kind of file holds, and the sections of `context.md` and `style.md`, are in the conventions that ship with the tool (`course conventions`), in the reference library's words; a course's `style.md` overrides them. The course's details (institution, code, term, grading) are in the metadata block of `context.md`, in the library's fields; `starts` there gives each dated `when` in the outline its week.

Nothing is stored twice. A file's path under `text/` gives its id (`text/why-we-sample.md` is `why-we-sample`), its first `# heading` gives its title, and its place in the outline gives its order. So a file's metadata block gives its `type`, plus any other fields the course wants, such as a graded file's `assessment`.

**Your files are the course.** Both you and the agent work on them directly, and if a file and the index disagree, the file is right. A text file in the index links to yours as `original`. Its text is made again whenever yours changes, when a session opens and after each turn; its metadata, such as objectives and references, is kept. So nothing is written in the text itself, and if someone does write there, it is left alone and pointed out rather than replaced. Notes it took from the file's own metadata are taken again only when the file changes them. Moved, renamed and renumbered files are followed, and new ones are pointed out, in the folders you agree on, listed under `materials` in `course.yaml` (`course materials list` shows all of this).

New work goes in your folders, in the format you use for its kind, and `course adopt <file> --for <id>` ties it to its place in the outline. Until then its entry is a placeholder.

The agent works on your only copy. It is told to say what it will change in a file you have, and ask first, unless you just asked for exactly that; nothing enforces it beyond Claude Code's own permissions. The tool itself never changes, moves or replaces one of your files. There is no undo here: keep the folder somewhere with version history, such as OneDrive or Google Drive.

`course-copilot/` can also be shared on its own, without the grades, student work or exam keys beside it: a colleague who opens a copy can read and search the text of the course, but needs your files too to work on it.

Material that lives online has a small `.link.md` file with its address and the date it was last read; the tool cannot see whether it has changed, but an agent that can open it can check. A course made before 0.5, a repo of its own with originals in `raw/`, has to be migrated.

A file in `text/` with nothing under its heading is a placeholder, and one whose metadata has `pending` is a stub waiting for material; neither needs its required fields yet.

The tool checks a course against what it declares, nothing more, and grades what it finds. Errors break the structure it relies on: a missing metadata block, an undeclared type. Warnings are gaps a course fills in as it goes: required fields still blank, links to files that do not exist yet, a title written two ways, files in no unit of the outline. `course validate` fails on errors, and on warnings too with `--strict`.

## Use the plugin

Install it once, in Claude Code, from this repo's marketplace; it is then available in every folder:

```
/plugin marketplace add quanghuyle-czd/course-copilot-claude-plugin
/plugin install course-copilot@cazoodle
```

`/plugin marketplace update cazoodle` fetches new versions.

The library of reference courses is added separately, as a connector: with it the agent can search other courses' slides, notes and assignments, and the books and papers they use, while it designs and writes yours. The plugin works without it.

1. Open [claude.ai/customize/connectors](https://claude.ai/customize/connectors) and add a custom connector named `Course Copilot` with the address `https://course.concepedia.online/mcp`.
2. Connect it, and type the invite code shown on the page that opens.

A connector belongs to your claude.ai account, so Claude Code has it wherever you are signed in with that account, on the web too. To add the library to Claude Code on one computer instead:

```bash
claude mcp add --transport http --scope user course-copilot https://course.concepedia.online/mcp
claude mcp login course-copilot
```

`/mcp` shows whether it is connected.

While developing, load it straight from this folder when starting Claude Code in a course's folder:

```bash
claude --plugin-dir /path/to/course-copilot
```

Besides `uv`, nothing needs to go on your `PATH`. While the plugin is enabled, Claude Code puts its `bin/` folder on the agent's `PATH`, so the skills call `course` directly and get the wrapper for whichever shell the agent uses.

To run the CLI yourself, call it through this repo, from any folder:

```bash
uv run --project /path/to/course-copilot course outline
```

or put it on your own `PATH`, which is optional and only for typing it by hand:

```bash
uv tool install --editable .
```

## Commands

| Command | What it does |
|---|---|
| `init [PATH] --title T [--preset P]` | Add `course-copilot/` to a folder |
| `calendar` | The course's term week by week from `text/calendar.md`: every meeting date, and the days without classes |
| `outline [--meta]` | The course's outline as data, as `organize` takes it, the files in no unit, and every file, with each file's metadata on request |
| `organize OUTLINE` | Replace the outline: units, order, files under files, when, topics, parts and graded files' assessment, checked whole first |
| `add TYPE TITLE [--unit U \| --after ID \| --under ID]` | Create a text file of a type and place it in the outline |
| `add --from FILE` | Add a whole outline, with its metadata, from a YAML or JSON file; an item with `type` makes a file, and one with `source` takes its text from that file, which is how an existing course is set up |
| `adopt FILE --for ID` | Make a file the one a planned entry stands for; the entry keeps its place and metadata |
| `materials list` | What the index has not caught up with: files changed, new, moved or gone, and online material with the date it was last read |
| `materials refresh [FILE] [--replace-edits]` | Bring the index up to date with the files, all of them or one |
| `materials done FILE...` | Set a new file aside, or keep the text of a changed one as it is |
| `adopt SOURCE... --type T [--unit U \| --after ID] [--move]` | Bring existing files or folders into the course: markdown as it is, slides, PDF, Word, HTML and text converted; a folder becomes a unit |
| `adopt CAPTIONS --type T --recording URL` | Bring in a recorded lecture as a timed transcript from its SRT or WebVTT captions, each section linked to that moment of the recording |
| `adopt - --type T --origin URL` | Bring in content piped as markdown, written out from a source the tool cannot read itself, with the URL it came from |
| `convert FILE [--to OUT]` | Read a file as markdown without adding it anywhere |
| `convert FILE --pdf OUT` | Render a slide deck or Word file to PDF, to look at its pages (needs LibreOffice) |
| `links [ID] [--ref REF]` | Show what links to what, in both directions, and which files cite a reference |
| `homepage` | Create `index.md`, or bring its outline up to date with the files |
| `status` | Where the course stands: files by type, stubs and placeholders not written yet, problems counted, and the empty sections of `context.md` and `style.md` |
| `validate [--strict]` | Check the course against the rules it declares, and every relative link; fails on errors, and on warnings with `--strict` |
| `schema` | Print the JSON Schema for `course.yaml` |
| `conventions [--section S]` | The conventions every course follows: details, `context.md` and `style.md`, kinds of file and their sections, the outline, names and links |

## Reference library

The reference library is a collection of university courses (slides, notes, assignments, solutions, lecture transcripts) and the books and papers they use. It is hosted: an MCP server, `https://course.concepedia.online/mcp`, which you add as a connector (see above), serves it to the agent with the tools `list_references`, `get_course` (a course's profile, outline or teaching style), `search`, `read_section`, `read_file`, `search_pictures`, `view_page`, `view_picture` and `find_topic` (where each course teaches a topic). Nothing of it is stored on your computer. The `find-references` skill says when the agent uses them.

A course records what it used by reference id: in each file's `references` metadata, and in links such as `[Lohr, ch. 2](ref:lohr-sampling-3e)`. `course links --ref <id>` lists the files that cite one.

## Converting material

`course adopt`, `course add --from` and `course convert` read markdown, text, HTML, PDF, EPUB, PowerPoint, Word, Jupyter notebooks, code and small data files (up to 200 KB, kept as a fenced block in their language; a longer CSV as its header and first rows) and SQLite databases. A PDF's text is tidied as it is converted, keeping its words: a running footer or header is dropped and recorded once in the file's metadata, and in slides an earlier build of a page keeps only its title and a pointer to the page that completes it. Every page keeps its `## Page N` heading, so links to a page still land. Lines set in a monospaced font become code blocks. Pictures are kept as PNG or JPG (an animated GIF as it is), under `media/`. A slide deck or Word file can be rendered to PDF, to look at its pages, where LibreOffice is installed (`course convert FILE --pdf OUT`). Anything else an agent can read, for example through a connector, comes in as markdown it writes out, labelled with where it came from.

## Develop

```bash
uv run pytest
claude plugin validate .
claude plugin test .   # the course panel
```

Not built yet: source-of-truth adapters for external systems.
