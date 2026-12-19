# -*- coding: utf-8 -*-
"""
bonnes_affaires.py — pre-analyse quotidienne de la poche « bonnes affaires »
(regles.md §5, strategie du 03/12/2026). Aucune IA ici : un classement chiffre
que Claude verifie ensuite le soir (cause des mouvements, revisions, resultats,
dirigeants) avant de donner un avis.

Idee : une bonne affaire est une entreprise SOLIDE, BON MARCHE, dont le cours
NE S EFFONDRE PAS. Trois familles de signaux parmi les mieux documentees, hors
des Etats-Unis comprises, combinees a parts egales :
  - valeur    : rendement des benefices attendus (1/PER) et du flux de tresorerie
                disponible (FCF / capitalisation) ;
  - qualite   : rentabilite des capitaux propres, marge d exploitation, faible
                dette, score de Piotroski (9 tests comptables d une annee sur
                l autre : rentabilite, flux, endettement, liquidite, dilution,
                marge brute, rotation des actifs) ;
  - tendance  : performance sur 12 mois hors dernier mois (« momentum 12-1 »).
Valeur et tendance se compensent (une valeur bon marche qui continue de chuter
est souvent un piege) ; la qualite ecarte les entreprises fragiles.

Filtres eliminatoires (filtres-bonnes-affaires.txt) : banques, assurances et foncieres exclues ;
capitalisation d au moins 1 milliard ; dette nette / EBITDA sous 2,5 ; FCF
positif ; marge d exploitation et rentabilite des capitaux propres au-dessus de
10 % ; score de Piotroski d au moins 6 sur 9 ; tendance hors des 30 % les plus
faibles de l univers.

Univers : valeurs eligibles au PEA de telemesure-zone-euro (univers.txt), avec
leurs fondamentaux mensuels (analyse/fondamentaux.json). Cours : Yahoo, 2 ans.
Score de Piotroski : etats financiers annuels (yfinance), en cache dans
rapports/fscore.json, rafraichis par lots (au plus FSCORE_LOT valeurs par jour,
les plus anciennes d abord, chaque valeur au moins tous les 30 jours).

Deuxieme liste (05/12/2026) : les FORTES BAISSES. Valeurs
tombees d au moins 25 % depuis leur plus haut sur 6 mois, a la sante financiere
suffisante pour tenir : flux de tresorerie positif avec dette nette / EBITDA
sous 2,5 (ou tresorerie nette), ou bien flux de tresorerie negatif accepte si
la tresorerie couvre au moins 2 ans de consommation. Capitalisation d au moins
300 M EUR. Pas de score : liste triee par ampleur de la baisse. Claude verifie
ensuite si la baisse a une cause propre a l entreprise (piege) ou non
(occasion possible, comme Genfit en septembre 2026). Aucune regle de placement
associee pour l instant : simple liste de candidates.

Ecrit :
  rapports/bonnes-affaires.md    classement du jour et liste des fortes baisses (lu par Claude le soir)
  rapports/bonnes-affaires.csv   toutes les valeurs notees
  rapports/fscore.json           cache des scores de Piotroski
Aucun message Telegram.
"""

import csv
import datetime
import json
import math
import os
import time
import urllib.request
from zoneinfo import ZoneInfo

AUJ = datetime.datetime.now(ZoneInfo("Europe/Paris")).date()
DOSSIER = "rapports"
URL_ZE = "https://raw.githubusercontent.com/EspaceNeutre/telemesure-zone-euro/main/"
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=2y&interval=1d"
SECTEURS_EXCLUS = ("Financial Services", "Real Estate")
CAPI_MIN = 1e9
FSCORE_MIN = 6
TENDANCE_PCT_MIN = 30          # tendance hors des 30 % les plus faibles
FSCORE_LOT = 90                # valeurs dont on rafraichit le score par jour (univers complet en 3 jours)
FSCORE_VALIDITE = 30           # jours
TOP = 10
FB_BAISSE_MIN = 0.25           # fortes baisses : au moins 25 % sous le plus haut 6 mois
FB_CAPI_MIN = 3e8              # capitalisation d au moins 300 M EUR
FB_TRESO_ANS = 2.0             # FCF negatif accepte si la tresorerie couvre 2 ans
FB_CHOC = -0.10                # choc : baisse d au moins 10 % en 5 seances
FB_TOP = 15
# Volontairement vide : ce depot est public, les lignes detenues restent dans le
# depot prive du portefeuille. La section « Lignes detenues » n est plus ecrite.
LIGNES_DETENUES = {}


