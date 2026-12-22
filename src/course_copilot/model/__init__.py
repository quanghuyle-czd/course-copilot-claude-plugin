"""Schema for course.yaml, the settings file at the root of every course repo.

It holds no content. It names the course's own vocabulary (its content types) so the
tool can check a course against the instructor's rules, and the course's details, in the
same fields the reference library uses for the courses it holds.
"""

from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from course_copilot.ids import ID_PATTERN

# Fields that are not metadata but the file itself: its id is its path and its title its first heading, so only
# `type` is written. Given as metadata (in a file brought in, say), they are dropped rather than kept twice.
CORE_FIELDS = ("id", "title", "type")
# Types every course has, for documents about the course rather than in it: the syllabus, schedule and
# policies (`document`), the term's calendar and the credits for borrowed material. A course may declare
# them too, to give them required fields.
BUILTIN_TYPES = ("document", "calendar", "credits")

Name = Annotated[str, Field(pattern=ID_PATTERN.pattern)]


class _Strict(BaseModel):
    # Unknown keys are almost always typos; reject them instead of ignoring them.
    model_config = ConfigDict(extra="forbid")


class TypeSpec(_Strict):
    required: list[str] = Field(
        default_factory=list,
        description="Metadata fields a file of this type must fill in once it has content (not while it is a "
                    "placeholder or a stub waiting for material).",
    )


class Source(_Strict):
    """Where the course's source of truth lives. Only local files for now."""

    type: Literal["local"] = "local"


class Course(_Strict):
    schema_version: Literal[2] = 2
    title: str = Field(min_length=1)
    language: str = "en"
    source: Source = Field(default_factory=Source)
    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Facts about the course, in the reference library's fields: institution, code, term, level, "
                    "subject, format, weeks, assessments, prerequisites, instructors, grading, tools, starts. "
                    "`starts`, the first teaching day, gives each dated `when` in the outline its week.",
    )
    types: dict[Name, TypeSpec] = Field(
        description="Content types, keyed by name. document, calendar and credits exist in every course; "
                    "declare them here only to give them required fields.",
    )
    materials: list[str] = Field(
        default_factory=list,
        description="The folders and files beside the course's own folder that belong to the course, as paths from there, such "
                    "as `Week 1`; `.` is everything. New files in them are pointed out. Others are never looked through.",
    )
    custom: dict[str, Any] = Field(
        default_factory=dict, description="Anything else worth recording about the course."
    )

    @field_validator("types", mode="before")
    @classmethod
    def _empty_spec_is_fine(cls, value: Any) -> Any:
        # `quiz:` with nothing under it reads as null in YAML; treat it as "no options".
        if isinstance(value, dict):
            return {name: ({} if spec is None else spec) for name, spec in value.items()}
        return value

    @field_validator("materials")
    @classmethod
    def _beside_the_course(cls, value: list[str]) -> list[str]:
        for entry in value:
            if not entry.strip() or ".." in PurePosixPath(entry).parts or PurePosixPath(entry).is_absolute() \
                    or PureWindowsPath(entry).drive or "\\" in entry:
                raise ValueError(f"'{entry}' must be a path from the folder the course is in, with `/` between folders")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> "Course":
        if not [name for name in self.types if name not in BUILTIN_TYPES]:
            raise ValueError("`types` must declare at least one content type of the course's own")
        return self

    @property
    def item_types(self) -> list[str]:
        """Every type a file can have: the course's own, then the built-in ones it did not redeclare."""
        return [*self.types, *(name for name in BUILTIN_TYPES if name not in self.types)]

    def spec(self, type_name: str) -> TypeSpec:
        return self.types.get(type_name) or TypeSpec()
