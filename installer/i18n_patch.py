"""Add the new popup metric keys to the fr/es/de translation files."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

extras = {
    "fr": {
        "popup.metric_speed": "Vitesse",
        "popup.metric_eta": "ETA",
        "popup.metric_size": "Taille",
        "popup.eta_unknown": "Inconnu",
    },
    "es": {
        "popup.metric_speed": "Velocidad",
        "popup.metric_eta": "ETA",
        "popup.metric_size": "Tamaño",
        "popup.eta_unknown": "Desconocido",
    },
    "de": {
        "popup.metric_speed": "Geschwindigkeit",
        "popup.metric_eta": "ETA",
        "popup.metric_size": "Gr\u00f6\u00dfe",
        "popup.eta_unknown": "Unbekannt",
    },
}

for lang, keys in extras.items():
    path = ROOT / "download_manager" / "i18n" / "translations" / f"{lang}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for k, v in keys.items():
        data[k] = v
    out = json.dumps(data, ensure_ascii=False, indent=2)
    out = out.replace(",\n  ", ",\n  ")
    path.write_text(out, encoding="utf-8")
    print("updated", lang, len(keys), "keys")
