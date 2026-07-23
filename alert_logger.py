#!/usr/bin/env python3
"""
alert_logger.py — Journalise chaque alerte AU MOMENT ou elle est emise.

POURQUOI CE FICHIER EXISTE
--------------------------
Le backtest (pead_backtest.py) ne vaut que si le log est honnete. « Honnete »
veut dire : la ligne est ecrite quand la decision est prise, sans connaitre la
suite. C'est exactement ce qu'on ne peut PAS reconstruire apres coup — d'ou ce
petit module a appeler dans le chemin d'alerte de ton bot.

Volontairement sans dependance (que la stdlib) et sans acces reseau : logger
une alerte doit etre instantane et ne jamais pouvoir faire tomber ton bot.
Le telechargement des prix, c'est le boulot du backtest, une fois par mois.

INTEGRATION (3 lignes dans ton bot)
-----------------------------------
    from alert_logger import log_alert
    ...
    # apres l'envoi de l'email d'alerte :
    log_alert("WST", score=82)

Par defaut, filing_datetime = maintenant, en heure de New York (ET), au format
attendu par le backtest. Passe-le explicitement si tu connais l'heure exacte du
depot EDGAR :
    log_alert("WST", filing_datetime="2026-07-23T07:14:00", score=82)

Le CSV produit (alerts.csv) a exactement les colonnes lues par le backtest :
    ticker,filing_datetime,score
"""

import csv
import os
from datetime import datetime

try:
    # stdlib depuis Python 3.9 — evite toute dependance externe
    from zoneinfo import ZoneInfo
    _ET = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - repli si tzdata absent
    _ET = None

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerts.csv")
FIELDNAMES = ["ticker", "filing_datetime", "score"]


def _now_et_iso():
    """Horodatage courant en heure de New York, naif (sans tz), format ISO.

    Le backtest lit filing_datetime comme une heure ET naive : on la produit
    donc sans suffixe de fuseau pour rester coherent des deux cotes.
    """
    now = datetime.now(_ET) if _ET is not None else datetime.now()
    return now.replace(tzinfo=None, microsecond=0).isoformat()


def log_alert(ticker, filing_datetime=None, score=None, path=DEFAULT_PATH):
    """Ajoute une ligne au log d'alertes.

    ticker           : symbole (ex. "WST"). Normalise en majuscules.
    filing_datetime  : heure du depot en ET. datetime ou str ISO.
                       Par defaut : maintenant (ET).
    score            : confiance optionnelle de ton bot (ex. 0-100).
    path             : chemin du CSV (defaut : alerts.csv a cote de ce fichier).

    Retourne le dict de la ligne ecrite. Ne leve jamais pour un souci de
    formatage benin : logger ne doit pas casser le chemin d'alerte.
    """
    if not ticker or not str(ticker).strip():
        raise ValueError("ticker vide : impossible de logger l'alerte")

    if filing_datetime is None:
        filing_str = _now_et_iso()
    elif isinstance(filing_datetime, datetime):
        filing_str = filing_datetime.replace(tzinfo=None, microsecond=0).isoformat()
    else:
        filing_str = str(filing_datetime).strip()

    row = {
        "ticker": str(ticker).upper().strip(),
        "filing_datetime": filing_str,
        "score": "" if score is None else score,
    }

    file_exists = os.path.exists(path) and os.path.getsize(path) > 0

    # newline="" : recommande par la doc csv pour un quoting correct
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)

    return row


if __name__ == "__main__":
    # Petit essai manuel : `python alert_logger.py WST 82`
    import sys

    tk = sys.argv[1] if len(sys.argv) > 1 else "TEST"
    sc = sys.argv[2] if len(sys.argv) > 2 else None
    written = log_alert(tk, score=sc)
    print(f"[+] Ligne ajoutee a {DEFAULT_PATH} : {written}")
