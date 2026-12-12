"""Renomear lote…: [prefixo] nome do arquivo [sufixo].extensão em todos os
arquivos de uma ou mais pastas, com divisor opcional ("-" por padrão),
cópias no lugar de renomear e as subpastas, se pedido. A lista mostra
como cada arquivo vai ficar, com o nome em negrito, e uma caixa por
arquivo: todas marcadas; desmarcado, o arquivo fica como está. Renomeia no lugar
(engine/rename.py); a notificação oferece Desfazer."""
from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ..engine import rename as R  # noqa: E402
from ..engine.ops import Op  # noqa: E402
from ..i18n import _, plural  # noqa: E402
from .base import EditorWindow  # noqa: E402

DIVIDER = "-"
LIST_MAX = 1000         # caixas na lista; o resto (sempre incluído)
                        # vira "e mais N"


def _esc(text: str) -> str:
    return GLib.markup_escape_text(text, -1)


class RenameWindow(EditorWindow):
    def __init__(self, app, op: Op, folders: list[Path]):
        super().__init__(app, op, "Renomear lote", 620, 520,
                         primary="Renomear")
        self.folders = [p for p in folders if p.is_dir()]
        self.pairs: list[tuple[Path, Path]] = []
        self.rows: dict[Path, tuple] = {}   # arquivo -> (caixa, rótulo, pasta)
        self.skip: set[Path] = set()        # desmarcados: não renomear
        self.total = 0
        self._rows_for: bool | None = None  # subpastas da lista atual
        self._quiet = True                  # até a janela ficar pronta

        # [prefixo] - nome do arquivo - [sufixo] .extensão
        line = Gtk.Box(spacing=6)
        self.prefix = Gtk.Entry(width_chars=10, hexpand=True,
                                placeholder_text=_("prefixo"))
        self.suffix = Gtk.Entry(width_chars=10, hexpand=True,
                                placeholder_text=_("sufixo"))
        self.div_before = Gtk.Label()
        self.div_after = Gtk.Label()
        name = Gtk.Label()
        name.set_markup(f"<b>{_esc(_('nome do arquivo'))}</b>")
        ext = Gtk.Label(label="." + _("extensão"))
        for w in (self.prefix, self.div_before, name, self.div_after,
                  self.suffix, ext):
            line.append(w)
        for entry in (self.prefix, self.suffix):
            entry.connect("changed", lambda *_: self._changed())
            entry.connect("activate", lambda *_: self.save())
        self.body.append(line)

        self.copy = Gtk.CheckButton(
            label=_("Manter os arquivos originais e criar cópias "
                    "renomeadas"))
        self.subfolders = Gtk.CheckButton(label=_("Renomear subpastas"))
        self.subfolders.set_tooltip_text(_(
            "Inclui os arquivos das subpastas. As pastas continuam com o "
            "mesmo nome."))
        self.subfolders.set_sensitive(any(
            d.is_dir() and not d.name.startswith(".")
            for f in self.folders for d in f.iterdir()))

        div_row = Gtk.Box(spacing=8)
        self.use_div = Gtk.CheckButton(label=_("Divisor"), active=True)
        self.use_div.set_tooltip_text(_(
            "Fica entre o prefixo e o nome e entre o nome e o sufixo."))
        self.divider = Gtk.Entry(text=DIVIDER, width_chars=3,
                                 max_width_chars=3, max_length=5,
                                 hexpand=False, halign=Gtk.Align.START,
                                 xalign=0.5)
        self.divider.connect("activate", lambda *_: self.save())
        div_row.append(self.use_div)
        div_row.append(self.divider)

        for w in (self.copy, self.subfolders, div_row):
            self.body.append(w)
        for chk in (self.copy, self.subfolders, self.use_div):
            chk.connect("toggled", lambda *_: self._changed())
        self.divider.connect("changed", lambda *_: self._changed())

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                            margin_top=8, margin_bottom=8, margin_start=10,
                            margin_end=10)
        scroll = Gtk.ScrolledWindow(child=self.list, vexpand=True,
                                    min_content_height=180)
        scroll.add_css_class("mx-frame")
        self.body.append(scroll)

        self._quiet = False
        self._changed()
        self.prefix.grab_focus()

    # -- leitura dos campos --------------------------------------------------
    def _div(self) -> str:
        return self.divider.get_text() if self.use_div.get_active() else ""

    def _changed(self) -> None:
        if self._quiet:
            return
        prefix, suffix = self.prefix.get_text(), self.suffix.get_text()
        div = self._div()
        self.divider.set_sensitive(self.use_div.get_active())
        self.div_before.set_text(div if prefix else "")
        self.div_after.set_text(div if suffix else "")
        copy = self.copy.get_active()
        self.save_btn.set_label(_("Criar cópias") if copy
                                else _("Renomear"))
        subs = self.subfolders.get_active()
        if subs != self._rows_for:
            self._build_rows(subs)
        try:
            self.pairs = R.plan(self.folders, prefix, suffix, subs, div,
                                copy=copy, skip=self.skip)
        except (ValueError, OSError) as exc:
            self.pairs = []
            self.save_btn.set_sensitive(False)
            self.say(str(exc), error=True)
            return
        self.save_btn.set_sensitive(bool(self.pairs))
        self._show_names(dict(self.pairs),
                         len(R.affixes(prefix, suffix, div)[0]))
        chosen = self.total - len(self.skip)
        if self.pairs:
            self.say(plural(len(self.pairs), "1 arquivo vai ser renomeado",
                            "{n} arquivos vão ser renomeados") if not copy
                     else plural(len(self.pairs), "1 cópia vai ser criada",
                                 "{n} cópias vão ser criadas"))
        elif not self.total:
            self.say(_("Nenhum arquivo na pasta"))
        elif not chosen:
            self.say(_("Nenhum arquivo selecionado"))
        else:                           # sem prefixo nem sufixo ainda
            self.say(plural(chosen, "1 arquivo selecionado",
                            "{n} arquivos selecionados"))

    # -- lista ---------------------------------------------------------------
    def _build_rows(self, subs: bool) -> None:
        """Uma caixa por arquivo, marcada (menos as já desmarcadas).
        Refeita só quando muda o conjunto de arquivos (subpastas), para
        não perder a rolagem."""
        while (child := self.list.get_first_child()) is not None:
            self.list.remove(child)
        files = [f for folder in self.folders
                 for f in R.files_in(folder, subs)]
        self.total = len(files)
        self.skip &= set(files)        # quem foi desmarcado continua assim
        self.rows = {}
        self._rows_for = subs
        show_path = subs or len(self.folders) > 1
        roots = [f.parent for f in self.folders]
        for path in files[:LIST_MAX]:
            where = ""
            if show_path:
                root = next((r for r in roots if path.is_relative_to(r)),
                            path.parent)
                where = f"{path.parent.relative_to(root).as_posix()}/"
            lbl = Gtk.Label(xalign=0)
            chk = Gtk.CheckButton(active=path not in self.skip, child=lbl)
            chk.set_tooltip_text(_("Desmarque para não renomear este "
                                   "arquivo"))
            chk.connect("toggled", self._toggled, path)
            self.list.append(chk)
            self.rows[path] = (chk, lbl, where)
        rest = len(files) - LIST_MAX
        if rest > 0:
            more = Gtk.Label(label=plural(rest, "e mais 1", "e mais {n}"),
                             xalign=0)
            more.add_css_class("mx-dim")
            self.list.append(more)

    def _show_names(self, new_of: dict[Path, Path], start: int) -> None:
        """pasta/sub/prefixo-<b>nome</b>-sufixo.ext; desmarcado, o nome
        de agora, apagado."""
        for path, (chk, lbl, where) in self.rows.items():
            size = len(R.split_name(path.name)[0])
            new = new_of.get(path)
            name, at = (new.name, start) if new else (path.name, 0)
            end = at + size
            lbl.set_markup(f"<span alpha='60%'>{_esc(where)}</span>"
                           f"{_esc(name[:at])}<b>{_esc(name[at:end])}</b>"
                           f"{_esc(name[end:])}")
            lbl.set_opacity(1.0 if chk.get_active() else 0.5)

    def _toggled(self, chk, path: Path) -> None:
        if chk.get_active():
            self.skip.discard(path)
        else:
            self.skip.add(path)
        self._changed()

    def reset(self) -> None:
        self._quiet = True
        self.prefix.set_text("")
        self.suffix.set_text("")
        self.copy.set_active(False)
        self.subfolders.set_active(False)
        self.use_div.set_active(True)
        self.divider.set_text(DIVIDER)
        for chk, _lbl, _where in self.rows.values():
            chk.set_active(True)
        self.skip.clear()
        self._quiet = False
        self._changed()

    def save(self) -> None:
        """Não passa pelo runner (que só cria arquivos novos): o app
        renomeia (ou copia) numa thread e avisa."""
        if not self.save_btn.get_sensitive() or not self.pairs:
            return
        pairs, copy = self.pairs, self.copy.get_active()
        self.close()
        self.app.rename_files(self.op, self.folders, pairs, copy=copy)
