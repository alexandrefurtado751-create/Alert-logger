#!/usr/bin/env python3
"""
pead_backtest.py — Backtest du Post-Earnings Announcement Drift
sur les alertes générées par un bot de surveillance EDGAR.

OBJECTIF
--------
Répondre à une seule question : est-ce que tes alertes ont un edge statistique
APRES publication, ou est-ce que tu mesures simplement la hausse du marché ?

C'est pour ça que tout est calculé en rendement EXCEDENTAIRE vs benchmark.
Un +8% sur 20 jours pendant que le S&P fait +8% vaut exactement zéro.

INSTALLATION
------------
    pip install yfinance pandas numpy scipy

ENTREE
------
Un CSV `alerts.csv` avec au minimum :
    ticker,filing_datetime
    WST,2026-07-23T07:14:00
    NDAQ,2026-07-23T07:24:00

filing_datetime en heure de New York (ET).
Colonne optionnelle `score` (0-100) si ton bot note la confiance :
le script testera alors si le score a un pouvoir prédictif.

UTILISATION
-----------
    python pead_backtest.py alerts.csv
    python pead_backtest.py alerts.csv --entry next_open --costs 15
"""

import argparse
import sys
from datetime import time

import numpy as np
import pandas as pd

try:
    import yfinance as yf
    from scipy import stats as scipy_stats
except ImportError:
    sys.exit("Manque une dependance. Lance : pip install yfinance pandas numpy scipy")


# --------------------------------------------------------------------------
# CONFIGURATION
# --------------------------------------------------------------------------

BENCHMARK = "SPY"
HORIZONS = [1, 5, 20, 60]          # en jours de bourse
MARKET_OPEN = time(9, 30)
MARKET_CLOSE = time(16, 0)
DEFAULT_COSTS_BPS = 15             # aller-retour, en points de base (0.15%)
MIN_SAMPLE_WARN = 30               # en dessous, aucune conclusion n'est fiable


# --------------------------------------------------------------------------
# CHARGEMENT DES DONNEES
# --------------------------------------------------------------------------

def load_alerts(path):
    df = pd.read_csv(path)
    required = {"ticker", "filing_datetime"}
    missing = required - set(df.columns)
    if missing:
        sys.exit(f"Colonnes manquantes dans le CSV : {missing}")

    df["filing_datetime"] = pd.to_datetime(df["filing_datetime"])
    df["ticker"] = df["ticker"].str.upper().str.strip()
    df = df.dropna(subset=["ticker", "filing_datetime"])
    df = df.sort_values("filing_datetime").reset_index(drop=True)
    print(f"[+] {len(df)} alertes chargees, "
          f"{df['ticker'].nunique()} tickers uniques")
    return df


def download_prices(tickers, start, end):
    """Telecharge les barres journalieres ajustees pour tous les tickers."""
    tickers = sorted(set(tickers) | {BENCHMARK})
    print(f"[+] Telechargement de {len(tickers)} tickers ...")

    raw = yf.download(
        tickers,
        start=start,
        end=end,
        auto_adjust=True,      # ajuste splits + dividendes
        progress=False,
        group_by="ticker",
    )

    prices = {}
    for t in tickers:
        try:
            sub = raw[t] if len(tickers) > 1 else raw
            sub = sub.dropna(subset=["Open", "Close"])
            if len(sub) > 0:
                prices[t] = sub
        except (KeyError, TypeError):
            print(f"    [!] Pas de donnees pour {t} — ignore")
    return prices


# --------------------------------------------------------------------------
# LOGIQUE D'ENTREE
# --------------------------------------------------------------------------

def find_entry(price_index, filing_dt, entry_rule):
    """
    Determine la date d'entree realiste.

    C'est LE point critique du backtest. Si un 8-K sort a 7h14 ET,
    tu ne peux pas acheter au close de la veille ni a l'open de ce jour
    sans slippage massif : le pre-market a deja bouge.

    'next_open'  : ouverture de la seance SUIVANTE — le plus conservateur,
                   et le seul honnete si tu ne trades pas en pre-market.
    'same_close' : cloture du jour du depot — realiste si tu as une alerte
                   temps reel et que tu passes ton ordre dans la journee.
    """
    filing_date = filing_dt.normalize()
    dates = price_index.normalize()

    after = price_index[dates > filing_date]
    same = price_index[dates == filing_date]

    if entry_rule == "same_close":
        # Depot apres la cloture => on ne peut pas entrer le jour meme
        if filing_dt.time() >= MARKET_CLOSE or len(same) == 0:
            return (after[0], "Open") if len(after) else (None, None)
        return (same[0], "Close")

    # next_open (defaut)
    return (after[0], "Open") if len(after) else (None, None)


# --------------------------------------------------------------------------
# CALCUL DES RENDEMENTS
# --------------------------------------------------------------------------

def compute_trades(alerts, prices, entry_rule, costs_bps):
    rows = []
    skipped = 0

    for _, alert in alerts.iterrows():
        tk = alert["ticker"]
        if tk not in prices or BENCHMARK not in prices:
            skipped += 1
            continue

        px = prices[tk]
        bm = prices[BENCHMARK]

        entry_date, entry_col = find_entry(px.index, alert["filing_datetime"], entry_rule)
        if entry_date is None:
            skipped += 1
            continue

        try:
            entry_px = px.loc[entry_date, entry_col]
            bm_entry = bm.loc[entry_date, entry_col]
        except KeyError:
            skipped += 1
            continue

        i = px.index.get_loc(entry_date)
        j = bm.index.get_loc(entry_date)

        row = {
            "ticker": tk,
            "filing": alert["filing_datetime"],
            "entry_date": entry_date,
            "entry_px": entry_px,
        }
        if "score" in alert:
            row["score"] = alert["score"]

        for h in HORIZONS:
            if i + h >= len(px) or j + h >= len(bm):
                row[f"excess_{h}d"] = np.nan
                row[f"raw_{h}d"] = np.nan
                continue

            raw = px["Close"].iloc[i + h] / entry_px - 1
            bench = bm["Close"].iloc[j + h] / bm_entry - 1

            # Les couts s'appliquent au trade, pas au benchmark
            raw_net = raw - costs_bps / 10_000
            row[f"raw_{h}d"] = raw_net
            row[f"excess_{h}d"] = raw_net - bench

        rows.append(row)

    if skipped:
        print(f"[!] {skipped} alertes ignorees (donnees indisponibles ou trop recentes)")
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# STATISTIQUES
# --------------------------------------------------------------------------

