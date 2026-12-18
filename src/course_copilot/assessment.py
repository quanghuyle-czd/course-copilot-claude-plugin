"""Check the form of a graded file's `assessment`, so that it can be searched and compared.

This is where the form of each field is kept: `conventions.md` says what a field means and when to leave it out,
and the messages here say how to write it. It is mechanics only. Which kinds of work a course grades is the
course's to declare (its `assessments` and `grading` details), and a field this file does not know is the course's
own, let through unless it looks like a misspelling of one it does know.

Courses (`course validate`, `course organize`) and the reference library (`course refs check`, `course refs
organize`) are checked alike. Nothing here is an error: files written before a rule existed still work.
"""

import re
from collections.abc import Collection
from datetime import date
from difflib import get_close_matches

from course_copilot.refs.outline import as_date

FIELDS = ("kind", "released", "due", "graded", "graded_on", "grader", "points", "weight", "weight_of", "extra_credit",
          "submit", "time_limit", "attempts", "unlimited_attempts", "retry_of", "score_cap")
_FLAGS = ("graded", "extra_credit", "unlimited_attempts")
_WORDS = ("graded_on", "grader", "submit")
_FILES = ("weight_of", "retry_of")

_TIME = r"(?:[01]\d|2[0-3]):[0-5]\d"
_WHEN = re.compile(rf"(?:session \d+|week \d+(?: (?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)(?: {_TIME})?)?|self-paced"
                   rf"|\d{{4}}-\d{{2}}-\d{{2}}(?: {_TIME})?)")
_TIME_LIMIT = re.compile(r"\d{2,}:[0-5]\d:[0-5]\d")

_WEIGHT = ("weight is a number, this item's own percent of the final grade (`weight: 8`); where only the share of all "
           "work of its kind is stated, leave it out, as the course's `grading` has that. Give retries, caps, attempts "
           "and extra credit in their own fields")


def declared_kinds(details: dict) -> list[str]:
    """The kinds of graded work a course's details name, in `assessments` and `grading`."""
    named = details.get("assessments")
    grading = details.get("grading")
    return list(dict.fromkeys([*(str(kind) for kind in (named if isinstance(named, list) else [])),
                               *(str(kind) for kind in (grading if isinstance(grading, dict) else {}))]))


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_percent(value: object) -> bool:
    return _is_number(value) and 0 <= value <= 100


def _is_when(value: object) -> bool:
    if isinstance(value, date):  # YAML reads a bare date as one
        return True
    if not isinstance(value, str) or not _WHEN.fullmatch(value.strip()):
        return False
    return not value.strip()[:4].isdigit() or as_date(value) is not None  # 2027-02-31 is no date


def problems(assessment: object, kinds: Collection[str] = (), files: Collection[str] = ()) -> list[str]:
    """What is wrong with the form of one file's assessment, each as a sentence saying how to write it.

    `kinds` are the kinds of work the course declares (`declared_kinds`); with none, `kind` is not checked.
    `files` are the course's text files as its outline names them, for the fields that name one.
    """
    if assessment is None:
        return []
    if not isinstance(assessment, dict):
        return ["assessment is a mapping, such as `due:` and `graded:`"]
    found: list[str] = []
    given = {key: value for key, value in assessment.items() if value is not None}

    for key in given:
        close = get_close_matches(str(key), FIELDS, n=1, cutoff=0.8) if key not in FIELDS else []
        if close:
            found.append(f"unknown field '{key}'; is it `{close[0]}`?")

    def when(name: str, value: object) -> None:
        if not _is_when(value):
            found.append(f"{name} '{value}' is not in a form that can be searched: `week 6`, `week 6 Sun`, "
                         f"`week 6 Sun 23:59`, `session 3`, `2027-01-31`, `2027-01-31 23:59` or `self-paced`")

    def by_part(name: str, value: list, key: str, check) -> None:
        for entry in value:
            if not isinstance(entry, dict) or entry.get(key) is None:
                found.append(f"each entry of {name} is a mapping with `{key}:`, and `part:` where there are several")
            else:
                check(entry[key])

    if kinds:
        kind = given.get("kind")
        if kind is None:
            # What is not graded is no kind of graded work, and extra credit may be on top of them all.
            if given.get("graded") is not False and given.get("extra_credit") is not True:
                found.append(f"kind is missing; say which of the course's graded work it is: {', '.join(kinds)}")
        else:
            for word in kind if isinstance(kind, list) else [kind]:
                if word not in kinds:
                    found.append(f"kind '{word}' is not one the course's `assessments` or `grading` names: "
                                 f"{', '.join(kinds)}")

    if "released" in given:
        if isinstance(given["released"], list):
            by_part("released", given["released"], "at", lambda value: when("released", value))
        else:
            when("released", given["released"])
    if "due" in given:
        if isinstance(given["due"], list):
            by_part("due", given["due"], "at", lambda value: when("due", value))
        else:
            found.append("due is a list, even of one: `due: [{at: week 6 Sun 23:59}]`")

    def weight(value: object) -> None:
        if not _is_percent(value) and _WEIGHT not in found:
            found.append(_WEIGHT)

    if "weight" in given:
        if isinstance(given["weight"], list):
            by_part("weight", given["weight"], "weight", weight)
        else:
            weight(given["weight"])

    for key in _FLAGS:
        if key in given and not isinstance(given[key], bool):
            found.append(f"{key} is true or false")
    for key in _WORDS:
        if key in given and not isinstance(given[key], str):
            found.append(f"{key} is a few words")
    if "points" in given and not (_is_number(given["points"]) and given["points"] >= 0):
        found.append("points is a number")
    if "score_cap" in given and not _is_percent(given["score_cap"]):
        found.append("score_cap is a number, the highest percent the work can score (`score_cap: 92`)")
    attempts = given.get("attempts")
    if attempts is not None and not (isinstance(attempts, int) and not isinstance(attempts, bool) and attempts > 0):
        found.append("attempts is a whole number; where there is no limit, write `unlimited_attempts: true` instead")
    elif attempts is not None and given.get("unlimited_attempts") is True:
        found.append("give attempts or unlimited_attempts, not both")
    limit = given.get("time_limit")
    if limit is not None and not (isinstance(limit, str) and _TIME_LIMIT.fullmatch(limit)):
        # Unquoted, YAML reads 10:00:00 as a number of seconds.
        found.append("time_limit is HH:MM:SS, in quotes (`time_limit: '02:00:00'`)")
    for key in _FILES:
        if key in given and not {str(given[key]), f"{given[key]}.md"} & set(files):
            found.append(f"{key} '{given[key]}' is not a file of the course; give its path under text/, as the "
                         f"outline names it")
    return found
