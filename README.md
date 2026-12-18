# course-copilot

A small harness for building courses with coding agents. One repo is one course; this repo is the tool that works on them.

It has two parts:

- a Claude Code plugin: skills for onboarding (creating a course or importing an existing one), setting a course's format, outlining, drafting, reviewing and finding references, and three hooks: when a session opens in a course, the agent is told where the course stands (`course status`: its files, its problems counted, and which sections of `context.md` and `style.md` are still empty); after each edit, the homepage is refreshed and the edited file checked, stopping the agent only for a broken structure and passing gaps such as blank required fields back as notes; and when the agent finishes a turn, every course file the turn changed, by any means, is checked the same way
- a Python CLI, `course`, that any agent with a shell can call; every command prints JSON

## Start a course

With the plugin enabled:

1. Make an empty folder for the course. Put any material you already have for it inside, if you like.
2. Open Claude Code in that folder.
3. Ask it to set up a course. The onboarding skill imports what you have or interviews you, and creates the course in that folder.

The folder is the course: every command acts on the course in the folder it runs in. Nothing is downloaded besides the tool's Python packages on first run; the presets ship with the plugin.

Every course has a `.claude/settings.json` naming the plugin and its marketplace, so whoever opens a copy of the course in Claude Code, such as a co-instructor, is offered the plugin without installing it first. A folder that already had one keeps its settings and gains these two entries.

Without an agent, the same starting point is:

```bash
uv run course init ../my-course --title "My course" --preset semester
```

Presets are starting points: `semester` (weeks of lectures, labs and assignments, the default), `self-paced` (modules of lessons and quizzes) and `workshop` (a flat run of sessions and exercises). Everything a preset writes can be edited.

## What it needs

