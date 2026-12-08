"""Skills: a folder with a SKILL.md (instructions) plus optional reference files.

    skills/refund-policy/
        SKILL.md              front matter (name, description) + the instructions
        references/matrix.md  files the instructions point to

The model only sees each skill's name and description. It loads the full text on demand.
Skills are plain text: nothing in a skill folder is ever executed.
"""

import hashlib
import logging
import os
import re
import textwrap
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from agentforge.errors import SkillError

log = logging.getLogger("agentforge")

SKILL_FILE = "SKILL.md"
MAX_SKILL_MD_BYTES = 100_000
MAX_FILE_BYTES = 256 * 1024
MAX_FILES = 500
MAX_DESCRIPTION = 1024
_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


# ---- SKILL.md parsing (a small, dependency-free subset of YAML front matter) ----------------


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value.split(" #")[0].rstrip()  # plain scalar: ` # comment` is a comment


def _parse_front_matter(lines: list[str]) -> dict[str, str]:
    """`key: value`, quoted values, plain multi-line values, and `>` / `|` block scalars.
    Nested structures are kept as raw text. Everything is a string."""
    meta: dict[str, str] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0] in " \t":
            raise SkillError(f"unexpected indentation in the front matter: {line.strip()!r}")
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not key:
            raise SkillError(f"front matter line is not 'key: value': {line.strip()!r}")
        if key in meta:
            raise SkillError(f"front matter key {key!r} appears twice")
        block: list[str] = []
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][0] in " \t"):
            block.append(lines[j])
            j += 1
        has_block = any(b.strip() for b in block)
        if value in (">", "|", ">-", "|-"):
            body = textwrap.dedent("\n".join(block)).strip("\n")
            meta[key] = " ".join(body.split()) if value.startswith(">") else body
        elif value == "" and has_block:
            meta[key] = textwrap.dedent("\n".join(block)).strip()
        elif has_block:  # plain scalar continued on indented lines
            meta[key] = " ".join([_unquote(value)] + [b.strip() for b in block if b.strip()])
        else:
            meta[key] = _unquote(value)
        i = j
    return meta


def parse_skill_md(text: str) -> tuple[dict[str, str], str]:
    """Split SKILL.md into (front matter, body)."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillError(f"{SKILL_FILE} must start with a '---' front matter block")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise SkillError(f"the front matter in {SKILL_FILE} is not closed with '---'")
    return _parse_front_matter(lines[1:end]), "\n".join(lines[end + 1 :]).strip()


# ---- files ---------------------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_files(root: Path) -> Iterator[tuple[str, Path]]:
    """(posix relative path, path) for every regular file, sorted. Hidden files/folders,
    __pycache__ and symlinks are skipped."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not d.startswith(".") and d != "__pycache__" and not Path(dirpath, d).is_symlink()
        )
        for name in sorted(filenames):
            path = Path(dirpath, name)
            if name.startswith(".") or path.is_symlink():
                continue
            yield path.relative_to(root).as_posix(), path


def _format_size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


@dataclass(frozen=True)
class SkillFile:
    path: str  # posix, relative to the skill folder
    size: int


@dataclass(frozen=True)
class SkillContent:
    name: str
    body: str
    sha256: str  # of the SKILL.md bytes read from disk
    size: int
    version: str | None
    files: list[SkillFile]  # other files in the skill (not SKILL.md)


@dataclass(frozen=True)
class SkillFileContent:
    path: str
    text: str
    sha256: str
    size: int


