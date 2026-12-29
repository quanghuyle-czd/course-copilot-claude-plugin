---
name: plan-outline
description: Plan or restructure a course's content, such as its units, weeks, lectures, labs or assignments. Use when the user wants to outline a course, add, move, regroup or reorder parts of it, say when each part happens or what it teaches, set learning objectives, or bring a few existing files into the course, before the content itself is written.
---

# Course outline

A course's structure is the outline under `## Contents` in its `index.md`: units in order, one line per entry in `text/`, files that go with one (a solution under its assignment) beneath it, and tags for when, optional, track and topics. An entry is the text of one of the user's files, or a placeholder for one not written yet. This skill makes and arranges entries; it does not write content (`draft-content` does, in the user's folders). It needs a course; where there is none, offer `start-course` instead.

The commands below describe their input and output in `--help`; this skill says how to decide.

## Planning an outline

1. Run `course outline --meta` and read `context.md`. If audience, prerequisites or how the course is taught are blank, ask and fill them in first: every later decision depends on them.
2. Use the types `course.yaml` declares, never assumed lectures and labs. If they do not fit how this instructor teaches, change them first with `course-settings`.
3. Agree the course-level outcome with the user: what a learner can do at the end that they could not before.
4. Look at how comparable courses sequence the topic (the library's `find_topic`, and `get_course` with `outline`; see `find-references`) for ideas on scope and order, not as a template.
5. Propose the outline in this course's own vocabulary and revise it with the user before creating anything. Include the planning fields each type requires, such as `objectives`, phrased as observable actions ("compare", "configure"), not "understand"; never invent what the user has not decided.
6. Create it in one call with `course add --from <file>`, then use the ids the result gives, not guesses. For one addition later, `course add <type> "<title>"` with `--unit`, `--after` or `--under`.
7. Run `course validate`.

## Changing an outline

Order and grouping live only in the outline: take `course outline`, change that data, and pass it to `course organize`. Nothing in the user's folders moves when the outline changes, and no file in `text/` is ever renamed. To retitle an entry, change its first heading; the user's file keeps its own title. To remove an entry, check `course links <id>` first, fix what points at it, delete its text file with its `media/` folder, and run `course homepage`. The user's file stays: run `course materials done` on it so it is not reported as new.

## Bringing in a few files

Do not retype existing material. The user's files are indexed where they are, not copied or moved. Files from anywhere else are copied to the course's `sources/`; if the user wants to go on editing one, or it is in a folder too large to copy, offer to link to its folder instead (below). A file that something planned was waiting for is `course adopt <file> --for <id>`. For a whole course use `start-course`; for a few files or a folder, `course adopt`, in teaching order, one `--type` per call. A recorded lecture comes in through its captions with `--recording <URL>`; without captions it is a stub with its `url` and `pending`. Material only you can read comes in as markdown you write out, transcribed, with `--origin <URL>`: where it came from, never how you read it.

To use files where they are, outside the user's folder, make a symlink to the folder that holds them in the user's folder (`ln -s "<folder>" "<name>"`; on Windows, `mklink /D` in cmd, which needs Developer Mode or an administrator), and adopt them through it: `course adopt "<name>/<file>"`. Nothing is copied but their text, and changes to them are followed. For new files there to be pointed out too, list `<name>` under `materials` in `course.yaml`. Never write a path outside the user's folder as `original`: the tool cannot follow it. Copying is the better default, and say why: a linked file is not there for someone the course is shared with, or on another computer. If the user asks to be given the choice, ask before bringing anything in.

Then tell the user:
- which files lack the sections their kind has, in case they want them reshaped;
- the `pictures` a converted deck or PDF gave, which you can look at;
- any `recordings` copied under `media/`, since they are large and could be hosted and linked instead;
- any `not_indexed`, files the tool found no text in, such as data; they stay where they are;
- any `links_outside_the_course`, which stay warnings until those files are brought in or the links fixed.

Ask before using `--move`, which removes the originals. It never removes anything from the user's own course folder.

## Keeping the index right

The user and you both change their files. The index follows by itself when a session opens and after each turn: text is made again from files that changed, and text whose file moved points at its new place. `course materials refresh` does it at once. What needs the user is said as a session opens, and by `course materials list`:

- **New** (a file in a folder listed under `materials` in `course.yaml`; when the user names another folder that belongs to the course, add it there): ask whether it belongs in the course. If so, `course adopt` it; if not, `course materials done <file>`.
- **Missing:** ask. If a new file is the same one renamed and changed, `course adopt <file> --for <id>` ties it to its entry; `copy` names a file with the old content, perhaps a backup. If it was deleted on purpose, remove its entry, or `course materials done <old place>` to keep the text without a file.
- **Changed, and its text edited too** (`text_edited`): someone wrote in the index. Show the user what differs. Put what they want to keep into their file, then `course materials refresh <file> --replace-edits`; or `course materials done <file>` to leave the text as it is.
- **Online** (the `online` list): nothing here can tell whether it changed. When the user asks, or before relying on it, read it again if you can, update its text, then `course materials done <its .link.md file>`, which notes today as the date it was read.
