# Alert Logger + Backtest PEAD

Deux choses **séparées**, volontairement, autour d'un bot de surveillance EDGAR :

| Composant | Quand ça tourne | Rôle |
|-----------|-----------------|------|
| `alert_logger.py` | à **chaque** alerte | écrit une ligne dans `alerts.csv` |
| `pead_backtest.py` | **une fois par mois** | lit `alerts.csv` et mesure l'edge |

Le téléchargement des prix n'est **jamais** sur le chemin d'alerte : ça
ralentirait et fragiliserait le bot pour rien. Le vrai gain est ailleurs — en
loggant au moment de l'alerte, on enregistre la décision **telle qu'elle a été
prise, sans connaître la suite**. C'est précisément ce qui rend le backtest
honnête, et c'est impossible à reconstruire après coup.

## 1. Logger (dans ton bot)

Trois lignes suffisent :

```python
from alert_logger import log_alert
# ... après l'envoi de l'email d'alerte :
log_alert("WST", score=82)
```

Sans dépendance (stdlib seule), sans réseau. `filing_datetime` vaut « maintenant »
en heure de New York par défaut ; passe-le si tu connais l'heure exacte du dépôt :

```python
log_alert("WST", filing_datetime="2026-07-23T07:14:00", score=82)
```

Le CSV produit a exactement les colonnes lues par le backtest :

```csv
ticker,filing_datetime,score
WST,2026-07-23T07:14:00,82
```

### Persister le log dans ton workflow d'alerte

`alerts.csv` doit être **commité** après chaque run, sinon il disparaît. Ajoute
ceci à la fin de ton workflow d'alerte existant :

```yaml
- name: Sauvegarder le log
  run: |
    git config user.name "bot"
    git config user.email "bot@users.noreply.github.com"
    git add alerts.csv
    git diff --staged --quiet || git commit -m "log alertes"
    git push
```

## 2. Backtest (mensuel)

```bash
pip install -r requirements.txt
python pead_backtest.py alerts.csv                    # entrée next_open (conservatrice)
python pead_backtest.py alerts.csv --entry same_close # variante close du jour
```

Tout est calculé en **rendement excédentaire vs SPY**, net de coûts : un +8 %
pendant que le marché fait +8 % vaut zéro. Le workflow
[`.github/workflows/backtest.yml`](.github/workflows/backtest.yml) tourne le 1er
de chaque mois, lance les **deux règles d'entrée**, archive le rapport et te
l'envoie par email (si les secrets SMTP `MAIL_USERNAME` / `MAIL_PASSWORD` /
`MAIL_TO` sont configurés).

## Attentes

Dans 6 mois tu auras peut-être 40-60 alertes. C'est le **minimum** pour commencer
à lire quelque chose, et ce sera encore fragile. En dessous de ~30 événements,
aucun résultat n'est concluant. La patience fait partie de la méthode.
