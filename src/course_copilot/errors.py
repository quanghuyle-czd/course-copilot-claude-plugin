"""The one kind of error the tool raises on purpose.

Each area has its own subclass (ContentError, CalendarError, ConvertError, ...) so code can catch
the problems of one area. The CLI catches this base class once, for every command, and
reports the message as JSON. Anything else that escapes is a bug, and is reported as one.
"""


class CourseCopilotError(Exception):
    """A problem the user can act on. The CLI reports its message as a JSON error and exits 1."""