The tool runs on Linux, macOS and Windows. It needs [uv](https://docs.astral.sh/uv/) on your `PATH`; the first run builds its environment, which takes a few seconds, and later runs take a fraction of one. `bin/course` is the wrapper for macOS, Linux and Git Bash, and `bin/course.cmd` for PowerShell and cmd. On Windows, install [Git for Windows](https://gitforwindows.org/) so Claude Code has a bash shell; without it Claude Code falls back to PowerShell, which the tool also supports.

Two optional programs let an agent look at pages as well as read them. Nothing fails without them; the tool says what could not be shown.

| Program | What it adds | Linux (Debian, Ubuntu) | macOS | Windows |
|---|---|---|---|---|
| [LibreOffice](https://www.libreoffice.org/) | Slide decks and Word files are rendered to PDF when added to the library, so a diagram drawn on a slide can be seen | `apt-get install libreoffice-impress libreoffice-writer` | `brew install --cask libreoffice` | its installer; found in `Program Files` without being on `PATH` |
| poppler (`pdftoppm`) | Claude Code uses it to show a PDF page | `apt-get install poppler-utils` | `brew install poppler` | a poppler build with `pdftoppm` on `PATH` |

Set `COURSE_SOFFICE` to LibreOffice's `soffice` program if it is installed somewhere unusual.

## Kits

A preset gives a course its format. A kit gives it the context it is taught in: an institution's required syllabus sections and policy statements, a department's shared style, and the dates of each term. A kit can also carry a whole format, `course.yaml` and `style.md` included, so a course someone likes can be saved and reused.

```bash
course init --title "Intro Stats" --kit <institution> --kit <department> --term 2026-fall
```

Kits are laid over the preset in the order given, each replacing what the earlier ones wrote. The course gets its own copy of everything, so it works without the kit, and `kits.lock` records which kit each file came from and what it looked like then. `course kit status` tells the course's own edits from changes made to the kit since, and `course kit update` takes the kit's new version of every file the course has not edited, listing those changed on both sides to merge by hand.

A kit is a folder:

```
<kit-name>/
├── kit.yaml        # title and description; the folder's name is the kit's name
├── files/          # copied into the course as laid out here, such as text/integrity-policy.md
└── calendars/      # one file per term, such as 2026-fall.md
```

Text files can use `{{course_title}}`, and `{{course_title_yaml}}` inside `course.yaml`. A term calendar is a markdown file whose metadata block holds the dates:

```yaml
---
title: Fall 2026
type: calendar
term: 2026-fall
starts: 2026-08-24
ends: 2026-12-11
no_classes:
  - {date: 2026-09-07, name: Labor Day}
  - {from: 2026-11-25, to: 2026-11-27, name: Thanksgiving break}
finals: {from: 2026-12-07, to: 2026-12-11}
---
```

`--term` copies it to `text/calendar.md` (with `type: calendar`), where the course adds `meets: [mon, wed]`. To move a course to another term, run `course kit apply <kit> --term <term>`: it replaces the calendar and keeps `meets`, and leaves every other file alone. Then `course calendar` gives the date of every meeting, week by week, and the meetings that fall on days without classes. `course validate` checks the dates.

Your own kits live in `~/.course-copilot/kits` (set `COURSE_KITS_DIR` to move them); `course kit save` writes there. To publish kits for a team, keep them in a repo under `kits/<name>/` with a `.claude-plugin/plugin.json` (`course kit save --to <checkout>` sets that up) and add it to a plugin marketplace. The `kits/` folder of every installed plugin is searched; `COURSE_SHARED_KITS` lists such folders instead. Kits from plugins are read-only, and an own kit of the same name hides one. One plugin can carry both kits and a shared reference library.

## What a course repo looks like

A course is laid out like a course in the reference library, so the same tools and habits work on both:

```
my-course/
├── index.md       # homepage: hand-written overview, then the outline under "## Contents"
├── context.md     # what the course is: audience, prerequisites, outcomes, how it is taught
├── style.md       # how it is written and taught, with exemplars, and kinds of file it builds its own way
├── course.yaml    # settings: details and types
├── AGENTS.md      # the rules every agent follows in this repo
├── text/          # every file of the course, content and course-wide documents alike: <id>.md
├── raw/           # the originals text was converted from
├── media/         # pictures, recordings, code and data the text links to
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
details: {institution: ..., code: STAT 200, term: Fall 2026, starts: 2026-08-24}   # the library's fields
types:
  lecture: {required: [objectives, duration]}
  lab:     {required: [objectives]}
```

`document` (syllabus, schedule, policies), `calendar` and `credits` are types every course has. What each kind of file holds, and the sections of `context.md` and `style.md`, are in the conventions that ship with the tool (`course conventions`), in the reference library's words; a course's `style.md` overrides them. `starts` gives each dated `when` in the outline its week.

Nothing is stored twice. A file's path under `text/` gives its id (`text/why-we-sample.md` is `why-we-sample`), its first `# heading` gives its title, and its place in the outline gives its order. So a file's metadata block gives its `type`, plus any other fields the course wants, such as a graded file's `assessment`.

Every file in `text/` is part of the course, except drafts. A draft, `text/<id>.draft.md`, is work in progress: nothing lists it or links to it, and `course validate` checks it for errors but not for blanks. New content and revisions are written in a draft (`course draft start <id>` copies the file) and put in place with `course draft accept <id>`, once `course draft diff <id>` shows what changes. A file with nothing under its heading is a placeholder, and one whose metadata has `imported.pending` is a stub waiting for material; neither needs its required fields yet.

The tool checks a course against what it declares, nothing more, and grades what it finds. Errors break the structure it relies on: a missing metadata block, an undeclared type. Warnings are gaps a course fills in as it goes: required fields still blank, links to files that do not exist yet, a title written two ways, files in no unit of the outline. `course validate` fails on errors, and on warnings too with `--strict`.

## Use the plugin

Install it once, in Claude Code, from this repo's marketplace; it is then available in every folder:

```
/plugin marketplace add quanghuyle-czd/course-copilot-claude-plugin
/plugin install course-copilot@cazoodle
```

`/plugin marketplace update cazoodle` fetches new versions.

The plugin also connects Claude Code to a library of reference courses, an MCP server at `https://course.concepedia.online/mcp`: the agent can search other courses' slides, notes and assignments, and the books and papers they use, while it designs and writes yours. `/mcp` shows whether it is connected.

While developing, load it straight from this folder when starting Claude Code in a course repo:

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
| `init [PATH] --title T [--preset P] [--kit K]... [--term T]` | Turn a folder into a course repo, under git unless it already is, with any kits laid over the preset |
| `kit list`, `kit show K` | See the kits on this machine: your own and those from installed plugins |
| `kit apply K... [--term T] [--replace]` | Copy kits into an existing course; files it already has are kept unless `--replace` |
| `kit status`, `kit update` | See which files from kits the course or the kit has changed since; take the kit's changes to files the course has not edited |
| `kit save NAME --title T [--include P]... [--to DIR]` | Save the course's format and documents as a kit, in your own kits or a checkout to publish |
| `calendar` | The course's term week by week from `text/calendar.md`: every meeting date, and the days without classes |
| `outline [--meta]` | The course's outline as data, as `organize` takes it, the files in no unit, every file, and the drafts, with each file's metadata on request |
| `organize OUTLINE` | Replace the outline: units, order, files under files, when, topics, parts and graded files' assessment, checked whole first |
| `add TYPE TITLE [--unit U \| --after ID \| --under ID]` | Create a text file of a type and place it in the outline |
| `add --from FILE` | Add a whole outline, with its metadata, from a YAML or JSON file; an item with `type` makes a file, and one with `source` takes its text from that file, which is how a course is imported |
| `draft start ID`, `draft diff ID`, `draft accept ID` | Work on a file in a draft, `text/<id>.draft.md`, kept out of the course; see how it differs; put it in place (with `--unit`, `--after` or `--under` for a new file) |
| `draft list` | Every draft, the file it is a draft of, and whether the course has that file yet |
| `adopt SOURCE... --type T [--unit U \| --after ID] [--move]` | Bring existing files or folders into the course: markdown as it is, slides, PDF, Word, HTML and text converted; a folder becomes a unit |
| `adopt CAPTIONS --type T --recording URL` | Bring in a recorded lecture as a timed transcript from its SRT or WebVTT captions, each section linked to that moment of the recording |
| `adopt - --type T --origin O --via V` | Bring in content piped as markdown, read by something the tool cannot use itself |
| `convert FILE [--to OUT]` | Read a file as markdown without adding it anywhere |
| `convert FILE --pdf OUT` | Render a slide deck or Word file to PDF, to look at its pages (needs LibreOffice) |
| `links [ID] [--ref REF]` | Show what links to what, in both directions |
| `homepage` | Create `index.md`, or bring its outline up to date with the files |
| `status` | Where the course stands: files by type, stubs and placeholders not written yet, drafts, problems counted, and the empty sections of `context.md` and `style.md` |
| `validate [--strict]` | Check the course against the rules it declares, and every relative link; fails on errors, and on warnings with `--strict` |
| `schema` | Print the JSON Schema for `course.yaml` |
| `conventions [--section S]` | The conventions every course follows: details, `context.md` and `style.md`, kinds of file and their sections, the outline, names and links |
| `refs add SOURCE... --kind K` | Add files, folders and URLs to the reference library as one reference |
| `refs add SOURCE... --into REF` | Add more sources, such as further pages of a site, to an existing reference |
| `refs link URL --kind K --title T` | Add a hosted source, such as a video, as a link with notes and an optional transcript |
| `refs notes REF FILE --based-on B` | Add or replace a reference's notes; `-` reads them from stdin |
| `refs transcript REF FILE` | Add or replace a linked source's transcript |
| `refs search QUERY` | Full-text search across the library; full matches first, stray matches left out |
| `refs search QUERY --figures` | Search the library's pictures by the text around them and their descriptions |
| `refs figure ID [--describe TEXT]` | Show one figure, or record what it shows after looking at it |
| `refs use ID [--in ITEM]` | Copy a figure into the course's `media/` and record its source in `text/credits.md` |
| `refs get SECTION` | Print one section from a search result |
| `refs list [--where F=V]...`, `refs show REF` | See what is in the library, optionally only references with given details |
| `refs meta REF [FIELD=VALUE]...` | Set details a search can filter on, such as `institution=MIT` or `level=undergraduate`, or `part_of=<id>` or `author=<names>` |
| `refs role REF FILE... --as ROLE` | Label files with the part they play, such as syllabus, lecture or assignment |
| `refs remove REF` | Delete a reference from your own library |
| `refs copy REF` | Copy a reference from a shared library into your own, to change it |
| `refs new-library [PATH] --title T` | Make a folder, usually a checkout of an empty repo, a shared library |
| `refs share REF` | Copy a reference from your own library into the shared library checked out here, with a picture of each page of its PDFs in `media/pages/` |
| `refs check [--fix]` | Check a shared library checkout before publishing; fails on problems. `--fix` mends what the tool can, such as page pictures that are missing or out of date |
| `refs reindex` | Rebuild the search index after editing files by hand; fails if a reference cannot be read |

## Reference library

The library holds reference courses, books, articles and web pages. It is shared by every course and lives in `~/.course-copilot/refs` (set `COURSE_REFS_DIR` to move it). Each reference is one folder you can read directly:

```
<ref-id>/
├── context.md # what it is (metadata) and what to know: a course's profile, a book's overview
├── index.md   # its files in order, written by the tool
├── text/      # the reference as markdown, one file per source file
├── raw/       # the original files, untouched
└── media/     # pictures pulled out of slides, Word files, PDFs and web pages
```

Supported sources are markdown, text, HTML, PDF, EPUB, PowerPoint, Word, Jupyter notebooks, code, SQLite databases, zip, tar and gzip archives and web pages, as local files or as URLs. Anything else an agent can read, for example through a connector, is added as text it writes out (`course refs add -`), labelled with where it came from and what read it. Several sources given together, such as the pages of a course site, become one reference.

A reference's `context.md` holds its metadata and what to know about it: its details, such as a course's institution, code, term, level and subject, are its metadata block (`--meta` when adding, `course refs meta` later), and its body, written with `course refs notes`, is the summary an agent reads first. A course's teaching style, how it is taught with each point linked to pages that show it, is a second such file beside it, `style.md`, written with `course refs style <id> <file> --based-on <basis>` (without a file, it moves a style written earlier as `text/style.md` up, its links rewritten); it is searchable (`--role style`), links the reference's files from its top as the context does, and `course refs show` says whether a reference has one (`style`). Its `index.md` only lists its files and is written by the tool alone. A reference can carry details about its source, such as a course's institution, code, term, level and subject (`--meta` when adding, `course refs meta` later), and `--where field=value` narrows a list or search to the references that have them; a value written `[a, b]` is a list, matched by any item, and one written `{homework: 50, final: 50}` a mapping, matched by key (`--where grading=homework`) or by a key's value (`--where grading.homework=50`). Each text file can be labelled with its role in the source, such as syllabus, lecture or assignment (`course refs role`), which makes it findable by that word and lets `--role` narrow a search. The tool keeps no list of fields or roles: each library chooses its own words. A reference's order is the order its sources were added in, kept in its `index.md`; give a course's sources in the order it teaches them. A video or other part of a course is linked to it with `--part-of`, and the course then lists its parts. A work a course uses but that exists apart from it, such as a textbook or a paper, is a reference of its own, and the course links to it by id from its context, `[Lohr, ch. 2](ref:lohr-sampling)`, so the link holds whichever library each is in. `course refs show` lists what a reference `uses` and what it is `used_by`, `--uses <id>` narrows a list or search to the references that link to one (`--uses-as <word>` to those whose link is on a line starting with that word, such as `Required:`), and `course refs check` lists linked works not collected yet. A link can also name one file or section of a work after a `#`, `(ref:lohr-sampling#book.pdf.md/page-42)`, and notes link a reference's own files by their path, `[HW3](hw3.md)`; `course refs links <id> [file]` lists what a reference or one of its files links to and is linked from, and `course refs check` fails on a link that lands on no file or section. Links in the source's own pages count the same way, so a cross-reference a course makes sits on the page that makes it: a web page's own links to addresses the library holds are written to its copies when it is added (`course refs relink <id>` does it for pages added earlier), `[HW2 due](hw2-joins-and-reports.md)`, or `(ref:<id>#<file>)` for another reference's, and other addresses stay as they are; and words a page already has can be made a link, `course refs link-text <id> <file> [--page N] --words "for HW6" --to hw6.md[#page-N]`, which changes none of them, is recorded in the file's header and is kept when the page is transcribed again or the file added again. A work that cannot be stored, such as a copyrighted textbook, is added as a link with its details and, where available, its table of contents. Every reference also has a catalogue entry, its title, author and details as a searchable section, so it can be found even with no text. A hosted source that is not worth storing, such as a video, is added with `course refs link`: the library keeps its URL, a `context.md` with a summary and outline, and a `text/transcript.md` if you supply one.

Code and small data files (`.sql`, `.java`, `.py`, `.csv` and the like, up to 200 KB) are kept as one fenced block in their language; a zip of a course's code or handouts (up to 50 MB) is unpacked and added as a folder is. `add` reports which text files each source became (`sources`), takes `--source-url FILE=URL` for a file downloaded elsewhere, and refuses a URL the reference already holds unless `--replace`; `share` takes several ids and checks once. A web page keeps its own structure: its main content (navigation, banners and tables of contents dropped) with its headings, links made absolute, lists (lettered ones keep their letters), inline code, code blocks with their language, tables and MathJax math as `$...$`. A PDF's text is tidied as it is converted, keeping its words: a running footer or header is dropped and recorded once in the file's metadata, and in slides (landscape pages) a page that is an earlier build of the next keeps only its title and a pointer to the page that completes it, each slide's title comes first in bold, and bullet glyphs become list items. Lines set in a monospaced font become fenced code blocks, labelled sql, java or python when plainly one. Every page keeps its `## Page N` heading, so links to a page still land. Pictures are kept as PNG or JPG, which every browser and image reader shows: a PNG or JPG byte for byte (a PDF's JPEG as the PDF stores it), and an animated GIF too, since as a PNG it would lose all but its first frame; anything else (JPEG 2000, a GIF of one frame, TIFF, BMP, WebP) as a PNG of the same pixels, never as JPG. Once added, a reference keeps one copy of each picture (copies with the same bytes become one file that every link points at, so it is described once) and none oversized: a picture over 1600 pixels on its longest side is shrunk to that, and a PNG of 300 KB or more that is an opaque photograph becomes a JPG when that at least halves it, while diagrams, screenshots and transparent pictures stay PNG. `course refs convert-figures <id>` (with `--dry-run` to see what it would save), or `course refs check --fix` in a shared library's checkout, does all of this to an older reference's pictures in place; each figure keeps its id and description (where copies were described differently, one description is kept, any but "decorative" first, and the others are reported), and `check` reports any picture that is not PNG, JPG or an animated GIF. A page the converter still gets wrong (a table, an equation, a handwritten page) can be replaced with a transcription made by looking at it, `course refs fix <id> <file> --page N <text>`: it is labelled `transcribed` in search results and kept when the file is added again, and links put around its words with `link-text` are put back.

Pictures are indexed as figures: each is findable at once by the slide, page or heading it was on and the text around it, and by a description once someone has looked at it and written one. A search result from a PDF also says which page of the original to look at; a slide deck or Word file gets the same from a PDF of it, which is made automatically where LibreOffice is installed or can be exported by hand and added beside it under the same name. Looking at a PDF page in Claude Code needs `poppler-utils` installed; the saved pictures need nothing.

### Shared libraries

A team can publish references it has curated, so everyone searches the same set under the same ids. A shared library is a git repo laid out like the library above, with a `library.yaml` at its root naming it. For now each person points `COURSE_SHARED_REFS` at a checkout of it; later it is to be served through a connector, a server that indexes the same files. `course refs` searches every shared library it finds together with your own, and every result says which library it came from. Shared references are read-only: `course refs copy` makes your own copy to change, which hides the shared one until you remove it.

To set one up, make an empty repo, check it out, and run `course refs new-library --title "..."` in it. That writes `library.yaml` and a homepage, plus a plugin manifest that only matters if the library is installed as a plugin.

To publish a reference, add it to your own library, then in the checkout run `course refs share <id>`. It copies the reference in, filed under the folder for its kind (`courses/`, `books/`, `articles/`, `webpages/`, `videos/`, `audio/`, `other/`) so each kind is scanned apart; a reference that is part of another one shared there (`--part-of`, such as a paper the course uses) goes inside that one's folder instead (`courses/<course>/articles/<id>/`), and sharing the whole again keeps its parts. A book stands by itself (`books/<id>/`), once, and every course that uses it links that one: a book cannot be part of a course, one the library already holds is not added again, and `course refs check` reports a book held twice or inside a course. Sharing a course brings its own parts and the books of your library it links. A course holds a copy of every paper it uses, rather than linking one another course holds, and `course refs check` reports a course that links a paper it does not hold. Two copies of one work, recognised by their `doi`, `isbn` or origin, are listed with each other under `copies`, and a search gives the work once, naming the other copies under `also_in`; a second course's copy, added with `--part-of` and no `--id`, gets the course's id after its own. It refreshes the homepage; `course refs check` reports a reference filed anywhere else. Ids, and so links, do not change with the folder; commit and push as usual, and others get it when they pull. Run `course refs check` in CI to keep every reference readable and indexed. Whether something may be shared is your decision.

`COURSE_SHARED_REFS` lists the shared libraries' folders, separated like `PATH`; set to nothing, it turns them off. Without it, any installed Claude Code plugin that holds a `library.yaml` is used.

Every text file is labelled in its metadata as `extracted` (the source's own words) or `described` (someone's account of it, such as a summary or a description of a slide's pictures). A described file must also say what it is based on, and is left out of search until it does. The markdown files are the source of truth; `refs.db` beside them is a search index that `course refs reindex` rebuilds. The library folder can be kept in git as it is: it has a `.gitignore` that leaves `refs.db` out, and a fresh clone indexes itself on its first search.

## Develop

```bash
uv run pytest
```

Not built yet: source-of-truth adapters for external systems.
