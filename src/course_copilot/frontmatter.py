"""YAML metadata at the top of a markdown file, between two `---` lines."""

import re

import yaml

# The fast reader where it was built in; both read the same.
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?\n)?---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def split(text: str) -> tuple[dict, str]:
    """Return (metadata, body). A file without metadata gives an empty dict.

    Raises ValueError when the metadata block is not valid YAML or not a mapping.
    """
    match = _FRONTMATTER.match(text)
    if match is None:
        return {}, text
    try:
        meta = yaml.load(match.group(1) or "", Loader=_Loader)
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


def _block(meta: dict) -> str:
    return yaml.dump(meta, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False)


def update(text: str, meta: dict, body: str) -> str:
    """`text` with this metadata and body, keeping the lines, and comments, of the metadata that did not change."""
    match = _FRONTMATTER.match(text)
    if match is None or not meta:
        return join(meta, body)
    before, _ = split(text)
    parts: list[tuple[str | None, list[str]]] = []  # the lines of each key; None for comments between them
    for line in (match.group(1) or "").splitlines():
        if key := re.match(r"([^\s#'\"\[{-][^:]*):(?:\s|$)", line):
            parts.append((key.group(1), [line]))
        elif parts and not line.startswith("#"):
            parts[-1][1].append(line)
        else:
            parts.append((None, [line]))
    rows: list[str] = []
    for key, lines in parts:
        if key is None or (key in meta and key in before and meta[key] == before[key]):
            rows += lines
        elif key in meta:
            rows += _block({key: meta[key]}).splitlines()
    if new := {key: value for key, value in meta.items() if key not in before}:
        rows += _block(new).splitlines()
    block = "\n".join(rows)
    try:
        if yaml.load(block, Loader=_Loader) != meta:
            return join(meta, body)
    except yaml.YAMLError:
        return join(meta, body)
    return f"---\n{block}\n---\n\n{body.strip()}\n"
