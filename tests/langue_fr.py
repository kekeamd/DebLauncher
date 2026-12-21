# Fichier réalisé avec une assistance IA.
"""Outils de test pour une interface en français.

Compile `po/fr.po` en `.mo` sans `msgfmt`, active la traduction française
pour `deblauncher` et cherche les mots anglais dans un texte affiché.
"""

import ast
import gettext
import os
import re
import struct
import tempfile

# Ne pas mettre ici de mots qui s'écrivent pareil en français (par exemple « version », « menu »).
MOTS_ANGLAIS = {
    "the",
    "is",
    "not",
    "cannot",
    "could",
    "failed",
    "invalid",
    "missing",
    "unable",
    "already",
    "newer",
    "older",
    "installed",
    "container",
    "package",
    "error",
    "does",
    "exist",
    "file",
    "host",
    "helper",
    "unknown",
}

PO_DEFAUT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "po",
    "fr.po",
)


def _lire_po(po_path):
    """Lit les paires msgid / msgstr, chaînes sur plusieurs lignes comprises."""
    entries = {}
    pending_id = None
    pending_str = None
    field = None

    def flush():
        nonlocal pending_id, pending_str
        if pending_id is not None and pending_str is not None:
            entries[pending_id] = pending_str
        pending_id = None
        pending_str = None

    with open(po_path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("msgid "):
                flush()
                pending_id = ast.literal_eval(line[len("msgid "):].strip())
                pending_str = None
                field = "id"
            elif line.startswith("msgstr "):
                pending_str = ast.literal_eval(line[len("msgstr "):].strip())
                field = "str"
            elif line.startswith('"'):
                value = ast.literal_eval(line)
                if field == "id":
                    pending_id += value
                elif field == "str":
                    pending_str += value
    flush()
    return entries


def compiler_po(po_path, mo_path):
    """Compile un fichier `.po` simple en `.mo` au format standard."""
    entries = _lire_po(po_path)
    entries.setdefault(
        "",
        "Content-Type: text/plain; charset=UTF-8\nLanguage: fr\n",
    )
    items = sorted(entries.items(), key=lambda item: item[0].encode("utf-8"))
    ids = [key.encode("utf-8") for key, _value in items]
    strs = [value.encode("utf-8") for _key, value in items]
    count = len(items)
    keystart = 7 * 4
    valuestart = keystart + count * 8
    offset = valuestart + count * 8
    key_offsets = []
    for data in ids:
        key_offsets.append(offset)
        offset += len(data) + 1
    value_offsets = []
    for data in strs:
        value_offsets.append(offset)
        offset += len(data) + 1
    os.makedirs(os.path.dirname(mo_path), exist_ok=True)
    with open(mo_path, "wb") as handle:
        handle.write(struct.pack("<Iiiiiii", 0x950412DE, 0, count, keystart, valuestart, 0, 0))
        for data, start in zip(ids, key_offsets):
            handle.write(struct.pack("<ii", len(data), start))
        for data, start in zip(strs, value_offsets):
            handle.write(struct.pack("<ii", len(data), start))
        for data in ids:
            handle.write(data + b"\x00")
        for data in strs:
            handle.write(data + b"\x00")
    return mo_path


class InterfaceEnFrancais:
    """Active la traduction française de DebLauncher pour un bloc de test."""

    def __init__(self, po_path=None):
        self.po_path = po_path or PO_DEFAUT
        self.temp = None
        self.old_env = {}
        self.old_domain = None
        self.old_bind = None

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory()
        locale_dir = self.temp.name
        mo_path = os.path.join(locale_dir, "fr", "LC_MESSAGES", "deblauncher.mo")
        compiler_po(self.po_path, mo_path)
        self.old_env = {
            "LANGUAGE": os.environ.get("LANGUAGE"),
            "LC_ALL": os.environ.get("LC_ALL"),
        }
        os.environ["LANGUAGE"] = "fr"
        os.environ["LC_ALL"] = "fr_FR.UTF-8"
        self.old_domain = gettext.textdomain()
        self.old_bind = gettext.bindtextdomain("deblauncher")
        gettext.bindtextdomain("deblauncher", locale_dir)
        gettext.textdomain("deblauncher")
        gettext._translations.clear()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gettext.bindtextdomain("deblauncher", self.old_bind)
        gettext.textdomain(self.old_domain)
        gettext._translations.clear()
        if self.temp is not None:
            self.temp.cleanup()
            self.temp = None
        return False


def mots_anglais(texte):
    """Renvoie les mots anglais trouvés avant la ligne des détails techniques."""
    if not isinstance(texte, str):
        return []
    avant = texte.split("Détails techniques :", 1)[0]
    mots = re.findall(r"[a-z]+", avant.lower())
    return sorted({mot for mot in mots if mot in MOTS_ANGLAIS})
