# {{course_title}}

This repo is one course, built with course-copilot. It is laid out like a course in the reference library, so what holds for one holds for the other.

## Layout

- `index.md`: the course homepage. The overview at the top is written by hand. Under `## Contents` is the outline: the course's units in order, each a `### ` heading, then one line per file, with the files that go with one (a solution under its assignment) indented beneath it and tags after ` · ` saying when, `optional`, `track <name>` and `topics: ...`.
- `context.md`: what this course is: who it is for, what they need first, how it is taught, its tone and conventions. Read it first.
- `style.md`: how this course is written and taught, with exemplars, and under "Kinds of file" any kind it builds differently from the conventions. Read it before writing anything new.
- The conventions, shipped with course-copilot (`course conventions`, or `--section "<heading>"` for one part): the words every course uses, including the kinds of file and the sections each holds.
- `course.yaml`: settings. Its `details` (institution, code, term, `starts` and so on, in the reference library's fields), and its types.
- `text/`: every piece of the course as one markdown file, content and course-wide documents (syllabus, schedule, policies, calendar, credits) alike.
- `raw/`: the originals text was converted from, kept for how they look.
- `media/`: pictures, recordings, code, data and other files the text links to.

## Rules

- Read `context.md`, `style.md` and `course.yaml` first, and follow the conventions where they say nothing. This course's types are whatever `course.yaml` declares; do not assume lectures and labs.
- Nothing is written twice. A file's path under `text/` (without `.md`) is its id, its first `# heading` is its title, and its place in the outline is its order. Every file in `text/` starts with a metadata block giving its `type`; other fields are welcome, but never `id` or `title`.
- Order and grouping live only in the outline. See it with `course outline`, which gives it back as data; change it by editing that data and passing it to `course organize`, which checks the whole outline before writing it. Never rename files to reorder them.
- Create files with `course add <type> "<title>" --unit "<unit>"` (or `--after <id>`, `--under <id>`), or many at once with `course add --from <file>`, so ids, metadata and placement are right. A new file is just its heading and metadata block: write it with the sections its kind has, which `course add` returns under `write_with` (from `style.md`, or else the conventions). Bring existing material in with `course adopt`; a file made that way says where it came from under `imported` in its metadata.
- Link between files with ordinary relative markdown links. Every relative link is checked, whether it leads to another file or a picture. `course links` shows what links to what, in both directions.
- To retitle a file, change its heading. Its id stays as it is: links and commands keep working.
- Every file in `text/` is part of the course, except drafts: `<id>.draft.md`, work in progress that nothing lists or links to. Write new content and revisions in a draft (`course draft start <id>` copies the file), then put it in place with `course draft accept <id>`, after showing the user `course draft diff <id>`. Accept only when the user says so. A file with nothing under its heading is a placeholder, and one whose metadata has `imported.pending` is a stub waiting for material; neither needs its required fields yet.
- Run `course validate` after changing `course.yaml`, the outline or anything under `text/`. Fix its errors at once: they mean the structure is broken. Its warnings are gaps, such as required fields still blank, links to files not yet written, or files in no unit; fill them in as the work reaches them, and do not invent content just to silence one. `course homepage` lists new files in the outline and drops ones that are gone.
- New and revised content follows `style.md`: its rules, and above all its exemplars. If it is still empty, say so and ask before inventing a style.
- Every picture and file the course uses is stored in the course itself, under `media/`; never link to anything outside the repo. A picture borrowed from the library comes in with `course refs use`, which copies it under `media/figures/` and records its source in `text/credits.md`; put the credit line it returns under the picture. Anything else pulled in from outside, such as a picture the user supplies, is copied under `media/` and credited in `text/credits.md` by hand.
- Reference material comes from the shared library (`course refs search`). Paraphrase it, never paste it. List the ids of the references a file used in its `references` metadata: that list is the record, for every type of file. Where a file has a `## Sources` heading, also cite each one there; do not add the heading to files whose kind has none.
