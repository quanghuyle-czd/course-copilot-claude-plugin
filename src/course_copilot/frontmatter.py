"""YAML metadata at the top of a markdown file, between two `---` lines."""

import re

import yaml

_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?\n)?---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def split(text: str) -> tuple[dict, str]:
    """Return (metadata, body). A file without metadata gives an empty dict.

    Raises ValueError when the metadata block is not valid YAML or not a mapping.
    """
    match = _FRONTMATTER.match(text)
    if match is None:
        return {}, text
    try:
        meta = yaml.safe_load(match.group(1) or "")
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid metadata block: {exc}") from exc
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise ValueError("the metadata block must be a set of `key: value` lines")
    return meta, text[match.end():]


class _Dumper(yaml.SafeDumper):
    pass


# An unfilled field reads better as `duration:` than as `duration: null`.
_Dumper.add_representer(type(None), lambda dumper, _: dumper.represent_scalar("tag:yaml.org,2002:null", ""))


def read_stdin() -> str:
    """Everything on standard input, as UTF-8. Windows would otherwise decode it in the console's code page."""
    import sys

    stream = getattr(sys.stdin, "buffer", None)
    return stream.read().decode("utf-8-sig", errors="replace") if stream is not None else sys.stdin.read()


def join(meta: dict, body: str) -> str:
    """Render metadata and body back into one markdown file. No metadata, no block."""
    if not meta:
        return f"{body.strip()}\n"
    block = yaml.dump(meta, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False)
    return f"---\n{block}---\n\n{body.strip()}\n"
