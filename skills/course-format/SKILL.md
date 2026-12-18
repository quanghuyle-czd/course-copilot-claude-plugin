---
name: course-format
description: Change how an existing course is organised, including its content types (lecture, lab, quiz, reading), the sections and required fields for each type, and its details (institution, term, first day), and save, apply or update kits of institutional documents and term calendars. Use when the format a course started with does not fit how the instructor teaches, or the user wants to reuse or update a format. To set up a new course, use the course-onboarding skill.
---

# Course format

Instructors organise courses differently, so each course declares its own format. These places hold it, all in the course repo and all meant to be edited:

- `course.yaml`: `details` gives facts about the course in the reference library's fields (`course conventions --section "Details on every course"`); `types` lists the kinds of text file, each with its `required` metadata fields, filled in once a file has content. Every course also has the types `document` (syllabus, schedule, policies), `calendar` and `credits` without declaring them. Run `course schema` for every option.
- The conventions (`course conventions`), shipped with the tool: the kinds of file (lecture, lab, assignment, quiz, exam, solution, video…) with the sections each holds. Name types after these kinds where one fits.
- `style.md`: how the instructor writes, and under "Kinds of file" only the kinds this course builds differently from the conventions, each with its sections in order.
- The outline in `index.md`: how the course is divided (by week, unit, module or day) is the units of its outline, not a setting; see the `course-outline` skill.

This skill needs a course repo: a folder with `course.yaml` at its root or above it. If there is none, set one up with the `course-onboarding` skill; do not write `course.yaml` or `style.md` by hand into a folder that is not a course.

## Changing the format

1. Ask how the instructor actually runs the course: how it is divided, what kinds of material and assessment it has, and what every piece of a given kind must contain.
2. Make the change. To add a type, add it under `types` in `course.yaml` with its required fields, named after a kind in the conventions where one fits; if it is none of them, or this course builds it differently, give its sections under "Kinds of file" in `style.md`. To change how a type is laid out, edit or add its entry there; existing files are not rewritten, so offer to update them. To change how the course is divided, change the outline's units with `course organize`.
3. Run `course validate`. Content that no longer fits the new format is reported: errors, such as a type that no longer exists, must be fixed or the format adjusted; warnings, such as a newly required field still blank, can wait until the content is drafted.

## Kits

Kits hold what a course is taught within: an institution's required documents and policies, a department's style, term calendars, or a whole format someone saved. `course kit list` shows those on this machine.

- `course kit apply <name>` lays one over this course, keeping files the course already has unless given `--replace`. Its documents go under "Course-wide" in the outline, and a term's calendar becomes `text/calendar.md` (`--term <term>`). Do not write an institution's policies or dates from memory: if no kit has them, leave them as gaps for the user to supply.
- `course kit save <name> --title "..."` saves this course's format as a kit: `course.yaml`, `AGENTS.md`, `style.md` and the text files of type `document`, never the content; `--include` picks other files.
- `course kit status` shows which files from kits the course or the kit has changed since. `course kit update` takes the kit's changes where the course made none, and lists files changed on both sides under `to_merge`, each with the kit's version at `kit_file`, to merge with the user.
