# SUMUWW Wallet Android 1.1.14

Pour restaurer un portefeuille post-quantique à partir de sa phrase de récupération, saisissez [SUMUWW-PQ-1] sur la première ligne, puis les 24 mots anglais dans leur ordre d’origine. Les mots seuls restaurent une autre adresse, au format précédent.

Le nœud ouvre normalement 10 connexions sortantes. La plupart relaient les blocs et les transactions. Une connexion de secours vérifiée peut relayer les blocs et une 11e connexion peut servir brièvement à découvrir d’autres pairs. La limite totale est de 125. Le nœud accepte jusqu’à 117 connexions entrantes, ou 115 avec 10 connexions sortantes. Une erreur qui empêchait le portefeuille Android de démarrer a été corrigée. Il détecte les changements de connexion réseau du téléphone.


1 SMW = 100 000 000 yugeon. Les frais automatiques proposent trois niveaux selon les observations locales, sans garantir le délai de confirmation. Vous pouvez saisir un taux en yugeon/vB. Vérifiez les frais définitifs et le total en SMW avant l’envoi. Une transaction refusée ne débite pas votre solde.

Pour une entrée de 1 SMW, les frais varient selon qu’il faut vous rendre la monnaie ou non. Avec des entrées et sorties P2WPKH et un taux de 1 yugeon/vB, envoyer 0.99999890 SMW coûte 110 yugeon, sans monnaie à rendre. Envoyer 0.8 SMW à partir de la même entrée ajoute une sortie de change et porte les frais à 141 yugeon. Le portefeuille rend la monnaie si le montant restant après les frais atteint un seuil qui tient compte du coût à payer pour la dépenser plus tard. En dessous de ce seuil, le reste est inclus dans les frais affichés avant confirmation. Pour une entrée du portefeuille en SegWit natif (P2WPKH), l’estimation prévoit jusqu’à 71 octets pour la signature, type de hachage compris.


`1 yugeon = 0.00000001 SMW`

`1 SMW = 100,000,000 yugeon`

Les frais automatiques suivent le volume en attente, la capacité des blocs et la priorité des transactions, sans reprendre les frais passés. Si la file est peu chargée, le taux reste minimal. L’aperçu s’actualise ; la confirmation finale fixe les frais. Les observations concernent le nœud local connecté, pas tous les nœuds.

L’historique des remplacements observés par ce nœud est conservé après le redémarrage du portefeuille. Les transactions retirées ne modifient pas le solde.


L’historique de minage distingue l’émission nouvelle, les frais et la récompense totale de chaque bloc. Le montant reçu par votre portefeuille apparaît séparément. Une récompense partiellement réclamée ne permet pas d’attribuer les deux composantes. Le nœud fournit 28 méthodes RPC, dont l’estimation des frais, et valide et relaie les transactions signées.

<!-- payment-policy-20261116 -->

## Frais, transaction vérifiée et compatibilité

Les frais correspondent à la somme des entrées moins celle des sorties. L’estimation ne compte une sortie de monnaie rendue que si le portefeuille crée effectivement une monnaie rendue suffisante. Un reliquat inférieur au seuil du portefeuille est ajouté aux frais ; les frais réels et le débit total sont présentés pour vérification. Le tarif s’exprime en yugeon/vB. La taille virtuelle est le poids de la transaction divisé par quatre, arrondi à l’entier supérieur.

Le portefeuille choisit les entrées et les sorties une seule fois, puis signe cette même transaction. La confirmation transmet la transaction signée conservée, sans la reconstruire ni recalculer ses frais. Une estimation expirée ou des entrées déjà dépensées imposent une nouvelle vérification. L’acceptation dans la file locale ne signifie pas une confirmation dans un bloc.

Pour un paiement P2WPKH ordinaire, le portefeuille produit des signatures low-R et low-S de 71 octets au maximum, octet SIGHASH_ALL compris. Il s’agit d’une politique de signature et d’estimation, pas d’une nouvelle limite de consensus pour les autres signatures valides. Une signature plus courte peut réduire la taille virtuelle réelle. Les tarifs restent calculés à partir de la file locale : la méthode de dimensionnement ne reprend pas les tarifs du réseau Bitcoin.

## Compatibilité de la signature Android

Le format des fichiers du portefeuille, les adresses et les pièces existantes ne changent pas. La sauvegarde chiffrée existante peut être restaurée dans la nouvelle application pour retrouver le même portefeuille. Le nœud Android 0.6.103 et le portefeuille 1.1.14 utilisent une nouvelle clé de signature de publication. Ils ne peuvent pas remplacer une installation signée avec une autre clé. Conservez l’ancienne application et ses données jusqu’à disposer d’une sauvegarde chiffrée du portefeuille et d’un moyen de restauration fonctionnel. Ne désinstallez pas l’ancienne application uniquement pour forcer l’installation.

<!-- /payment-policy-20261116 -->

Après une réponse de version valide, le nœud laisse au pair le temps d’envoyer son accusé de réception. Si deux connexions sortantes mènent au même nœud, il conserve un chemin disponible jusqu’à la synchronisation. Le diagnostic intégré accepte un bloc à preuve de travail valide avant l’arrivée de la preuve de connexion. Il vérifie ensuite les signatures des trois témoins, la transmission de cette preuve et sa conservation après redémarrage.
