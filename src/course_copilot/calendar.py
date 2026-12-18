"""A course's term calendar, text/calendar.md: its dates in the metadata block, laid out week by week.

The metadata block gives `term`, `starts` and `ends`, and may give `meets` (the days the class meets, such as
[tue, thu]), `no_classes` (single dates or `from`/`to` spans, each with an optional `name`) and `finals`.
"""

from datetime import date, timedelta
from pathlib import Path

from course_copilot import frontmatter
from course_copilot.errors import CourseCopilotError
from course_copilot.workspace import TEXT_DIR

CALENDAR_FILE = f"{TEXT_DIR}/calendar.md"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class CalendarError(CourseCopilotError):
    """A problem with a term calendar."""


def _day(value: object, where: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise CalendarError(f"{where}: '{value}' is not a date; write it as YYYY-MM-DD") from exc


def _span(entry: object, where: str) -> tuple[date, date, str]:
    """One no-classes entry: a single `date`, or a `from` and `to`, with an optional `name`."""
    if not isinstance(entry, dict):
        raise CalendarError(f"{where}: each entry needs a `date`, or a `from` and a `to`")
    name = str(entry.get("name") or "").strip()
    if "date" in entry:
        day = _day(entry["date"], where)
        return day, day, name
    if "from" in entry and "to" in entry:
        first, last = _day(entry["from"], where), _day(entry["to"], where)
        if last < first:
            raise CalendarError(f"{where}: `to` is before `from`")
        return first, last, name
    raise CalendarError(f"{where}: each entry needs a `date`, or a `from` and a `to`")


def read_calendar(path: Path) -> dict:
    """A term calendar: its dates, checked. Raises CalendarError naming what is wrong."""
    rel = path.name
    try:
        meta, _ = frontmatter.split(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CalendarError(f"{rel}: {exc}") from exc
    for key in ("term", "starts", "ends"):
        if not meta.get(key):
            raise CalendarError(f"{rel}: the metadata block must give `{key}`")
    starts, ends = _day(meta["starts"], f"{rel}: starts"), _day(meta["ends"], f"{rel}: ends")
    if ends < starts:
        raise CalendarError(f"{rel}: `ends` is before `starts`")
    raw = meta.get("no_classes") or []
    if not isinstance(raw, list):
        raise CalendarError(f"{rel}: `no_classes` must be a list")
    no_classes = [_span(entry, f"{rel}: no_classes") for entry in raw]
    finals = _span(meta["finals"], f"{rel}: finals") if meta.get("finals") else None
    meets = meta.get("meets") or []
    if isinstance(meets, str):
        meets = [meets]
    meets = [str(day).strip().lower()[:3] for day in meets]
    if bad := [day for day in meets if day not in WEEKDAYS]:
        raise CalendarError(f"{rel}: `meets` must name days as {', '.join(WEEKDAYS)}; not {', '.join(bad)}")
    return {"term": str(meta["term"]), "title": str(meta.get("title") or meta["term"]), "starts": starts,
            "ends": ends, "no_classes": no_classes, "finals": finals, "meets": meets}


def calendar(root: Path) -> dict:
    """The course's term week by week: the dates it meets, and the meetings that fall on days without classes."""
    path = root / CALENDAR_FILE
    if not path.is_file():
        raise CalendarError(f"the course has no {CALENDAR_FILE}; write one, with the term's dates in its metadata block "
                            f"(`term`, `starts`, `ends`, and optionally `meets`, `no_classes` and `finals`)")
    cal = read_calendar(path)
    off = {}
    for first, last, name in cal["no_classes"]:
        day = first
        while day <= last:
            off.setdefault(day, name or "no classes")
            day += timedelta(days=1)
    finals = cal["finals"]
    meets = [WEEKDAYS.index(day) for day in cal["meets"]]
    weeks = []
    monday = cal["starts"] - timedelta(days=cal["starts"].weekday())
    number = 0
    while monday <= cal["ends"]:
        number += 1
        days = [monday + timedelta(days=offset) for offset in range(7)]
        in_term = [day for day in days if cal["starts"] <= day <= cal["ends"]]
        week = {"week": number, "from": in_term[0].isoformat(), "to": in_term[-1].isoformat(), "meetings": [],
                "no_classes": []}
        for day in in_term:
            if finals and finals[0] <= day <= finals[1]:
                week["finals"] = True
                continue
            if day in off:
                week["no_classes"].append({"date": day.isoformat(), "name": off[day],
                                           **({"would_meet": True} if day.weekday() in meets else {})})
            elif day.weekday() in meets:
                week["meetings"].append(day.isoformat())
        weeks.append(week)
        monday += timedelta(days=7)
    result = {"term": cal["term"], "title": cal["title"], "starts": cal["starts"].isoformat(),
              "ends": cal["ends"].isoformat(), "meets": cal["meets"], "weeks": weeks,
              "meetings": sum(len(week["meetings"]) for week in weeks)}
    if finals:
        result["finals"] = {"from": finals[0].isoformat(), "to": finals[1].isoformat()}
    if not meets:
        result["note"] = (f"{CALENDAR_FILE} does not say which days the class meets, so no meetings are listed. "
                          f"Set `meets`, such as [mon, wed].")
    return result