# ----------------------------------------------------------------------------
#  Lecture
# ----------------------------------------------------------------------------
def lire_cibles(chemin="filtres-bonnes-affaires.txt"):
    c = {}
    with open(chemin, encoding="utf-8") as f:
        for brut in f:
            ligne = brut.split("#", 1)[0].strip()
            if "=" in ligne:
                k, v = (x.strip() for x in ligne.split("=", 1))
                try:
                    c[k] = float(v.replace(",", "."))
                except ValueError:
                    pass
    return c


def lire_url(url, json_=True):
    req = urllib.request.Request(url, headers={"User-Agent": "moteur-commun-bonnes-affaires"})
    with urllib.request.urlopen(req, timeout=40) as r:
        txt = r.read().decode("utf-8")
    return json.loads(txt) if json_ else txt


def univers():
    """[(ticker, nom), ...] depuis univers.txt de telemesure-zone-euro."""
    out = []
    for brut in lire_url(URL_ZE + "univers.txt", json_=False).splitlines():
        l = brut.strip()
        if not l or l.startswith("#") or ";" not in l:
            continue
        tk, nom = (x.strip() for x in l.split(";", 1))
        if tk:
            out.append((tk, nom))
    return out


def serie_yahoo(sym):
    """[(date, cloture), ...] sur 2 ans, ou [] si echec."""
    from curl_cffi import requests as creq
    try:
        r = creq.get(CHART.format(sym=sym), impersonate="chrome", timeout=25)
        res = r.json()["chart"]["result"][0]
        off = res["meta"].get("gmtoffset", 0) or 0
        ts = res.get("timestamp") or []
        cl = res["indicators"]["quote"][0]["close"]
        return [(datetime.datetime.fromtimestamp(t + off, datetime.timezone.utc).date(), float(v))
                for t, v in zip(ts, cl) if v is not None]
    except Exception as e:
        print("  Yahoo KO %s : %s" % (sym, e))
        return []


# ----------------------------------------------------------------------------
#  Score de Piotroski
# ----------------------------------------------------------------------------
def _ligne(df, *noms):
    """Valeurs (annee t, annee t-1) d une ligne d un etat financier yfinance."""
    if df is None or getattr(df, "empty", True):
        return None, None
    for n in noms:
        if n in df.index:
            v = [x for x in df.loc[n].tolist()]
            v = [None if (x is None or (isinstance(x, float) and math.isnan(x))) else float(x) for x in v]
            return (v[0] if len(v) > 0 else None), (v[1] if len(v) > 1 else None)
    return None, None


def fscore_depuis_etats(inc, bil, cfl):
    """Score de Piotroski a partir des etats annuels (colonnes : annee la plus
    recente d abord). Renvoie (score sur 9 ramene aux tests disponibles, nombre
    de tests disponibles) ; (None, n) si moins de 7 tests sont calculables."""
    ni, ni1 = _ligne(inc, "Net Income", "Net Income Common Stockholders")
    rev, rev1 = _ligne(inc, "Total Revenue", "Operating Revenue")
    gp, gp1 = _ligne(inc, "Gross Profit")
    ta, ta1 = _ligne(bil, "Total Assets")
    ltd, ltd1 = _ligne(bil, "Long Term Debt", "Long Term Debt And Capital Lease Obligation")
    ca, ca1 = _ligne(bil, "Current Assets")
    cl, cl1 = _ligne(bil, "Current Liabilities")
    sh, sh1 = _ligne(bil, "Ordinary Shares Number", "Share Issued")
    cfo, _ = _ligne(cfl, "Operating Cash Flow", "Cash Flow From Continuing Operating Activities")
    tests = []

    def ok(*xs):
        return all(x is not None for x in xs)

    def div(a, b):
        return a / b if (a is not None and b) else None

    roa, roa1 = div(ni, ta), div(ni1, ta1)
    if ok(roa):
        tests.append(roa > 0)
    if ok(cfo):
        tests.append(cfo > 0)
    if ok(roa, roa1):
        tests.append(roa > roa1)
    if ok(cfo, ni):
        tests.append(cfo > ni)
    lev, lev1 = div(ltd if ltd is not None else 0.0, ta), div(ltd1 if ltd1 is not None else 0.0, ta1)
    if ok(lev, lev1) and (ltd is not None or ltd1 is not None):
        tests.append(lev <= lev1)
    cr, cr1 = div(ca, cl), div(ca1, cl1)
    if ok(cr, cr1):
        tests.append(cr > cr1)
    if ok(sh, sh1):
        tests.append(sh <= sh1 * 1.005)       # pas de dilution (tolerance 0,5 %)
    gm, gm1 = div(gp, rev), div(gp1, rev1)
    if ok(gm, gm1):
        tests.append(gm > gm1)
    at, at1 = div(rev, ta), div(rev1, ta1)
    if ok(at, at1):
        tests.append(at > at1)
    n = len(tests)
    if n < 7:
        return None, n
    return round(sum(tests) * 9.0 / n, 1), n