@dataclass
class Skill:
    name: str
    description: str
    root: Path
    digest: str  # SHA-256 over every file in the folder, taken when the skill was loaded
    metadata: dict[str, str] = field(default_factory=dict)  # other front matter keys

    @property
    def version(self) -> str | None:
        return self.metadata.get("version")

    @classmethod
    def from_dir(cls, path: str | os.PathLike[str]) -> "Skill":
        given = Path(path).expanduser()
        root = given.resolve()
        folder = given.name or root.name
        md = next((p for p in root.iterdir() if p.name == SKILL_FILE and p.is_file()), None)
        if md is None:
            wrong = [p.name for p in root.iterdir() if p.is_file() and p.name.lower() == SKILL_FILE.lower()]
            hint = f" (found {wrong[0]!r}: the file must be named exactly {SKILL_FILE})" if wrong else ""
            raise SkillError(f"{root}: no {SKILL_FILE}{hint}")
        try:
            name, description, meta = cls._read_header(md, folder)
        except SkillError as exc:
            raise SkillError(f"{md}: {exc}") from None

        files = list(_iter_files(root))
        if len(files) > MAX_FILES:
            raise SkillError(f"{root}: {len(files)} files; a skill may hold at most {MAX_FILES}")
        h = hashlib.sha256()
        for rel, p in files:
            h.update(rel.encode("utf-8") + b"\0" + bytes.fromhex(_sha256_file(p)))
        return cls(name=name, description=description, root=root, digest=h.hexdigest(), metadata=meta)

    @staticmethod
    def _read_header(md: Path, folder: str) -> tuple[str, str, dict[str, str]]:
        if md.stat().st_size > MAX_SKILL_MD_BYTES:
            raise SkillError(
                f"{SKILL_FILE} is larger than {MAX_SKILL_MD_BYTES} bytes; move detail into reference files"
            )
        try:
            meta, _ = parse_skill_md(md.read_bytes().decode("utf-8"))
        except UnicodeDecodeError:
            raise SkillError(f"{SKILL_FILE} is not valid UTF-8") from None
        name, description = meta.get("name", ""), meta.get("description", "")
        if not name:
            raise SkillError("front matter needs a 'name'")
        if not _NAME.match(name) or len(name) > 64:
            raise SkillError(f"name {name!r} must be lowercase letters, digits and single hyphens (max 64)")
        if name != folder:
            raise SkillError(f"name {name!r} must match the folder name {folder!r}")
        if not description:
            raise SkillError(
                "front matter needs a 'description' (it is how the model decides to use the skill)"
            )
        if len(description) > MAX_DESCRIPTION:
            raise SkillError(f"description is {len(description)} characters; the limit is {MAX_DESCRIPTION}")
        return name, description, {k: v for k, v in meta.items() if k not in ("name", "description")}

    # ---- reading (always from disk; normalize text newlines before serving) ----------------------

    def files(self) -> list[SkillFile]:
        return [SkillFile(rel, p.stat().st_size) for rel, p in _iter_files(self.root) if rel != SKILL_FILE]

    def load(self) -> SkillContent:
        md = self.root / SKILL_FILE
        try:
            raw = md.read_bytes()
            if len(raw) > MAX_SKILL_MD_BYTES:
                raise SkillError(f"{SKILL_FILE} is too large")
            served = _normalize_newlines(raw.decode("utf-8"))
            meta, body = parse_skill_md(served)
        except (OSError, UnicodeDecodeError) as exc:
            raise SkillError(f"skill {self.name!r} can no longer be read ({type(exc).__name__})") from None
        if meta.get("name") != self.name:
            raise SkillError(
                f"skill {self.name!r} was changed on disk and no longer matches; restart the agent"
            )
        served_bytes = served.encode("utf-8")
        return SkillContent(
            name=self.name,
            body=body,
            sha256=hashlib.sha256(raw).hexdigest(),
            size=len(served_bytes),
            version=meta.get("version"),
            files=self.files(),
        )

    def read_file(self, path: str, *, max_bytes: int = MAX_FILE_BYTES) -> SkillFileContent:
        """Read one text file of this skill. Refuses anything outside the skill folder, hidden
        files, directories, binary files and files over `max_bytes`. Errors never reveal the
        host's absolute paths."""
        rel = path.replace("\\", "/").strip()
        pure = PurePosixPath(rel)
        if not rel:
            raise SkillError("path is empty")
        if pure.is_absolute() or ".." in pure.parts or (len(rel) > 1 and rel[1] == ":"):
            raise SkillError("path must be relative to the skill folder and must not contain '..'")
        if any(part.startswith(".") for part in pure.parts):
            raise SkillError("hidden files are not readable")
        root = self.root.resolve()
        full = (root / rel).resolve()
        if not full.is_relative_to(root):
            raise SkillError("path leaves the skill folder")
        if not full.is_file():
            available = ", ".join(f.path for f in self.files()[:20]) or "none"
            raise SkillError(f"no file {rel!r} in skill {self.name!r}. Files: {available}")
        size = full.stat().st_size
        if size > max_bytes:
            raise SkillError(f"{rel!r} is {size} bytes; the limit is {max_bytes}")
        raw = full.read_bytes()
        try:
            text = _normalize_newlines(raw.decode("utf-8"))
        except UnicodeDecodeError:
            raise SkillError(f"{rel!r} is not a UTF-8 text file") from None
        served = text.encode("utf-8")
        return SkillFileContent(
            path=full.relative_to(root).as_posix(),
            text=text,
            sha256=hashlib.sha256(raw).hexdigest(),
            size=len(served),
        )


