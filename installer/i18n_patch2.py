"""Add the new completion keys to the fr/es/de translation files."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

extras = {
    "fr": {
        "popup.complete_badge": "Termin\u00e9",
        "popup.open_file": "Ouvrir le fichier",
        "popup.open_folder": "Ouvrir le dossier",
    },
    "es": {
        "popup.complete_badge": "Completado",
        "popup.open_file": "Abrir archivo",
        "popup.open_folder": "Abrir carpeta",
    },
    "de": {
        "popup.complete_badge": "Abgeschlossen",
        "popup.open_file": "Datei \u00f6ffnen",
        "popup.open_folder": "Ordner \u00f6ffnen",
    },
}

for lang, keys in extras.items():
    p = ROOT / "download_manager" / "i18n" / "translations" / f"{lang}.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    for k, v in keys.items():
        data[k] = v
    out = json.dumps(data, ensure_ascii=False, indent=2)
    p.write_text(out, encoding="utf-8")
    print("updated", lang, len(keys), "keys")
