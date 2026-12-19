# moteur-commun

Partie commune des tableaux de bord de placements : catalogue des supports
(supports.txt), valeurs liquidatives des fonds (nav.json, history.json, mis à
jour par update-nav.yml), cours historiques (cotations.py), classement quotidien
des bonnes affaires (bonnes_affaires.py, rapports/), scripts de calcul
(patrimoine.py, realises.py) et code des Workers Cloudflare (workers/).

Aucune donnée de portefeuille ici : les quantités détenues, le patrimoine et la
page de synthèse sont dans un dépôt privé par portefeuille, qui lit ce dépôt.