def render_loaded(content: SkillContent) -> str:
    """The text the model receives when it loads a skill."""
    head = f"# Skill: {content.name}" + (f" (version {content.version})" if content.version else "")
    parts = [head, "", content.body]
    if content.files:
        parts += ["", "---", "Files in this skill (open one with read_skill_file):"]
        parts += [f"- {f.path} ({_format_size(f.size)})" for f in content.files[:100]]
        if len(content.files) > 100:
            parts.append(f"- ... and {len(content.files) - 100} more")
    return "\n".join(parts)


# ---- a collection -------------------------------------------------------------------------------


class SkillSet:
    def __init__(self, skills: Sequence[Skill] = (), *, max_file_bytes: int = MAX_FILE_BYTES) -> None:
        self.max_file_bytes = max_file_bytes
        self._skills: dict[str, Skill] = {}
        for s in skills:
            if s.name in self._skills:
                raise SkillError(f"two skills are named {s.name!r}: {self._skills[s.name].root} and {s.root}")
            self._skills[s.name] = s

    def __len__(self) -> int:
        return len(self._skills)

    def __iter__(self) -> Iterator[Skill]:
        return iter(self._skills.values())

    def __contains__(self, name: object) -> bool:
        return name in self._skills

    @property
    def names(self) -> list[str]:
        return list(self._skills)

    def get(self, name: str) -> Skill:
        try:
            return self._skills[name]
        except KeyError:
            available = ", ".join(self._skills) or "none"
            raise SkillError(f"Unknown skill {name!r}. Available skills: {available}") from None

    def catalog(self) -> str:
        """The short section added to the system prompt: names and descriptions only."""
        lines = [
            "## Skills",
            "You have skills: curated instructions for specific kinds of work. When a request matches "
            "a skill's description, call load_skill with its name BEFORE acting, then follow it. A skill "
            "may point to reference files; open them with read_skill_file. Never guess what a skill "
            "says from its name.",
            "",
            "Available skills:",
        ]
        lines += [f"- {s.name}: {' '.join(s.description.split())}" for s in self]
        return "\n".join(lines)


def _discover(path: Path) -> list[Skill]:
    path = path.expanduser()
    if not path.is_dir():
        raise SkillError(f"skills path {path} is not a folder")
    if (path / SKILL_FILE).is_file():
        return [Skill.from_dir(path)]  # the path IS one skill
    found: list[Skill] = []
    for child in sorted(p for p in path.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if (child / SKILL_FILE).is_file():
            found.append(Skill.from_dir(child))
        elif any(f.is_file() and f.name.lower() == SKILL_FILE.lower() for f in child.iterdir()):
            raise SkillError(f"{child}: the file must be named exactly {SKILL_FILE}")
    return found


def load_skills(source: Any, *, max_file_bytes: int = MAX_FILE_BYTES) -> SkillSet:
    """Build a SkillSet from a folder of skills, a single skill folder, a Skill, a SkillSet, or
    a list of any of those."""
    if source is None:
        return SkillSet(max_file_bytes=max_file_bytes)
    if isinstance(source, SkillSet):
        return source
    items = [source] if isinstance(source, (str, os.PathLike, Skill)) else list(source)
    skills: list[Skill] = []
    for item in items:
        if isinstance(item, Skill):
            skills.append(item)
        elif isinstance(item, SkillSet):
            skills.extend(item)
        else:
            skills.extend(_discover(Path(item)))
    return SkillSet(skills, max_file_bytes=max_file_bytes)
