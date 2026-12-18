---
name: course-outline
description: Plan or restructure a course's content, such as its units, weeks, lectures, labs or assignments. Use when the user wants to outline a course, add, move, regroup or reorder parts of it, say when each part happens or what it teaches, set learning objectives, or bring a few existing files into the course, before the content itself is written.
---

# Course outline

A course's structure is the outline under `## Contents` in its `index.md`: units in order, one line per file in `text/`, files that go with one (a solution under its assignment) beneath it, and tags for when, optional, track and topics. This skill creates files as stubs and arranges them; it does not write their content (`draft-content` does). It needs a course repo; outside one, offer `course-onboarding` instead.

The commands below describe their input and output in `--help`; this skill says how to decide.

## Planning an outline

1. Run `course outline --meta` and read `context.md`. If audience, prerequisites or how the course is taught are blank, ask and fill them in first: every later decision depends on them.
2. Use the types `course.yaml` declares, never assumed lectures and labs. If they do not fit how this instructor teaches, change them first with `course-format`.
3. Agree the course-level outcome with the user: what a learner can do at the end that they could not before.
4. Look at how comparable courses sequence the topic (the library's `find_topic`, and `get_course` with `outline`; see `find-references`) for ideas on scope and order, not as a template.
5. Propose the outline in this course's own vocabulary and revise it with the user before creating anything. Include the planning fields each type requires, such as `objectives`, phrased as observable actions ("compare", "configure"), not "understand"; never invent what the user has not decided.
6. Create it in one call with `course add --from <file>`, then use the ids the result gives, not guesses. For one addition later, `course add <type> "<title>"` with `--unit`, `--after` or `--under`.
7. Run `course validate`.

## Changing an outline

Order and grouping live only in the outline: take `course outline`, change that data, and pass it to `course organize`. Never rename files to move them, so links never break. To retitle a file, change its first heading. To remove one, check `course links <id>` first, fix what points at it, delete its file with its `raw/` and `media/` folders, and run `course homepage`.

## Bringing in a few files

Do not retype existing material. For a whole course use `course-onboarding`; for a few files or a folder, `course adopt`, in teaching order, one `--type` per call. A recorded lecture comes in through its captions with `--recording <URL>`; without captions it is a stub with its `url` and `pending`. Material only you can read comes in as markdown you write out, transcribed, with `--origin <URL>`: where it came from, never how you read it.

Then tell the user:
- which imported files lack the sections their kind has, and ask whether to reshape them;
- the `pictures` a converted deck or PDF gave, which you can look at and place;
- any `recordings` copied under `media/`, since they are large and could be hosted and linked instead;
- any `links_outside_the_course`, which stay warnings until those files are brought in or the links fixed.

Ask before using `--move`, which removes the originals.
