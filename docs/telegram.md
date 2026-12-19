# Telegram : réutiliser les secrets du dépôt

Mémo du 04/12/2026. Les envois Telegram du dépôt sont arrêtés depuis le
03/12/2026, mais les secrets sont conservés volontairement : ne pas les
supprimer.

## Ce qui existe

- **TELEGRAM_TOKEN** : la clé du bot Telegram (donnée par BotFather).
- **TELEGRAM_CHAT_ID** : l'identifiant de la conversation où le bot écrit.
- Rangés à deux endroits indépendants :
  - GitHub : Settings > Secrets and variables > Actions, dépôt moteur-commun.
    Aucun workflow ne les utilise depuis le 03/12/2026.
  - Cloudflare : secrets du worker alerte-asml (alerte de bande à ±3 %),
    toujours actif. Le modifier ou le supprimer côté GitHub ne le touche pas.
- GitHub ne permet jamais de relire un secret, seulement de le remplacer.
  Garder la clé du bot dans le gestionnaire de mots de passe.
- Dernière vérification : 21/11/2026, secrets présents, message de test
  reçu (verif_secrets.txt).

## Relancer l'envoi des notes de notes/ sur Telegram

L'ancien workflow complet (mise en forme, découpage des longues notes,
renvoi manuel d'une note) n'existe plus : son historique est resté dans
l'ancien dépôt, abandonné lors de la migration du 19/12/2026. Il faut le
réécrire si l'envoi des notes doit reprendre. Une fois réécrit dans
.github/workflows/envoi-note.yml, la prochaine note déposée dans notes/ part sur Telegram. Pour renvoyer
   une note existante : Actions > Envoi des notes sur Telegram > Run
   workflow, en donnant son chemin (ex. notes/2026-12-04-revue.md).

## Vérifier que les secrets marchent encore

Le workflow de contrôle .github/workflows/verif-secrets.yml est en place
(lancement à la main : Actions > Verification secrets Telegram > Run workflow).
Il envoie un message de test et
écrit le résultat dans verif_secrets.txt, sans jamais afficher les valeurs.

## Envoyer un message depuis un nouveau workflow

Étape minimale à ajouter dans n'importe quel workflow :

```yaml
      - name: Message Telegram
        env:
          TELEGRAM_TOKEN: ${{ secrets.TELEGRAM_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
        run: |
          curl -sS -X POST "https://api.telegram.org/bot${TELEGRAM_TOKEN}/sendMessage" \
            --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
            --data-urlencode "text=Bonjour depuis moteur-commun"
```

Ne jamais écrire la clé en clair dans un fichier ni l'afficher avec echo.

## Si la clé est perdue ou compromise

1. Dans Telegram, conversation avec BotFather : /token pour en obtenir une
   nouvelle (ou /revoke pour invalider l'ancienne).
2. La recoller à la fois dans les secrets GitHub et dans les secrets du
   worker Cloudflare alerte-asml, sinon l'alerte de bande s'arrête.
3. Le chat ne change pas : TELEGRAM_CHAT_ID reste le même.

## Piège de syntaxe

Dans un fichier de workflow, une ligne de commande non entre guillemets ne
doit pas contenir « deux-points suivi d'une espace » : GitHub ne peut plus
lire le fichier et envoie un mail d'échec à chaque modification du dépôt
(incident corrigé le 04/12/2026).