def rafraichir_fscores(tickers, cache):
    """Met a jour au plus FSCORE_LOT scores, les plus anciens d abord."""
    try:
        import yfinance as yf
    except Exception as e:
        print("  yfinance indisponible : %s" % e)
        return cache
    def age(tk):
        d = (cache.get(tk) or {}).get("date")
        return (AUJ - datetime.date.fromisoformat(d)).days if d else 10 ** 6
    a_faire = sorted([tk for tk in tickers if age(tk) >= FSCORE_VALIDITE], key=age, reverse=True)[:FSCORE_LOT]
    for tk in a_faire:
        try:
            t = yf.Ticker(tk)
            score, n = fscore_depuis_etats(t.income_stmt, t.balance_sheet, t.cashflow)
            cache[tk] = dict(score=score, tests=n, date=AUJ.isoformat())
        except Exception as e:
            print("  F-score KO %s : %s" % (tk, e))
            cache[tk] = dict(score=(cache.get(tk) or {}).get("score"), tests=0, date=AUJ.isoformat(), erreur=str(e)[:80])
        time.sleep(1.0)
    print("  F-score : %d valeurs rafraichies" % len(a_faire))
    return cache


# ----------------------------------------------------------------------------
#  Mesures et classement
# ----------------------------------------------------------------------------
def mesures_cours(pts):
    if len(pts) < 260:
        return None
    p = [v for _, v in pts]
    mom = p[-22] / p[-253] - 1                         # 12 mois hors dernier mois
    haut = max(p[-252:])
    rend = [p[i] / p[i - 1] - 1 for i in range(len(p) - 251, len(p))]
    m = sum(rend) / len(rend)
    vol = math.sqrt(sum((x - m) ** 2 for x in rend) / (len(rend) - 1) * 252)
    # fortes baisses : plus haut et plus bas sur 6 mois, dernier choc
    d6 = [d for d, _ in pts[-126:]]
    p6 = p[-126:]
    i_bas = min(range(len(p6)), key=lambda i: p6[i])
    choc_date, choc = None, None
    for i in range(len(p) - 1, len(p) - 126, -1):
        r5 = p[i] / p[i - 5] - 1
        if r5 <= FB_CHOC:
            choc_date, choc = pts[i][0], r5
            break
    return dict(cours=p[-1], date=pts[-1][0].isoformat(), mom=mom, ecart_haut=p[-1] / haut - 1,
                perf6m=p[-1] / p[-127] - 1, mm200=p[-1] / (sum(p[-200:]) / 200) - 1, vol=vol,
                ecart_haut6=p[-1] / max(p6) - 1, perf1m=p[-1] / p[-22] - 1,
                seances_depuis_bas=len(p6) - 1 - i_bas, date_bas=d6[i_bas].isoformat(),
                choc=choc, choc_date=choc_date.isoformat() if choc_date else None,
                seances_depuis_choc=(len(p) - 1 - [d for d, _ in pts].index(choc_date)) if choc_date else None)


def rang_pct(valeurs):
    """Rang centile (0 = pire, 100 = meilleur) de chaque valeur non nulle."""
    ok = sorted((v, i) for i, v in enumerate(valeurs) if v is not None)
    out = [None] * len(valeurs)
    n = len(ok)
    for r, (_, i) in enumerate(ok):
        out[i] = 100.0 * r / (n - 1) if n > 1 else 50.0
    return out


