# Frais, transaction vérifiée et compatibilité

SUMUWW · 2026-11-16

<!-- payment-policy-20261116 -->

## Frais, transaction vérifiée et compatibilité

Les frais correspondent à la somme des entrées moins celle des sorties. L’estimation ne compte une sortie de monnaie rendue que si le portefeuille crée effectivement une monnaie rendue suffisante. Un reliquat inférieur au seuil du portefeuille est ajouté aux frais ; les frais réels et le débit total sont présentés pour vérification. Le tarif s’exprime en yugeon/vB. La taille virtuelle est le poids de la transaction divisé par quatre, arrondi à l’entier supérieur.

Le portefeuille choisit les entrées et les sorties une seule fois, puis signe cette même transaction. La confirmation transmet la transaction signée conservée, sans la reconstruire ni recalculer ses frais. Une estimation expirée ou des entrées déjà dépensées imposent une nouvelle vérification. L’acceptation dans la file locale ne signifie pas une confirmation dans un bloc.

Pour un paiement P2WPKH ordinaire, le portefeuille produit des signatures low-R et low-S de 71 octets au maximum, octet SIGHASH_ALL compris. Il s’agit d’une politique de signature et d’estimation, pas d’une nouvelle limite de consensus pour les autres signatures valides. Une signature plus courte peut réduire la taille virtuelle réelle. Les tarifs restent calculés à partir de la file locale : la méthode de dimensionnement ne reprend pas les tarifs du réseau Bitcoin.

## Composant I2P de Windows et contrôles de sécurité

Les paquets Windows contiennent i2pd 3.0.0 officiel, avec ses empreintes et certificats d’amorçage à jour. Dans le contrôle consigné, Defender détecte encore l’exécutable I2P et le ZIP officiels. Une empreinte identique à celle de l’éditeur ne prouve ni l’innocuité ni un faux positif. Une éventuelle exclusion locale ne concerne que le PC où elle est enregistrée ; le paquet public ne la configure pas. D’autres PC peuvent bloquer ces fichiers.

## Compatibilité de la signature Android

Le format des fichiers du portefeuille, les adresses et les pièces existantes ne changent pas. La sauvegarde chiffrée existante peut être restaurée dans la nouvelle application pour retrouver le même portefeuille. Le nœud Android 0.6.103 et le portefeuille 1.1.14 utilisent une nouvelle clé de signature de publication. Ils ne peuvent pas remplacer une installation signée avec une autre clé. Conservez l’ancienne application et ses données jusqu’à disposer d’une sauvegarde chiffrée du portefeuille et d’un moyen de restauration fonctionnel. Ne désinstallez pas l’ancienne application uniquement pour forcer l’installation.

<!-- /payment-policy-20261116 -->

Après une réponse de version valide, le nœud laisse au pair le temps d’envoyer son accusé de réception. Si deux connexions sortantes mènent au même nœud, il conserve un chemin disponible jusqu’à la synchronisation. Le diagnostic intégré accepte un bloc à preuve de travail valide avant l’arrivée de la preuve de connexion. Il vérifie ensuite les signatures des trois témoins, la transmission de cette preuve et sa conservation après redémarrage.
