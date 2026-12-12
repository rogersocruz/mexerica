"""Renomear lote: prefixo e sufixo no nome de todos os arquivos de uma
pasta (roda de ações, só com pastas), com um divisor opcional entre eles
e o nome ("2026-foto-final.jpg").

Renomeia no lugar ou, se pedido, cria cópias com o nome novo e deixa os
originais. Nos dois casos nunca sobrescreve: se o nome novo já existe,
ganha " (2)", " (3)"...; se aparecer outro arquivo com esse nome entre o
plano e a execução, aquele arquivo fica como estava e entra nos erros. O
sufixo vai antes da extensão ("a.tar.gz" -> "a-final.tar.gz"). Arquivos
ocultos (".algo") ficam de fora; as pastas não são renomeadas. Puro
Python, sem GTK, para dar para testar.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from ..i18n import _
from . import formats as F

Pair = tuple[Path, Path]            # (nome antigo, nome novo)

# proibidos num nome de arquivo (no Windows, também \ : * ? " < > |)
_BAD = set('/\0') | (set('\\:*?"<>|') if sys.platform == "win32" else set())
_FOLD = sys.platform in ("win32", "darwin")    # sistemas sem caixa no nome


def _key(name: str) -> str:
    return name.casefold() if _FOLD else name


def check_part(text: str) -> str | None:
    """Erro (já traduzido) se o prefixo/sufixo não cabe num nome."""
    bad = sorted({c for c in text if c in _BAD or ord(c) < 32})
    if not bad:
        return None
    shown = " ".join(c for c in bad if ord(c) >= 32)
    return _("Um nome de arquivo não pode ter: {chars}").format(
        chars=shown or _("caracteres de controle"))


def split_name(name: str) -> tuple[str, str]:
    """('foto', '.JPG'): o nome e a extensão como está no disco."""
    path = Path(name)
    base = F.stem(path) if F.full_ext(path) else name
    if not base:                    # ".jpg": sem nome, tudo é a extensão
        base = name
    return base, name[len(base):]


def affixes(prefix: str, suffix: str, divider: str = "") -> tuple[str, str]:
    """O que entra antes e depois do nome, já com o divisor (só do lado
    que tem texto): ('2026-', '-final')."""
    return (f"{prefix}{divider}" if prefix else "",
            f"{divider}{suffix}" if suffix else "")


def new_name(name: str, prefix: str, suffix: str, divider: str = "") -> str:
    """'foto.jpg' -> prefixo + divisor + 'foto' + divisor + sufixo + '.jpg'."""
    base, tail = split_name(name)
    pre, post = affixes(prefix, suffix, divider)
    return f"{pre}{base}{post}{tail}"


def files_in(folder: Path, subfolders: bool = False) -> list[Path]:
    """Os arquivos visíveis da pasta (e das subpastas, se pedido), em
    ordem de nome. Pastas e links para pastas ficam de fora."""
    out = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted((d for d in dirs if not d.startswith(".")),
                         key=str.casefold) \
            if subfolders else []
        for n in sorted(names, key=str.casefold):
            p = Path(root, n)
            if not n.startswith(".") and p.is_file():
                out.append(p)
    return out


def plan(folders: list[Path], prefix: str, suffix: str,
         subfolders: bool = False, divider: str = "",
         copy: bool = False, skip=frozenset()) -> list[Pair]:
    """O que vira o quê. Nomes repetidos (com outro arquivo, uma pasta ou
    outro nome novo) ganham " (2)", " (3)"... Com `copy`, os originais
    ficam e também ocupam o nome. Os arquivos em `skip` (desmarcados na
    janela) ficam como estão e continuam ocupando o nome."""
    if not prefix and not suffix:
        return []
    for part in (prefix, suffix, divider):
        err = check_part(part)
        if err:
            raise ValueError(err)
    by_dir: dict[Path, list[Path]] = {}
    seen: set[Path] = set()
    for folder in folders:
        for f in files_in(Path(folder), subfolders):
            if f not in seen and f not in skip:
                seen.add(f)
                by_dir.setdefault(f.parent, []).append(f)
    out: list[Pair] = []
    for parent, srcs in by_dir.items():
        moving = set() if copy else {_key(s.name) for s in srcs}
        # nomes que continuam ocupados: tudo o que não vai ser renomeado
        taken = {_key(n) for n in os.listdir(parent)} - moving
        for src in srcs:
            name = new_name(src.name, prefix, suffix, divider)
            if _key(name) in taken:
                name = _numbered(name, taken)
            taken.add(_key(name))
            out.append((src, parent / name))
    return out


def _numbered(name: str, taken: set[str]) -> str:
    base, tail = split_name(name)
    n = 2
    while _key(cand := f"{base} ({n}){tail}") in taken:
        n += 1
    return cand


def apply(pairs: list[Pair]) -> tuple[list[Pair], list[tuple[Path, str]]]:
    """Renomeia. Devolve o que deu certo e os erros (arquivo, motivo).

    O nome novo é sempre mais comprido que o antigo, então renomear os
    nomes mais compridos primeiro libera o lugar de quem vem depois
    ('x' -> 'ax' quando 'ax' -> 'aax' também está no plano)."""
    order = sorted(pairs, key=lambda p: len(p[0].name), reverse=True)
    return _move_all(order)


def copy(pairs: list[Pair]) -> tuple[list[Pair], list[tuple[Path, str]]]:
    """Cópias com o nome novo, os originais ficam. Copia num temporário
    oculto ao lado e só então dá o nome final (sem cópia pela metade)."""
    done: list[Pair] = []
    errors: list[tuple[Path, str]] = []
    for src, dst in pairs:
        tmp = dst.with_name(f".mexerica-{os.getpid()}-{dst.name}")
        try:
            if os.path.lexists(dst):
                raise FileExistsError(
                    _("Já existe: {name}").format(name=dst.name))
            shutil.copy2(src, tmp)
            if os.path.lexists(dst):        # surgiu enquanto copiava
                raise FileExistsError(
                    _("Já existe: {name}").format(name=dst.name))
            os.rename(tmp, dst)
            done.append((src, dst))
        except OSError as exc:
            errors.append((src, str(exc)))
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    return done, errors


def undo(done: list[Pair]) -> tuple[list[Pair], list[tuple[Path, str]]]:
    """Volta os nomes de `apply` (na ordem inversa). Devolve os pares
    (novo, antigo) que voltaram e os erros."""
    return _move_all([(new, old) for old, new in reversed(done)])


def _move_all(pairs: list[Pair]) -> tuple[list[Pair], list[tuple[Path, str]]]:
    done: list[Pair] = []
    errors: list[tuple[Path, str]] = []
    for src, dst in pairs:
        try:
            if os.path.lexists(dst):
                raise FileExistsError(
                    _("Já existe: {name}").format(name=dst.name))
            os.rename(src, dst)
            done.append((src, dst))
        except OSError as exc:
            errors.append((src, str(exc)))
    return done, errors


__all__ = ["check_part", "split_name", "affixes", "new_name", "files_in",
           "plan", "apply", "copy", "undo"]
