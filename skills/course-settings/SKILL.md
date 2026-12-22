---
name: course-settings
description: Change how an existing course is organised, including its content types (lecture, lab, quiz, reading), the sections and required fields for each type, and its details (institution, term, first day), and its term calendar. Use when the format a course started with does not fit how the instructor teaches. To set up a new course, use the start-course skill.
---

# Course format

Instructors organise courses differently, so each course declares its own format. These places hold it, all in `course-copilot/` and all meant to be edited:

- `context.md`: its metadata block gives facts about the course (institution, term, grading, `starts`) in the reference library's fields (`course conventions --section "Details on every course"`).
- `course.yaml`: `types` lists the kinds of file, each with its `required` metadata fields, filled in once a file has content. Every course also has the types `overview`, `syllabus` (policies too), `schedule`, `resource` (guides), `missing`, `calendar` and `credits` without declaring them. Run `course schema` for every option.
- The conventions (`course conventions`), shipped with the tool: the kinds of file (lecture, lab, assignment, quiz, exam, solution, video…) with the sections each holds. Name types after these kinds where one fits.
- `style.md`: how the instructor writes, and under "Kinds of file" only the kinds this course builds differently from the conventions, each with its sections in order.
- The outline in `index.md`: how the course is divided (by week, unit, module or day) is the units of its outline, not a setting; see the `plan-outline` skill.

It needs a course; where there is none, offer `start-course` instead.

## Changing the format

1. Ask how the instructor actually runs the course: how it is divided, what kinds of material and assessment it has, and what every piece of a given kind must contain.
2. Make the change. To add a type, add it under `types` in `course.yaml` with its required fields, named after a kind in the conventions where one fits; if it is none of them, or this course builds it differently, give its sections under "Kinds of file" in `style.md`. To change how a type is laid out, edit or add its entry there; existing files are not rewritten, so offer to update them. To change how the course is divided, change the outline's units with `course organize`.
3. Run `course validate`. Content that no longer fits the new format is reported: errors, such as a type that no longer exists, must be fixed or the format adjusted; warnings, such as a newly required field still blank, can wait until the content is written.

## Term calendar

`text/calendar.md` holds the term's dates in its metadata block: `term`, `starts`, `ends`, and `meets` (the days the class meets, such as `[tue, thu]`), `no_classes` (holidays and breaks, as single dates or `from`/`to` spans, each with a `name`) and `finals`. `course calendar` lays it out week by week, with the date of every meeting. Do not write an institution's dates from memory: take them from its published calendar or ask the user. It needs `term`, `starts` and `ends`; until the last day is known, do not write the file, and put the meeting days in `context.md`. `starts` is the first day of term, whether or not the class meets on it.
