# -*- coding: utf-8 -*-
"""Patch par remplacements : petits remplacements de texte dans un ou plusieurs
fichiers du depot, sans renvoyer les fichiers entiers. Applique par le workflow
patch.yml ; chaque texte doit etre trouve une seule fois, sinon aucun fichier
n est ecrit. Laisser PATCHS vide entre deux usages."""
import sys

PATCHS = {}

nouveaux = {}
for fichier, remplacements in PATCHS.items():
    s = open(fichier, encoding="utf-8").read()
    for ancien, nouveau in remplacements:
        n = s.count(ancien)
        if n != 1:
            print("ECHEC %s : texte trouve %d fois : %r" % (fichier, n, ancien[:80]))
            sys.exit(1)
        s = s.replace(ancien, nouveau)
    nouveaux[fichier] = s
for fichier, s in nouveaux.items():
    open(fichier, "w", encoding="utf-8").write(s)
    print("%s : patch applique" % fichier)
if not PATCHS:
    print("Aucun patch a appliquer.")
