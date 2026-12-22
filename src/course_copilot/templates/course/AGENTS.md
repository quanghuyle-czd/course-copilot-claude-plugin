# {{course_title}}

The course is the user's own files, in the folder this one is in. This folder, made with course-copilot, is the index of them and what to know to work on them: the text of every file, the outline, and how the course is taught. Read `context.md` (what the course is and who it is for) and `style.md` (how it is written, with exemplars) before writing anything. `course.yaml` declares the course's details and its types; do not assume lectures and labs. Where these say nothing, follow the conventions (`course conventions`). Every `course` command describes itself in `--help`.

## Rules

- The user's files are the course. Find things here, then read and change the file itself: `original` in a text file's metadata links to it. If a file and its text here disagree, the file is right.
- New work is a new file in the user's folders, where they keep files like it and in the format those are in, then `course adopt <file> --for <id>` to index it.
- Their files are their only copy. Say what you will change in one and ask first, unless they have just asked for exactly that; never move, rename, tidy or delete one unasked. Write temporary files somewhere else.
- Read only what belongs to the course: what `materials` in `course.yaml` lists. The rest of the folder may hold grades and student work.
- `text/` is not for writing in: the text of a file is made again when the file changes, which happens when a session opens and after each turn (`course materials refresh` does it at once). What you may edit there is the metadata block, which is kept: `type`, objectives, `references`, `assessment` and what else the course notes. A file's path is its id, its first heading its title, and its place in the outline its order; never write `id` or `title` into the metadata.
- The outline under `## Contents` in `index.md` is the only place order and grouping live. Change it with `course outline` and `course organize`, and make entries with `course add` or `course adopt`, so ids and placement stay right. Never rename a file in `text/`.
- Run `course validate` after changing anything. Fix its errors at once. Its warnings are gaps to fill as the work reaches them; never invent content to silence one.
- Never write an institution's dates or policies from memory, and never make up a required field the user has not decided.
- `course materials list` shows files that are new, moved, gone or edited in both places. Tell the user, and ask before acting on them.
- Reference material comes from the reference library's MCP tools. Paraphrase it, never paste it, and list the ids used in the file's `references` metadata.
- Metadata says where material came from (`url`, `original`), never how it was fetched or converted.
