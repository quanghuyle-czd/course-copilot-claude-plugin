---
name: course-outline
description: Plan or restructure a course's content, such as its units, weeks, lectures, labs or assignments. Use when the user wants to outline a course, add, move, regroup or reorder parts of it, say when each part happens or what it teaches, set learning objectives, or bring a few existing files into the course, before the content itself is written.
---

# Course outline

A course's structure is the outline under `## Contents` in its `index.md`: its units in order, each a `### ` heading, then one line per file in `text/`, with the files that go with one (a solution under its assignment) indented beneath it, and tags saying when each happens, whether it is optional, its track and its topics. It has the same form as a course's outline in the reference library. This skill creates text files as stubs and arranges them in the outline; it does not write their content.

Every course names its own types. Never assume lectures and labs: read what this course declares.

Needs a course repo (a folder with `course.yaml` at or above it; a session opened in one is told so). Outside one, stop and offer the `course-onboarding` skill rather than carrying on freehand, since nothing would check the result.

1. Run `course outline` (add `--meta` to see each file's objectives and other metadata). It returns the course's `types`, its `drafts`, the `outline` as `course organize` takes it, the files in no unit (`unplaced`), and every file in order. Read `context.md` too. If audience, prerequisites or how the course is taught are blank there, ask the user and fill them in first, because every later decision depends on them.
2. If the types do not fit how this instructor teaches, stop and use the `course-format` skill to change them before outlining.
3. Agree the course-level outcome with the user: what a learner can do at the end that they could not do before.
4. See how comparable courses structure the topic: `course refs search "<topic>" --kind course`, and `course refs outline <id>` for a course's units (see the `find-references` skill). Use them for ideas on scope and sequence, not as a template to copy.
5. Propose the outline in this course's own vocabulary and revise it with the user before creating anything.
6. Create the whole agreed outline in one call. Write it as a YAML file and pass it to `course add --from <file>` (in bash, `--from -` pipes it in instead):

   ```yaml
   units:
     - title: Week 1. Sampling          # a unit: one heading of the outline
       topics: [sampling]               # what it teaches, in short words
       items:
         - type: lecture                # a type this course declares: makes a new file
           title: Why we sample
           when: week 1 Mon             # the course's own words, or a date
           objectives:                  # any other key goes into the file's metadata block
             - explain why a sample can stand in for a population
           duration: 50
         - type: assignment
           title: Drawing samples
           when: week 1 Fri
           assessment: {due: [{at: week 2 Fri}], graded: true, points: 10}
           items:                       # files that go with it, listed under it
             - {type: document, title: Drawing samples solutions}
         - file: syllabus               # a file the course already has, by its id
   ```

   An item with `type` makes a new file: it needs a `title` (or a `source` to take it from); `id` is optional, and any other key except the outline's own (`when`, `optional`, `track`, `topics`, `items`, `assessment`) goes into its metadata. An item with `file` places a file the course has. Include the planning fields the type requires, such as `objectives`, so no file needs a second edit. Phrase objectives as observable actions ("configure", "explain", "compare"), not "understand". Units the course already has get the items appended; new units come after them. The plan is checked as a whole: if anything is wrong, nothing is created and every problem is listed.

   Each new item becomes `text/<id>.md`, a placeholder: its heading and a metadata block with its type's required fields left blank, to be written in its kind's shape; the result gives the sections under `write_with`. The result lists the `id` and `path` of everything created. Ids are made from titles; a title the course already has, such as "Assignment" in every week, is named after its unit (`week-3-assignment`), and a title with no Latin letters after its type (`lecture-1`). Use the ids from the result, not guesses.

   For a single addition later, use `course add <type> "<title>"` with `--unit "<unit title>"` (its end; made if new), `--after <id>` (right after a file) or `--under <id>` (listed under a file). Without any of them the file is listed under "Not placed", and the result says so.
7. Run `course validate`. It warns about files in no unit and outline lines for files that do not exist.

## Reordering, regrouping and tagging

Order and grouping live only in the outline; files are never renamed to move them, so links never break. To change the outline:

1. `course outline` gives it as data, under `outline`.
2. Change that data: move items between and within units, rename or add units, put a file under another with `items`, set `when`, `optional`, `track` and `topics`, give a graded file its `assessment`, or split one paged file into `parts` (`{title, page}`, by the page each starts on).
3. Pass it back: `course organize <file>` (or `-` for stdin). The whole outline is checked first, and nothing is written while any problem is left. Files left out go under "Not placed"; a file given an `assessment` has it set in its metadata (null clears it), one given none keeps what it has.

The `week` that `course outline` adds beside a `when` is derived, from "week N" or, for a date, from `details.starts` in `course.yaml`; `organize` ignores it, so leave it or drop it.

A file's title in the outline is always its own first heading: to retitle it, change its heading.

## Bringing in existing material

When the user already has material, do not retype it. For a whole course, use the `course-onboarding` skill. For a few files or a folder:

```bash
course adopt <file or folder>... --type <type> [--unit "<unit title>" | --after <id>] [--move]
```

A file becomes one text file of that type. Markdown keeps its text and any metadata it had. Slides, PDFs, Word documents, web pages and plain text are converted to markdown; the original is kept under `raw/<id>/` and named in the file's `imported` metadata, and pictures pulled out of it go under `media/<id>/`. A folder becomes a unit named after it (or its README's heading) holding what is in it and its subfolders in name order; its `README.md` or `index.md` becomes a `document` at the unit's start, and other files (pictures, data, code) are copied under `media/`. Links between the sources are rewritten to keep working. Originals are left in place unless `--move` is given; ask before using it.

A recorded lecture comes in through its captions: `course adopt <file.srt or .vtt> --type <type> --recording <URL of the video>` makes a text file holding the transcript in sections a few minutes long, each linked to that moment of the recording, with the URL under `imported.from`. In an import plan, give the URL as `imported: {from: <URL>}` on the caption file's item. With no captions, the recording becomes a stub that records where it is (`imported: {from, pending}`). If a result lists `recordings`, video or audio files from an adopted folder were copied under `media/` with everything else; tell the user, since they are large, and offer to host them elsewhere and link to them instead.

Files of mixed types, or in an order of your choosing, come in with one call as an outline whose items name a `source` file: `course add --from <plan>`, described in the `course-onboarding` skill.

Material the tool cannot convert but you can read, such as a document in a connected service, comes in as markdown you write out, with the URL it came from (never how you read it). Pipe it in as below, or in a shell without heredocs such as PowerShell, write it to a markdown file and pass that file's path in place of `-`:

```bash
course adopt - --type <type> --unit "<unit title>" --origin "<its URL>" <<'EOF'
# Title
The content, transcribed, not summarised.
EOF
```

Adopt in the order the material should be taught, give one `--type` per call, and use `course organize` afterwards for anything that landed in the wrong place. Imported material does not have the sections its kind has, so tell the user which files differ and ask whether to reshape them. A converted deck or PDF is text only: the result lists the `pictures` saved from it, which you can look at and place. If the result has `links_outside_the_course`, those links point at files that were not brought in, and `course validate` warns about them until they are fixed; bring those files in or fix the links.

To remove something, run `course links <id>` first to see what points at it, delete its file (and its `raw/` and `media/` folders), fix those links, then run `course homepage`, which drops it from the outline.