def summarize(trades):
    print("\n" + "=" * 72)
    print("RENDEMENTS EXCEDENTAIRES vs " + BENCHMARK + "  (nets de couts)")
    print("=" * 72)
    print(f"{'Horizon':>8} {'N':>5} {'Moyen':>9} {'Median':>9} "
          f"{'Hit%':>7} {'t-stat':>8} {'p-value':>9}")
    print("-" * 72)

    results = {}
    for h in HORIZONS:
        col = f"excess_{h}d"
        s = trades[col].dropna()
        if len(s) < 3:
            print(f"{h:>6}j {len(s):>5}   -- echantillon insuffisant --")
            continue

        t_stat, p_val = scipy_stats.ttest_1samp(s, 0)
        hit = (s > 0).mean() * 100
        results[h] = {"n": len(s), "mean": s.mean(), "t": t_stat, "p": p_val}

        print(f"{h:>6}j {len(s):>5} {s.mean()*100:>8.2f}% {s.median()*100:>8.2f}% "
              f"{hit:>6.1f}% {t_stat:>8.2f} {p_val:>9.4f}")

    print("-" * 72)
    return results


def score_analysis(trades):
    """Le score de confiance de ton bot predit-il vraiment quelque chose ?"""
    if "score" not in trades.columns:
        return
    print("\n" + "=" * 72)
    print("POUVOIR PREDICTIF DU SCORE DE CONFIANCE")
    print("=" * 72)

    for h in HORIZONS:
        col = f"excess_{h}d"
        sub = trades[["score", col]].dropna()
        if len(sub) < 10:
            continue
        rho, p = scipy_stats.spearmanr(sub["score"], sub[col])
        verdict = "significatif" if p < 0.05 else "non significatif"
        print(f"  {h:>3}j : correlation de rang = {rho:+.3f}  (p={p:.3f}, {verdict})")


def interpret(results, n_total):
    print("\n" + "=" * 72)
    print("LECTURE")
    print("=" * 72)

    if n_total < MIN_SAMPLE_WARN:
        print(f"  /!\\ Seulement {n_total} evenements exploitables.")
        print("      En dessous de ~30, aucun resultat ici n'est concluant,")
        print("      ni dans un sens ni dans l'autre. Accumule des alertes")
        print("      avant de tirer la moindre conclusion.\n")

    signif = [h for h, r in results.items() if r["p"] < 0.05 and r["mean"] > 0]

    if not signif:
        print("  Aucun horizon ne montre d'edge statistiquement significatif.")
        print("  C'est le resultat le plus frequent, et ce n'est pas un echec :")
        print("  tu viens d'eviter d'engager de l'argent sur une intuition fausse.")
    else:
        print(f"  Horizons avec edge apparent : {signif}")
        print("  A verifier imperativement avant d'y croire :")
        print("    - le resultat tient-il si tu enleves les 3 meilleurs trades ?")
        print("    - tient-il sur la premiere moitie ET la seconde moitie ?")
        print("    - tient-il avec --entry next_open (le plus conservateur) ?")
        print("    - as-tu teste plusieurs variantes ? Si oui, un p<0.05 sur")
        print("      20 essais est attendu par pur hasard.")

    print("\n  Biais que ce script ne corrige PAS :")
    print("    - survivorship : yfinance ne connait pas les societes radiees")
    print("    - liquidite : un spread large sur small cap mange l'edge")
    print("    - ton echantillon vient d'un marche haussier recent")
    print("=" * 72)


# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Backtest PEAD sur alertes EDGAR")
    ap.add_argument("alerts_csv", help="CSV des alertes du bot")
    ap.add_argument("--entry", choices=["next_open", "same_close"],
                    default="next_open", help="Regle d'entree (defaut: next_open)")
    ap.add_argument("--costs", type=float, default=DEFAULT_COSTS_BPS,
                    help="Couts aller-retour en points de base (defaut: 15)")
    ap.add_argument("--out", default="pead_trades.csv",
                    help="Fichier de sortie des trades detailles")
    args = ap.parse_args()

    alerts = load_alerts(args.alerts_csv)

    start = (alerts["filing_datetime"].min() - pd.Timedelta(days=15)).date()
    end = (alerts["filing_datetime"].max() + pd.Timedelta(days=140)).date()
    prices = download_prices(alerts["ticker"].tolist(), start, end)

    if BENCHMARK not in prices:
        sys.exit(f"Impossible de telecharger le benchmark {BENCHMARK}.")

    trades = compute_trades(alerts, prices, args.entry, args.costs)
    if trades.empty:
        sys.exit("Aucun trade exploitable. Verifie tes tickers et tes dates.")

    print(f"\n[+] {len(trades)} trades reconstitues "
          f"(entree = {args.entry}, couts = {args.costs} bps)")

    results = summarize(trades)
    score_analysis(trades)
    interpret(results, len(trades))

    trades.to_csv(args.out, index=False)
    print(f"\n[+] Detail par trade ecrit dans {args.out}")


if __name__ == "__main__":
    main()
