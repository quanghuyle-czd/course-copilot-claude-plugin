# {{course_title}}

This repo is one course, built with course-copilot and laid out like a course in its reference library. Read `context.md` (what the course is and who it is for) and `style.md` (how it is written, with exemplars) before writing anything. `course.yaml` declares the course's details and its types; do not assume lectures and labs. Where these say nothing, follow the conventions (`course conventions`). Every `course` command describes itself in `--help`.

## Rules

- Each piece of the course is one markdown file in `text/`, starting with a metadata block that gives its `type`. Its path is its id, its first heading its title, and its place in the outline its order; never write `id` or `title` into the metadata.
- The outline under `## Contents` in `index.md` is the only place order and grouping live. Change it with `course outline` and `course organize`, and create files with `course add` or bring them in with `course adopt`, so ids and placement stay right. Never rename a file to reorder or retitle it.
- Write new content and revisions in a draft (`course draft start <id>`), show the user `course draft diff <id>`, and run `course draft accept <id>` only when they say so.
- Run `course validate` after changing anything. Fix its errors at once. Its warnings are gaps to fill as the work reaches them; never invent content to silence one.
- Never write an institution's dates or policies from memory, and never make up a required field the user has not decided.
- Everything the course shows is stored in it, under `media/`. Anything from outside, such as a figure from a reference, is copied there with permission and credited in `text/credits.md` with its source link.
- Reference material comes from the reference library's MCP tools. Paraphrase it, never paste it, and list the ids used in the file's `references` metadata.
- Metadata says where material came from (`url`, `original`), never how it was fetched or converted.