def num(x):
    """Nombre fini ou None (les fiches contiennent parfois du texte, « Infinity »...)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def moyenne(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def noter(lignes, cib):
    """Ajoute a chaque ligne les rangs, le score et le verdict des filtres."""
    def col(cle, signe=1):
        return [(l[cle] * signe if l.get(cle) is not None else None) for l in lignes]
    r_ey, r_fcf = rang_pct(col("ey")), rang_pct(col("fcfy"))
    r_roe, r_mop, r_lev, r_fs = rang_pct(col("roe")), rang_pct(col("marge")), rang_pct(col("levier", -1)), rang_pct(col("fscore"))
    r_mom = rang_pct(col("mom"))
    for i, l in enumerate(lignes):
        l["valeur"] = moyenne([r_ey[i], r_fcf[i]])
        l["qualite"] = moyenne([r_roe[i], r_mop[i], r_lev[i], r_fs[i]])
        l["tendance"] = r_mom[i]
        l["score"] = moyenne([l["valeur"], l["qualite"], l["tendance"]]) if None not in (l["valeur"], l["qualite"], l["tendance"]) else None
        motifs = []
        if l.get("capi") is None:
            motifs.append("capitalisation inconnue")
        elif l["capi"] < cib.get("ba_capi_min", CAPI_MIN):
            motifs.append("capitalisation < 1 Md")
        if l.get("levier") is None or l["levier"] >= cib.get("ba_dette_ebitda_max", 2.5):
            motifs.append("dette")
        if l.get("fcf") is None or l["fcf"] <= 0:
            motifs.append("FCF")
        if l.get("marge") is None or l["marge"] <= cib.get("ba_marge_op_min", 0.10):
            motifs.append("marge")
        if l.get("roe") is None or l["roe"] <= cib.get("ba_rentabilite_min", 0.10):
            motifs.append("ROE")
        if l.get("fscore") is None:
            motifs.append("F-score inconnu")
        elif l["fscore"] < cib.get("ba_fscore_min", FSCORE_MIN):
            motifs.append("F-score %.0f" % l["fscore"])
        if l["tendance"] is None or l["tendance"] < cib.get("ba_tendance_pct_min", TENDANCE_PCT_MIN):
            motifs.append("tendance faible")
        l["eligible"] = not motifs
        l["motifs"] = ", ".join(motifs)
    return lignes


def sante_fortes_baisses(l):
    """(acceptee, libelle) : sante financiere suffisante pour la liste des fortes baisses."""
    fcf, cash, dette, lev = l.get("fcf"), l.get("cash"), l.get("dette"), l.get("levier")
    if fcf is None:
        return False, "FCF inconnu"
    if fcf > 0:
        if lev is not None and lev < 2.5:
            return True, "FCF positif, dette/EBITDA %s" % nb(lev)
        if cash is not None and dette is not None and cash >= dette:
            return True, "FCF positif, tresorerie nette"
        return False, "dette"
    if cash and cash >= FB_TRESO_ANS * (-fcf):
        ans = cash / -fcf
        return True, "FCF negatif, tresorerie %s de consommation" % ("plus de 10 ans" if ans > 10 else nb(ans) + " ans")
    return False, "tresorerie < %s ans" % nb(FB_TRESO_ANS, "%.0f")


def fortes_baisses(lignes):
    """Valeurs a au moins 25 % sous leur plus haut 6 mois, saines, triees par baisse."""
    out, ecartees = [], 0
    for l in lignes:
        if l.get("ecart_haut6") is None or l["ecart_haut6"] > -FB_BAISSE_MIN:
            continue
        if l.get("capi") is None or l["capi"] < FB_CAPI_MIN:
            ecartees += 1
            continue
        ok, lib = sante_fortes_baisses(l)
        if not ok:
            ecartees += 1
            continue
        l["sante"] = lib
        out.append(l)
    out.sort(key=lambda l: l["ecart_haut6"])
    return out, ecartees


# ----------------------------------------------------------------------------
#  Affichage
# ----------------------------------------------------------------------------
def pc(x, signe=True):
    return "n.d." if x is None else (("%+.0f %%" if signe else "%.0f %%") % (100 * x)).replace(".", ",")


def nb(x, fmt="%.1f"):
    return "n.d." if x is None else (fmt % x).replace(".", ",")


def rapport(lignes, n_univers, n_sans_cours, date_fond, n_fs):
    notees = [l for l in lignes if l["score"] is not None]
    notees.sort(key=lambda l: -l["score"])
    elig = [l for l in notees if l["eligible"]]
    r = ["# Bonnes affaires : pre-analyse du %s" % AUJ.strftime("%d/%m/%Y"), ""]
    r.append("Univers %d valeurs PEA ; %d notees ; %d passent tous les filtres. Fondamentaux du %s ; "
             "score de Piotroski connu pour %d valeurs. Cours Yahoo du %s."
             % (n_univers, len(notees), len(elig), date_fond or "n.d.", n_fs,
                max((l["date"] for l in notees), default="n.d.")))
    r.append("")
    r.append("Score = moyenne des rangs (0 a 100) valeur, qualite, tendance. Filtres : hors banques, "
             "assurances, foncieres ; capitalisation >= 1 Md ; dette nette/EBITDA < 2,5 ; FCF > 0 ; "
             "marge et ROE > 10 % ; Piotroski >= 6/9 ; tendance 12-1 hors des 30 % les plus faibles.")
    r.append("")
    r.append("## Les %d meilleures candidates" % TOP)
    if not elig:
        r.append("- Aucune valeur ne passe tous les filtres aujourd hui.")
    for k, l in enumerate(elig[:TOP], 1):
        r.append("- %d. %s (%s) : score %s (valeur %s, qualite %s, tendance %s) ; cours %s ; PER %s ; "
                 "FCF %s de la capitalisation ; ROE %s ; marge %s ; dette/EBITDA %s ; Piotroski %s/9 ; "
                 "12-1 mois %s ; %s du plus haut 1 an ; 6 mois %s ; volatilite %s"
                 % (k, l["nom"], l["tk"], nb(l["score"], "%.0f"), nb(l["valeur"], "%.0f"), nb(l["qualite"], "%.0f"),
                    nb(l["tendance"], "%.0f"), nb(l["cours"], "%.2f"), nb(l.get("per")), pc(l.get("fcfy"), False),
                    pc(l.get("roe"), False), pc(l.get("marge"), False), nb(l.get("levier")), nb(l.get("fscore"), "%.0f"),
                    pc(l.get("mom")), pc(l.get("ecart_haut")), pc(l.get("perf6m")), pc(l.get("vol"), False)))
    r.append("")
    r.append("## Juste sous la barre (meilleurs scores ecartes par un seul filtre)")
    presque = [l for l in notees if not l["eligible"] and "," not in l["motifs"]][:5]
    r += ["- %s (%s) : score %s ; ecartee pour %s" % (l["nom"], l["tk"], nb(l["score"], "%.0f"), l["motifs"])
          for l in presque] or ["- Aucune."]
    r.append("")
    if LIGNES_DETENUES:
        r.append("## Lignes detenues")
        par_tk = dict((l["tk"], l) for l in lignes)
        rangs = dict((l["tk"], k) for k, l in enumerate(notees, 1))
        for tk, nom in LIGNES_DETENUES.items():
            l = par_tk.get(tk)
            if not l or l["score"] is None:
                r.append("- %s : non notee (donnees manquantes)" % nom)
                continue
            r.append("- %s : score %s, rang %d sur %d ; Piotroski %s/9 ; 12-1 mois %s ; %s"
                     % (nom, nb(l["score"], "%.0f"), rangs[tk], len(notees), nb(l.get("fscore"), "%.0f"),
                        pc(l.get("mom")), "passe les filtres" if l["eligible"] else "ecartee : " + l["motifs"]))
        r.append("")
    fb, fb_ecartees = fortes_baisses(lignes)
    r.append("## Deuxieme liste : fortes baisses (a verifier : baisse sans nouvelle propre a l entreprise ?)")
    r.append("Au moins %s sous le plus haut 6 mois ; capitalisation >= 300 M ; FCF positif et dette/EBITDA < 2,5 "
             "(ou tresorerie nette), ou FCF negatif couvert par 2 ans de tresorerie ; hors banques, assurances, "
             "foncieres. %d valeurs retenues, %d ecartees (taille ou sante). Choc = baisse d au moins 10 %% en "
             "5 seances." % (pc(FB_BAISSE_MIN, False), len(fb), fb_ecartees))
    if not fb:
        r.append("- Aucune valeur aujourd hui.")
    for k, l in enumerate(fb[:FB_TOP], 1):
        choc = ("dernier choc %s le %s (%d seances)" % (pc(l["choc"]), l["choc_date"], l["seances_depuis_choc"])
                if l.get("choc_date") else "pas de choc sur 6 mois")
        r.append("- %d. %s (%s) : %s du plus haut 6 mois ; 1 mois %s ; plus bas le %s (%d seances) ; %s ; "
                 "cours %s ; capitalisation %s Md ; %s ; PER %s ; liste 1 : %s%s"
                 % (k, l["nom"], l["tk"], pc(l["ecart_haut6"]), pc(l.get("perf1m")), l["date_bas"],
                    l["seances_depuis_bas"], choc, nb(l["cours"], "%.2f"), nb(l["capi"] / 1e9, "%.2f"), l["sante"],
                    nb(l.get("per")), "oui" if l.get("eligible") else "non",
                    " ; ligne detenue" if l["tk"] in LIGNES_DETENUES else ""))
    if n_sans_cours:
        r.append("")
        r.append("## Donnees manquantes")
        r.append("- %d valeurs sans historique de cours suffisant (moins d un an)." % n_sans_cours)
    return "\n".join(r) + "\n"


# ----------------------------------------------------------------------------
#  Programme principal
# ----------------------------------------------------------------------------
def main():
    os.makedirs(DOSSIER, exist_ok=True)
    cib = lire_cibles()
    uni = univers()
    fond = lire_url(URL_ZE + "analyse/fondamentaux.json")
    fiches, date_fond = fond.get("fiches", {}), (fond.get("generated") or "")[:10]
    chemin_fs = os.path.join(DOSSIER, "fscore.json")
    try:
        with open(chemin_fs, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {}
    candidats = [(tk, nom) for tk, nom in uni
                 if (fiches.get(tk) or {}).get("sector") not in SECTEURS_EXCLUS]
    cache = rafraichir_fscores([tk for tk, _ in candidats], cache)
    with open(chemin_fs, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1, sort_keys=True)

    lignes, sans_cours = [], 0
    for tk, nom in candidats:
        m = mesures_cours(serie_yahoo(tk))
        if not m:
            sans_cours += 1
            continue
        fi = dict((k, num(v)) for k, v in (fiches.get(tk) or {}).items() if k not in ("sector", "industry", "currency", "shortName"))
        pe = fi.get("forwardPE") if (fi.get("forwardPE") or 0) > 0 else fi.get("trailingPE")
        capi, fcf, ebitda = fi.get("marketCap"), fi.get("freeCashflow"), fi.get("ebitda")
        levier = ((fi.get("totalDebt") or 0) - (fi.get("totalCash") or 0)) / ebitda if (ebitda or 0) > 0 else None
        m.update(tk=tk, nom=nom, per=pe if (pe or 0) > 0 else None, ey=(1 / pe) if (pe or 0) > 0 else None,
                 capi=capi, fcf=fcf, cash=fi.get("totalCash"), dette=fi.get("totalDebt"), fcfy=(fcf / capi) if (fcf is not None and capi) else None,
                 roe=fi.get("returnOnEquity"), marge=fi.get("operatingMargins"), levier=levier,
                 fscore=num((cache.get(tk) or {}).get("score")))
        lignes.append(m)
        time.sleep(0.2)
    noter(lignes, cib)
    n_fs = sum(1 for l in lignes if l.get("fscore") is not None)
    texte = rapport(lignes, len(uni), sans_cours, date_fond, n_fs)
    with open(os.path.join(DOSSIER, "bonnes-affaires.md"), "w", encoding="utf-8") as f:
        f.write(texte)
    champs = ["tk", "nom", "score", "valeur", "qualite", "tendance", "eligible", "motifs", "cours", "date",
              "per", "fcfy", "roe", "marge", "levier", "fscore", "mom", "ecart_haut", "perf6m", "mm200", "vol", "capi",
              "ecart_haut6", "perf1m", "date_bas", "choc", "choc_date", "sante"]
    with open(os.path.join(DOSSIER, "bonnes-affaires.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=champs, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for l in sorted(lignes, key=lambda l: -(l["score"] or -1)):
            w.writerow(l)
    print(texte)


if __name__ == "__main__":
    main()
