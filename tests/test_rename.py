"""Prefixo/sufixo… (engine/rename.py): só pastas, renomeia no lugar, nunca
sobrescreve e dá para desfazer."""
from pathlib import Path

import pytest

from mexerica.engine import ACTIONS, BY_ID, options_for
from mexerica.engine import rename as R


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


@pytest.fixture
def folder(tmp_path) -> Path:
    d = tmp_path / "fotos"
    d.mkdir()
    for n in ("praia.jpg", "a.tar.gz", "LEIA", "Foto.JPG", ".oculto"):
        (d / n).write_text(n)
    (d / "sub").mkdir()
    (d / "sub" / "x.png").write_text("x")
    return d


def test_only_for_folders(folder):
    assert "act-rename" in [o.id for o in options_for([folder], ACTIONS)]
    assert "act-rename" not in [o.id for o in
                                options_for([folder / "praia.jpg"], ACTIONS)]
    assert "act-rename" not in [o.id for o in options_for(
        [folder, folder / "praia.jpg"], ACTIONS)]
    assert BY_ID["act-rename"].mode == "editor"


@pytest.mark.parametrize("name,new", [
    ("praia.jpg", "2025 praia final.jpg"),
    ("a.tar.gz", "2025 a final.tar.gz"),
    ("LEIA", "2025 LEIA final"),
    ("Foto.JPG", "2025 Foto final.JPG"),
])
def test_new_name_keeps_extension(name, new):
    assert R.new_name(name, "2025 ", " final") == new


def test_rename_and_undo(folder):
    pairs = R.plan([folder], "2025-", "")
    assert len(pairs) == 4                    # sem ocultos, sem a subpasta
    done, errs = R.apply(pairs)
    assert not errs and len(done) == 4
    assert names(folder) == [".oculto", "2025-Foto.JPG", "2025-LEIA",
                             "2025-a.tar.gz", "2025-praia.jpg", "sub"]
    assert names(folder / "sub") == ["x.png"]
    assert (folder / "2025-praia.jpg").read_text() == "praia.jpg"
    back, errs = R.undo(done)
    assert not errs and len(back) == 4
    assert names(folder) == sorted([".oculto", "Foto.JPG", "LEIA",
                                    "a.tar.gz", "praia.jpg", "sub"])


def test_subfolders(folder):
    pairs = R.plan([folder], "", "_v2", subfolders=True)
    R.apply(pairs)
    assert names(folder / "sub") == ["x_v2.png"]


def test_never_overwrites(tmp_path):
    (tmp_path / "foto.jpg").write_text("original")
    (tmp_path / "novo-foto.jpg").mkdir()       # já ocupado por uma pasta
    done, errs = R.apply(R.plan([tmp_path], "novo-", ""))
    assert not errs
    assert (tmp_path / "novo-foto (2).jpg").read_text() == "original"


def test_chain_of_names(tmp_path):
    """'x' vira 'ax' enquanto o 'ax' de antes vira 'aax'."""
    (tmp_path / "x").write_text("1")
    (tmp_path / "ax").write_text("2")
    done, errs = R.apply(R.plan([tmp_path], "a", ""))
    assert not errs
    assert (tmp_path / "ax").read_text() == "1"
    assert (tmp_path / "aax").read_text() == "2"
    R.undo(done)
    assert (tmp_path / "x").read_text() == "1"
    assert (tmp_path / "ax").read_text() == "2"


def test_appeared_meanwhile_is_left_alone(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    pairs = R.plan([tmp_path], "", "-b")
    (tmp_path / "a-b.txt").write_text("chegou depois")
    done, errs = R.apply(pairs)
    assert not done and len(errs) == 1
    assert (tmp_path / "a.txt").read_text() == "a"
    assert (tmp_path / "a-b.txt").read_text() == "chegou depois"


def test_rejects_bad_characters(folder):
    assert R.check_part("ok - 2025") is None
    with pytest.raises(ValueError):
        R.plan([folder], "a/b", "")
    assert R.plan([folder], "", "") == []


@pytest.mark.parametrize("pre,suf,div,new", [
    ("2026", "final", "-", "2026-praia-final.jpg"),
    ("2026", "", "-", "2026-praia.jpg"),        # divisor só do lado com texto
    ("", "final", "_", "praia_final.jpg"),
    ("2026", "final", "", "2026praiafinal.jpg"),
])
def test_divider(pre, suf, div, new):
    assert R.new_name("praia.jpg", pre, suf, div) == new


def test_split_name_keeps_case():
    assert R.split_name("Foto.JPG") == ("Foto", ".JPG")
    assert R.split_name("a.tar.gz") == ("a", ".tar.gz")
    assert R.split_name("LEIA") == ("LEIA", "")


def test_copies_keep_originals(folder):
    pairs = R.plan([folder], "copia", "", divider="-", copy=True)
    done, errs = R.copy(pairs)
    assert not errs and len(done) == 4
    assert (folder / "praia.jpg").read_text() == "praia.jpg"
    assert (folder / "copia-praia.jpg").read_text() == "praia.jpg"
    assert not [n for n in names(folder) if n.startswith(".mexerica-")]


def test_copies_never_overwrite(tmp_path):
    """Nas cópias o original continua ocupando o nome: 'x' -> 'ax' com um
    'ax' na pasta vira 'ax (2)', e o 'ax' antigo ganha a cópia 'aax'."""
    (tmp_path / "x").write_text("1")
    (tmp_path / "ax").write_text("2")
    done, errs = R.copy(R.plan([tmp_path], "a", "", copy=True))
    assert not errs
    assert names(tmp_path) == ["aax", "ax", "ax (2)", "x"]
    assert (tmp_path / "ax").read_text() == "2"
    assert (tmp_path / "ax (2)").read_text() == "1"


def test_bad_divider(folder):
    with pytest.raises(ValueError):
        R.plan([folder], "a", "", divider="/")


def test_unchecked_files_stay_and_keep_their_name(tmp_path):
    """Desmarcado na janela: fica como está e o nome continua ocupado."""
    for n in ("x", "ax", "y"):
        (tmp_path / n).write_text(n)
    pairs = R.plan([tmp_path], "a", "", skip={tmp_path / "ax"})
    assert [(o.name, n.name) for o, n in pairs] == [("x", "ax (2)"),
                                                    ("y", "ay")]
    R.apply(pairs)
    assert names(tmp_path) == ["ax", "ax (2)", "ay"]
    assert (tmp_path / "ax").read_text() == "ax"
