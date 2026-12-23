"""Comprueba los enlaces internos de la documentación Markdown.

Para cada enlace relativo de los ``*.md`` del repositorio (los que sigue git), comprueba que el
fichero existe y, si lleva ``#ancla``, que el documento tiene ese título (con las mismas reglas
que GitHub para generar las anclas). Los enlaces externos (``http…``, ``mailto:``) no se
comprueban: dependen de la red.

Uso: ``python tools/comprobar_enlaces.py [fichero.md …]`` (sin argumentos, todos).
"""

from __future__ import annotations

import re
import subprocess
import sys
import unicodedata
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
# [texto](destino "título") o ![alt](destino); el destino puede ir entre <>.
LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REFERENCE = re.compile(r"^\s*\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+.*)?$")
INLINE_CODE = re.compile(r"`[^`]*`")
EXTERNAL = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def slug(title: str) -> str:
    """Ancla de un título como la genera GitHub."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", title)  # enlaces: su texto
    text = re.sub(r"<[^>]+>", "", text).replace("`", "").lower()
    keep = []
    for char in text:
        category = unicodedata.category(char)
        if char in " -_" or category[0] in "LN" or category == "Mn":
            keep.append(char)
    return "".join(keep).replace(" ", "-")


def _lines(text: str) -> list[tuple[int, str]]:
    """Líneas fuera de los bloques de código, con su número."""
    out = []
    fenced = False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            out.append((number, line))
    return out


@cache
def anchors(path: Path) -> frozenset[str]:
    seen: dict[str, int] = {}
    found = set()
    for _, line in _lines(path.read_text(encoding="utf-8")):
        if match := HEADING.match(line):
            base = slug(match.group(2))
            count = seen.get(base, 0)
            seen[base] = count + 1
            found.add(base if count == 0 else f"{base}-{count}")
    return frozenset(found)


def check(path: Path) -> list[str]:
    errors = []
    for number, line in _lines(path.read_text(encoding="utf-8")):
        code_free = INLINE_CODE.sub("", line)
        targets = [m.group(1) for m in LINK.finditer(code_free)]
        if ref := REFERENCE.match(code_free):
            targets.append(ref.group(1))
        for target in targets:
            if EXTERNAL.match(target):
                continue
            file_part, _, anchor = target.partition("#")
            dest = (path.parent / file_part).resolve() if file_part else path
            where = f"{path.relative_to(ROOT)}:{number}"
            if not dest.exists():
                errors.append(f"{where}: no existe {file_part}")
            elif anchor and dest.suffix == ".md" and anchor.lower() not in anchors(dest):
                errors.append(f"{where}: {dest.relative_to(ROOT)} no tiene el título #{anchor}")
    return errors


def tracked_markdown() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "*.md"],  # noqa: S607 (git del PATH)
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [ROOT / name for name in result.stdout.decode().split("\0") if name]


def main(argv: list[str]) -> int:
    files = [Path(a).resolve() for a in argv] or tracked_markdown()
    errors = [e for f in files if f.suffix == ".md" and f.exists() for e in check(f)]
    for error in errors:
        sys.stderr.write(error + "\n")
    if errors:
        sys.stderr.write(f"{len(errors)} enlaces rotos\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
