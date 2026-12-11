# Énergie Pricing · V5.8

Registre tarifaire Streamlit pour les offres d’électricité et de gaz destinées aux résidentiels et aux petits professionnels.

## V5.8

Dans **Marché et composantes**, saisissez les dates d’effet de la CTA et de la TVA par fluide. La CTA électricité utilise les sources de gestion, comptage et soutirage dans le barème TURPE et la FTA choisie par puissance dans chaque grille. La CTA gaz utilise les abonnements annuels avec RF, les taux de distribution et de transport et le coefficient de proportionnalité. Jusqu’à la prise d’effet des nouveaux barèmes, l’application conserve les anciennes valeurs configurées. Les formules se consultent dans les paramètres.

Le simulateur NPV accepte le point et la virgule et indique le champ ou la colonne à corriger. La marge brute est enregistrée par ligne à chaque sauvegarde de la grille, sous forme de coefficients utilisables pour différents profils de consommation. Les archives tarifaires des grilles indexées sont consultables depuis l’onglet Prix. En cas d’arrêt, l’indexation reprend les dates d’effet disponibles dans l’ordre.

Aucune migration PostgreSQL n’est nécessaire depuis la V5.7. Pour appliquer l’indexation même sans session Streamlit ouverte, planifiez `./.venv/bin/python indexation.py` sur l’hôte Streamlit avec sa `DATABASE_URL`.

## V5.7

La calculatrice affiche le TTC d’un abonnement et de deux prix de l’énergie pour le gaz ou l’électricité. Son détail indique le prix HTT, la CTA ou l’accise, le HTVA, le taux de TVA et le TTC. Marge et churn permet d’ajuster l’abonnement et l’énergie séparément. Les départs sont immédiats ou répartis uniformément sur 1 à 12 mois. Le résultat conserve le périmètre de la marge initiale, sous l’hypothèse des coûts saisis.

L’indexation vérifie les grilles commercialisées ou en portefeuille comportant un écart explicite au TRVe ou au PRVG du même fluide. À la date d’effet, elle applique l’écart aux prix variables HT de référence, conserve l’abonnement HTT et recalcule le TTC avec les barèmes datés. Une ligne HT de référence absente ou un barème TTC incomplet laisse la grille inchangée et apparaît dans le diagnostic. Les corrections de la référence à la même date sont prises en compte. Les prix sont historisés dans la fiche de la grille, onglet Prix.

La vérification s’exécute dans les pages du registre lorsque l’application est ouverte par un membre pricing ou administrateur. Pour une vérification automatique même sans session ouverte, planifiez la commande `./.venv/bin/python indexation.py` sur l’hôte Streamlit avec sa `DATABASE_URL`. Elle utilise la date de Paris et ne réapplique pas une référence déjà journalisée.

La marge brute annuelle par PDL déduit les coûts directs de fourniture et de réseau du chiffre d’affaires HTT. Le taux de marge brute divise cette marge par le chiffre d’affaires HTT. Aucune migration PostgreSQL n’est nécessaire depuis la V5.6.

## V5.6

Les formules sont détaillées dans deux onglets par fluide. La CTA électricité se saisit dans une matrice par puissance et FTA. Réfaction est retirée des paramètres de coûts fixes. Une ancienne valeur de réfaction est reprise comme rémunération fournisseur si celle-ci n’a jamais été saisie.

Le NPV permet d’ajuster les composantes, le réseau et les taxes dans un volet de simulation. Le tableau des canaux explique chaque champ au survol. La matrice de rentabilité transmet ses points numériques au menu natif du graphique. Les tarifs affichés suivent leur unité (0 décimale en €/an, 2 en €/MWh et 4 en €/kWh), en conservant la précision des données enregistrées.

Aucune migration PostgreSQL n’est nécessaire depuis la V5.5.

## V5.5

L’application affiche **Connexion** et **Créer un compte**. Le domaine exact `alterna-energie.fr` est contrôlé à l’inscription. Ce contrôle ne prouve pas l’accès à la boîte mail. Les inscriptions sont en attente d’approbation et reçoivent le rôle base. Les mots de passe sont hachés avec scrypt et les tentatives sont limitées dans PostgreSQL.

Depuis le dossier de l’application, avec `DATABASE_URL` configurée et les schémas déjà appliqués, créez le premier administrateur avec `./.venv/bin/python accounts.py votre-adresse@alterna-energie.fr`. Saisissez son mot de passe à l’invite. Cette même commande permet à un opérateur ayant accès à PostgreSQL de réinitialiser ce compte. Lancez ensuite Streamlit sans `PRICING_LOCAL_DEV` ni `PRICING_DEMO` pour voir le formulaire. L’administrateur approuve les demandes dans **Configuration → Gestion des comptes**.

Les comptes déjà créés via OIDC nécessitent un mot de passe défini par l’administrateur. Pour une instance partagée, utilisez HTTPS. Aucune migration PostgreSQL n’est nécessaire depuis la V5.4.

## V5.4

Le simulateur NPV calcule les coûts, le prix plancher, la rétention cumulée et la valeur par canal. Les poids d’acquisition saisis sont normalisés sur les canaux calculables. Les rétentions A2 et A3 s’appliquent aux survivants de l’année précédente. Un churn long terme de zéro ne permet pas de calculer la valeur terminale avec la formule fournie. Le modèle ne comprend pas de taux d’actualisation. Pour le gaz, la consommation proposée vient d’un profil Z2 lorsqu’il existe et le réseau proposé vient de la zone Z3.

Le moteur TTC ajoute la CTA au prix fixe annuel et l’accise au prix variable exprimé en €/MWh, puis applique la TVA de la part correspondante. Le prix variable utilisé pour la facture est le prix vendu, construit à partir de la référence et de la cible. Les tarifs historiques ne sont pas recalculés en masse. Les nouveaux enregistrements tarifaires utilisent le nouveau calcul. Les CTA sont à renseigner dans Paramètres → Formules de prix. Pour le gaz, la valeur attendue cumule transport et distribution.

## V5.3

Les profils et la nomenclature tarifaire ont des actions d’ajout, de modification et de suppression confirmée. La frise est filtrable par fluide et par tarif. Les deux matrices utilisent les mêmes sélecteurs de profils. La matrice de rentabilité bascule en tableau et exporte son graphique au format PNG. La carte B2C compte une offre dès qu’au moins une de ses grilles est active à la date du jour, puis distingue le sous-total commercialisé. Le simulateur fiscal a été retiré du menu.

Aucune migration PostgreSQL n’est nécessaire depuis la V5.2.

## V5.2

La matrice affiche les grilles calculables même si certaines sont écartées. Sous le graphique, le tableau des données écartées détaille l’offre, la grille, le profil, la ligne recherchée et les champs à vérifier.

La matrice se rend sous forme de graphique intégré, même quand aucun point n’est calculable. Les points affichés sont consultables dans un tableau sous le graphique.

## V5.1

La matrice de rentabilité brute précède la matrice concurrentielle. À la première ouverture d’Analyses & Positionnement, le catalogue de test est complété avec les coûts et barèmes nécessaires aux exemples. Les compléments fictifs sont enregistrés sur les grilles de test. L’application sélectionne par défaut les profils compatibles avec les références présentes. Les exemples électriques utilisent deux profils Base pour correspondre au TRVe fourni.

## V5.0

Dans Analyses & Positionnement → Matrice de rentabilité brute, sélectionnez jusqu’à deux profils par fluide et une date d’analyse. Chaque point représente une grille active pour un profil. L’abscisse indique l’écart en pourcentage entre les factures annuelles TTC de la grille et du TRVe ou du PRVG compatible. L’ordonnée indique la marge brute annuelle en euros. Les valeurs 0 % et 0 € délimitent les quatre quadrants.

Le carré distingue le premier profil et le triangle le second. Le rouge identifie l’électricité, le bleu le gaz, et la teinte claire les grilles en portefeuille. La matrice utilise les coûts de la grille, complétés par les barèmes datés lorsque les coûts de réseau sont manquants. Les profils super-creux ne sont pas proposés faute de référence compatible. Les grilles avec des tarifs ou des coûts de réseau incomplets sont comptées dans les données écartées.

Aucune migration PostgreSQL n’est nécessaire depuis la V4.9.

## V4.9

Les éditions individuelles et les modifications de masse modifient les grilles existantes et sont journalisées. La suppression d’une grille requiert une confirmation et retire ses rattachements du registre courant. Les listes sont triées par statut, fluide et tarif. Un clic sur un en-tête applique le tri croissant, le clic suivant le tri décroissant et le troisième restaure l’ordre par défaut. Les fins prévues dans moins d’un mois apparaissent en rouge.

Dans Paramètres → Formules de prix, sélectionnez le fluide et éditez la construction HTT, le calcul HTVA, le TTC et la marge brute, séparément pour l’abonnement et l’énergie. La marge brute annuelle additionne les contributions fixe et variable. Les expressions acceptent les variables documentées, les nombres, les parenthèses et les quatre opérations. Les grilles automatiques déjà enregistrées conservent leurs formules jusqu’à l’application explicite des règles actuelles.

Aucune migration PostgreSQL n’est nécessaire depuis la V4.8.

## V4.8

Les cartes B2C affichent les décomptes par fluide sur des fonds distincts. Le Sankey conserve les nœuds sans rattachement et permet de filtrer séparément les statuts à gauche et à droite.

Au premier lancement de cette version sur le registre principal, deux offres électricité dédiées au renouvellement sont ajoutées, pour Base et HP/HC. Leurs grilles sont en brouillon, avec les tarifs, le fournisseur et le GRD à compléter. Le registre de test isolé conserve ses propres offres. La création ne se répète pas à chaque lancement.

Dans le formulaire, le marqueur de renouvellement affiche les grilles rattachables sans imposer de statut, de dates ou de durée. Les barèmes existants et manquants sont visibles. En mode gaz avec prix HTT vendu saisi, le calcul du TTC utilise la TVA et ne requiert pas de barème de réseau. Construire le HTT à partir des coûts requiert les barèmes de réseau. Les grilles historiques peuvent conserver leur ancienne règle.

Aucune migration PostgreSQL n’est nécessaire depuis la V4.7.

## V4.7

La synthèse B2C affiche les décomptes par fluide à l’intérieur des cartes. Dans Analyses & Positionnement → Renouvellements, chaque ruban relie une grille d’origine à sa grille de destination. Les statuts sélectionnés filtrent les grilles d’origine. La largeur représente le nombre de grilles rattachées. Le formulaire de grille sépare les informations, les barèmes, la TVA, les coûts fixes, les coûts variables et les tarifs, avec jusqu’à trois champs par ligne.

Aucune migration PostgreSQL n’est nécessaire depuis la V4.6.

## V4.6

Le comparateur affiche l’ID Haugazel comme un texte. Les anciennes grilles peuvent être comparées avec un ID vide.

Pour les nouveaux calculs automatiques, l’abonnement et la part variable HTT incluent l’acheminement. En électricité, le calcul ajoute la CTA à l’abonnement et l’accise à l’énergie, puis applique la TVA. Pour le gaz, la TVA s’applique directement au HTT. Les taux configurables sont proposés à 20 % lors d’une première configuration. Les grilles publiées gardent leurs tarifs et leur mode de calcul historique. Pour reprendre une grille historique, choisissez les règles TTC actuelles et saisissez les nouveaux tarifs en HTT acheminement inclus.

La fiche Composantes indique le coût fixe, le coût variable total, le coût annuel, le prix plancher, la marge et la facture. Pour le gaz, elle permet de remplacer le taux ATRT de la zone par un taux pondéré pour le profil étudié. Renseignez les déductions de coût avec des valeurs négatives. La reconstitution des factures et des marges annuelles reste limitée aux lignes Base, HP/HC et gaz pour lesquelles une répartition de consommation est disponible. Les six prix TTC HSC se calculent séparément.

Aucune migration PostgreSQL n’est nécessaire depuis la V4.5.

## Données de test intégrées

Lancez l’application avec la commande habituelle `./.venv/bin/python -m streamlit run app.py`. Avec une base neuve et les schémas SQL appliqués, le registre charge automatiquement cinq offres fictives, quinze grilles, quatre profils types et des exemples de référentiels datés. Les dates sont calculées au moment du chargement.

Sur un registre déjà rempli, utilisez **Offres → Données de test → Ajouter les offres de test** pour ajouter le catalogue fictif aux offres existantes. Pour essayer les données dans un schéma séparé, utilisez `./.venv/bin/python demo.py`.

## V4.5

La carte des grilles actives détaille le total par fluide puis le sous-total commercialisé. La fiche de grille affiche l’ID Haugazel et les colonnes tarifaires renseignées. Modifier une grille publiée crée une nouvelle version liée à la précédente sans basculer automatiquement son statut. Les anciennes bascules restent lisibles dans les données déjà enregistrées. Les liens de renouvellement sont conservés.

Le référentiel proposé est le TRVe pour l’électricité et le PRVG pour le gaz. L’historique des référentiels se trouve sous leur graphique d’évolution, avec les actions de modification et de suppression sur la ligne de sélection.


Les grilles s’ouvrent en fiche modale depuis les listes, avec les onglets Prix, Informations et Composantes. Dans Grilles, cliquez sur un filtre affiché au-dessus de la liste pour le retirer. Les exports CSV, XLSX et PDF sont disponibles depuis Offres, Grilles et chaque référentiel gaz ou électricité. L’export des grilles suit les filtres et regroupe les lignes par offre.

La frise des grilles ouvre Analyses & positionnement. Elle distingue la commercialisation et la période de portefeuille, estimée en ajoutant la durée de l’offre à la fin de commercialisation. Quand aucune fin n’est renseignée, la frise utilise la date de bascule d’une remplaçante commerciale si elle existe. Une période sans fin connue est prolongée jusqu’au bord de la fenêtre. La frise affiche le jour courant et permet de choisir la fenêtre de temps. Aucune migration PostgreSQL n’est nécessaire depuis la V4.4.

## V4.4

Dans Marché & Référentiels, les rubriques Électricité et Gaz s’ouvrent sur le TRVe et le PRVG. Chaque composante possède sa propre saisie datée et une vue de son évolution en graphique ou tableau. Le calendrier garde son accès dédié.

Dans Grilles, le bouton Modifier ouvre le formulaire de grille. Un brouillon peut être modifié ou supprimé. Pour une grille publiée, les changements de tarifs ou de composantes passent par une nouvelle grille. Le bouton Modifier les composantes ouvre ce formulaire depuis la fiche. La section de saisie séparée des marges est retirée.

Une grille de renouvellement dure douze mois et entre en portefeuille. Sélectionnez les grilles admissibles du même fluide lors de sa création. Les rattachements sont enregistrés ensemble au moment de publier.

Aucune migration PostgreSQL n’est nécessaire depuis la V4.3.

## V4.3

Les valeurs de marché sont regroupées dans Marché & Référentiels → TRVe (électricité) et PRVG (gaz). Renseignez les coûts variables de fourniture, les barèmes de réseau et les accises avec leur date d’effet. Le TURPE est renseigné par puissance et plage. L’ATRT variable est renseigné en €/kWh par T1/T2 et zone, et l’ATRD en €/an et €/MWh par T1/T2.

Définissez les coûts fixes par fluide et les règles TTC dans Paramètres. À la création d’une grille, les composantes sont proposées à la date d’application. Pour le calcul automatique, saisissez les tarifs HTT ou cochez la construction du HTT à partir des composantes et d’une marge cible. Dans ce dernier mode, le coût de fourniture HTT par kWh est commun aux plages avant application des barèmes réseau et taxes. Le TTC manuel reste disponible, avec préremplissage facultatif depuis le TRVe ou le PRVG.

Les composantes d’une grille sont consultables dans sa fiche. Les nouveaux barèmes ne changent pas les tarifs déjà publiés. Cette mise à jour ne nécessite aucune migration depuis la V4.2.

## V4.2

Une grille peut rester en brouillon. Une remplaçante n’affecte la grille précédente qu’après publication, selon sa date d’application. La fiche de grille affiche Informations, Prix et Composantes, dont la marge. Depuis une offre, une grille s’ouvre en fiche modale.

Dans Paramètres → Composantes par défaut et Coûts fixes, définissez les valeurs proposées à la création. Le TTC électrique se calcule à partir des prix HTT, du réseau, de la CTA, de l’accise et de la TVA configurée. Pour HSC, renseignez le TURPE par plage. Le gaz conserve la saisie manuelle du TTC. Les modifications groupées des composantes s’appliquent aux lignes filtrées et créent de nouvelles grilles.

Marge et churn sépare les impacts des départs, de la variation de prix et des coûts variables. La marge de départ est contributive, avant charges fixes du portefeuille. Le modèle prend en compte le mois de départ et répartit uniformément la consommation sur douze mois.

## V4.1

La Synthèse B2C compte les offres et grilles actives et les échéances sous 30 jours. Choisissez un profil par fluide pour comparer le positionnement TTC et la marge médiane estimée en €/MWh. Définissez le seuil dans Paramètres → Seuil de marge. Les grilles sans tarifs ou coûts exploitables sont écartées du calcul, avec la couverture indiquée.

Le catalogue électrique propose HSC avec trois plages en été et trois en hiver. La grille accepte la saisie HTT et TTC des six plages, les comparaisons tarifaires et les exports. Les simulations de facture n’utilisent pas HSC tant qu’une répartition sur les six plages n’est pas disponible.

La TVA reste dans les paramètres de calcul et les simulations fiscales. Le coût de gestion, le bad debt et son investissement se gèrent dans Paramètres → Coûts fixes. L’historique des grilles reste consultable depuis leurs versions. Dans Marché & Référentiels, chaque formulaire d’ajout s’ouvre sur demande.

## V4.0

Le crayon crée une nouvelle grille, avec un nom proposé en v2, v3, etc. Les tarifs et l’indexation de l’ancienne sont conservés. Quand son remplacement commercial prend effet, elle passe en portefeuille. Les anciens statuts sont traduits à la lecture. Chaque offre présente les indexations de ses grilles et le champ Marché propose Française et Coin.

Une offre réservée au renouvellement reste en portefeuille. Plusieurs grilles peuvent pointer vers la même grille de renouvellement. Chaque période dure douze mois. Créez et validez la grille suivante à l’échéance pour appliquer un nouveau prix. Une grille qui pointe vers un renouvellement ne reçoit pas de remplaçante commerciale.

Configurez le TURPE par puissance, le taux de CTA sur la part fixe, l’accise par fluide et la capacité dans Paramètres → Barèmes communs. À la création d’une grille, la date d’application choisit les barèmes par défaut. Vous pouvez choisir une date de barème différente pour cette grille. Les montants sélectionnés sont conservés avec elle. Le calcul du TTC exige les barèmes TURPE et accise électricité et une ligne TURPE pour chaque puissance saisie.

## V3.9

À la première ouverture de Marché & Référentiels ou Analyses, l’application importe les dates TRVe et PRVG disponibles dans les CSV fournis. Le lot conserve les dates déjà présentes et ne se rejoue pas. Les montants des CSV sont repris en TTC. Les colonnes HT, fourchettes et cellules absentes restent vides. Dans le TRVe, la première paire 9 kVA est retenue. La seconde paire portant le même intitulé ne peut pas être affectée à une puissance sans confirmation.

Les barres Offres et Grilles sont sélectionnables sur toute leur surface hors boutons d’action. La sélection est surlignée. L’onglet Versions permet aussi d’ouvrir une version de remplacement liée.

## V3.8

Les graphiques d’abonnement et de consommation sont séparés. Ils utilisent les dates des événements tarifaires et actualisent leurs données après enregistrement. Leur amplitude minimale est de 5 €/an pour l’abonnement et de 0,005 €/kWh pour l’énergie, soit 5 €/MWh. L’écart à l’indice se saisit en pourcentage signé avec un choix TRVe ou PRVG.

Le calendrier affiche un point par échéance, y compris lorsque plusieurs tombent le même jour. L’icône calendrier permet de choisir le premier des deux mois.

## V3.7

Réutilisez le schéma PostgreSQL V3. Dans Grilles, sélectionnez une version pour afficher le détail sous la liste. Une grille peut être liée à une grille de remplacement et à une grille de renouvellement distinctes. Les anciens tarifs restent disponibles depuis les versions antérieures. L’évolution utilise les dates d’enregistrement, avec une amplitude minimale de 5 €/an pour l’abonnement et de 0,005 €/kWh pour l’énergie.

Le calendrier présente le mois choisi et le suivant. L’export PDF privilégie les colonnes tarifaires et utilise une pagination verticale.

**Prix et churn** calcule l’écart de marge sur douze mois à partir du parc, du prix HTT, du volume annuel moyen, de la marge initiale par MWh, de la hausse de prix et du churn. Les coûts sont constants et les départs interviennent au début du scénario.

## V3.6

Réutilisez le schéma PostgreSQL V3 et installez les dépendances depuis le dossier V3.6. ReportLab est utilisé pour les exports PDF.

L’onglet Offres affiche les compteurs par statut et les versions dans une barre dépliable. L’onglet Grilles permet de créer une grille, filtrer la liste, ouvrir les tarifs et les marges, et suivre le prix par puissance ou zone avec deux axes. Saisissez au moins un tarif. Les champs laissés vides restent non renseignés. Les analyses de facture exigent une ligne complète dans la base fiscale choisie.

Le calendrier annuel affiche les échéances réglementaires et la date de fin associée à chaque offre dans le catalogue. La suppression d’une référence la retire des calculs et conserve le journal.

Le simulateur Gaz et churn estime le résultat opérationnel sur douze mois à partir du coût d’achat et des effectifs par ligne. Les départs sont supposés intervenir en début de période et les tarifs de vente restent fixes.

## V3.5

La V3.5 réutilise le schéma PostgreSQL V3. Les références TRVe et PRVG s’ouvrent en lecture. Le crayon active la modification et l’enregistrement crée une révision. Les courbes utilisent les valeurs enregistrées par date d’effet, par option et, pour le TRVe, par puissance.

La liste des offres montre les versions de grille, leurs statuts et leurs dates. Ouvrez l’onglet **Grilles** pour consulter les tarifs et les exporter.

L’évolution du TRVe utilise automatiquement la référence la plus récente déjà en vigueur. Le reverse pricing calcule les prix et les marges sans taxe.

## V3.4

La V3.4 réutilise le schéma PostgreSQL V3. Les références TRVe s’enregistrent avec leur date d’effet et les prix TTC renseignés. Le bouton Source ouvre le lien associé à la référence ou, par défaut, le barème de la CRE. L’historique permet de consulter les tarifs de chaque révision.

Dans les modifications de masse, sélectionnez les grilles, le champ et les tarifs, puis prévisualisez les changements avant leur application. Les modifications portent sur les grilles. Le menu Exporter au-dessus du tableau propose Excel et CSV.

Pour une échéance récurrente, indiquez une date d’origine et un intervalle en semaines, mois ou années. Pour les mois plus courts, le dernier jour du mois est retenu et la date d’origine reste la référence pour les occurrences suivantes.

## V3.3

La V3.3 réutilise la base et le schéma V3. Dans le pivot, les deux simulations sont saisies séparément ou préremplies depuis une grille. La consommation étudiée définit la plage du graphique à ±50 %. À zéro, la plage va de 0 à 1 MWh. Les profils hors plage restent visibles dans le tableau.

Dans le reverse pricing, la marge cible est une réserve annuelle sur le budget TTC. À défaut de prix verrouillé, la part affectée à l’abonnement détermine la répartition du budget restant. En HP/HC, le prix HC est saisi directement et le coût des heures creuses est retranché avant le calcul du prix HP ou de l’abonnement.

## TTC électricité en V3.2

Dans **Paramètres → Calcul TTC électricité**, renseignez le TURPE fixe et la CTA en €/an, les TURPE variables Base, HP et HC et l’accise en €/MWh, puis les taux séparés de TVA abonnement et énergie. Vous pouvez retirer une composante du total et définir l’assiette de TVA séparément pour chaque partie.

Dans une grille d’électricité, choisissez **Saisie manuelle** pour renseigner le TTC directement, ou **Calcul automatique** pour saisir la fourniture et l’abonnement HTT avant réseau et prélèvements. Avec toutes les composantes et assiettes activées, les formules sont les suivantes.

- Abonnement TTC annuel = (abonnement HTT + TURPE fixe + CTA) × (1 + taux de TVA abonnement / 100).
- Énergie TTC par kWh = (fourniture HTT par kWh + TURPE variable par MWh / 1 000 + accise par MWh / 1 000) × (1 + taux de TVA énergie / 100).

Le mode calculé permet de modifier les deux taux sur la grille et de vérifier le résultat avec **Calculer un aperçu**. Les valeurs et assiettes sont conservées avec chaque version. Pour reprendre les paramètres actuels, ouvrez la grille en modification et sélectionnez **Utiliser les règles TTC actuelles des paramètres**. Le tarif TTC est calculé à six décimales, puis recalculé lors d’une modification groupée de son HTT. Les grilles existantes conservent leur mode et leurs prix.

Depuis la V3 ou la V3.1, conservez le même `DATABASE_URL` et relancez Streamlit depuis le nouveau dossier. Le schéma PostgreSQL V3 suffit.

## Mettre à jour depuis la V3

Décompressez la V3.1, réutilisez le même `DATABASE_URL`, installez les dépendances et relancez Streamlit depuis le nouveau dossier. La V3.1 utilise le schéma V3 existant. Les anciennes références TRVe et PRVG restent disponibles dans les simulations et les comparaisons.

- **TRVe** · une grille par date d’effet avec les puissances Base et HP/HC. Chaque ligne renseignée comporte l’abonnement HTT/TTC, le kWh Base ou les deux prix HP et HC. Les lignes absentes du référentiel peuvent rester vides.
- **PRVG** · pour T1 et T2, renseignez les abonnements et les prix moyens au kWh HT/TTC. Les valeurs basses et hautes sont facultatives. La matrice de positionnement utilise le prix moyen TTC.
- **Synthèse B2C** · la prochaine date d’effet du calendrier affiche tous ses événements et le délai en jours calendaires.
- **Modifications de masse** · ciblez les options et puissances ou zones. Choisissez une variation en pourcentage, un écart absolu signé ou le remplacement d’un prix. Les modes absolus utilisent une seule unité à la fois, en €/an ou €/kWh.

## Mettre à jour depuis la V2

Arrêtez Streamlit avec Ctrl+C, décompressez la V3 dans un nouveau dossier et ouvrez-y un terminal. Réutilisez le même `DATABASE_URL`. Si votre base est celle de l’installation locale, utilisez `export DATABASE_URL="postgresql:///energie_pricing"`.

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt &&
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schema_v3.sql &&
./.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

La migration V3 ajoute les tables du portefeuille, du calendrier, des référentiels et des paramètres. Les offres, profils et historiques se retrouvent dans la même base. Les anciennes grilles mono-option restent accessibles avec leurs tarifs et leur historique. Pour les compléter, modifiez-les et renseignez les cellules manquantes. Vous pouvez aussi les conserver et créer une nouvelle version complète. Elles ne sont pas fusionnées automatiquement, car les dates, les statuts et les versions peuvent différer.

## Première installation

Préparez une instance PostgreSQL et une base dédiée, installez `psql` et définissez `DATABASE_URL`. Exécutez `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schema.sql`, puis `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schema_v2.sql` et enfin `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schema_v3.sql`. Pour une mise à jour depuis la V1, appliquez les schémas V2 et V3. Sous Windows, le Python du venv se trouve dans `.venv\Scripts\python.exe`.

Ouvrez http://127.0.0.1:8501 après avoir lancé Streamlit.

## Utilisation

- **Vue d’ensemble** affiche les indicateurs du portefeuille et les marges. Une grille est active si son statut est en commercialisation ou en application. Pour la marge, saisissez les revenus et coûts HT, théoriques et réalisés, par grille. Utilisez le même libellé de période pour les consolider.
- **Offres & grilles** affiche une ligne par offre, triée par statut puis par fluide. Cliquez sur son nom pour déplier les grilles. Le statut affiché est celui de la grille prioritaire selon ce même ordre de statut, puis selon la date de début la plus récente. La date de fin provient de cette grille. Les actions à droite permettent de modifier, dupliquer et supprimer.
- Une **grille** est une version complète de l’offre. Pour l’électricité, elle regroupe Base et HP/HC avec 3, 6, 9, 12, 15, 18, 24, 30 et 36 kVA. Pour le gaz, elle regroupe T1 sur Z1–Z3 et T2 sur Z1–Z6. La duplication préremplit les tarifs, laisse les marges vides et relie la grille à sa précédente.
- **Comparateur de grilles** affiche les écarts de deux grilles par option et puissance ou zone. **Modifications de masse** applique les changements à la sélection. Avec un filtre d’option, la variation de prix porte sur les lignes de cette option. Les dates et le statut concernent la grille entière. Les tableaux proposent la copie TSV et les exports XLSX et CSV.
- **Historique** conserve les états enregistrés et affiche l’évolution d’un tarif ou les écarts entre révisions. **Profils clients** permet de créer ou modifier une consommation annuelle en MWh, son option, sa zone ou puissance et sa part HC applicable.
- **Simulateur** compare la grille de départ, jusqu’à cinq propositions et, au besoin, une autre grille. Pour chaque proposition, réglez l’abonnement et les prix par kWh, HTT ou TTC. Les courbes représentent la facture annuelle en euros selon la consommation en MWh. Les profils peuvent être placés sur les courbes pour l’option et la puissance ou zone sélectionnées. En HP/HC, chaque part HC sélectionnée a ses propres courbes. Les simulations laissent les grilles enregistrées intactes.

## Architecture et accès

Le métier est dans `domain.py` et `pricing.py`, la persistance dans `repository.py` et `profiles_repository.py` et l’interface dans `app.py`, `ui_v2.py` et `theme.py`. Les migrations sont transactionnelles et réexécutables.

Le portail Sites distribue le projet. L’application tourne sur votre poste ou sur un serveur Python disposant d’une connexion PostgreSQL. Pour appliquer le principe du moindre privilège, appliquez les migrations avec un rôle distinct et attribuez au rôle applicatif SELECT, INSERT et UPDATE sur `offers` et `customer_profiles`, SELECT et INSERT sur `offer_history`, ainsi que USAGE sur la séquence d’identité du journal. Pour déployer l’application en réseau, utilisez le contrôle d’accès de votre hébergement. Gardez l’URI PostgreSQL en dehors du dépôt.

## Analyses et pilotage V3

Le rôle applicatif doit disposer de SELECT, INSERT, UPDATE sur `workspace_data`, de SELECT et INSERT sur `workspace_history` et d’USAGE sur la séquence d’identité du journal.

- **Offres & grilles** · personnalisez les colonnes. La fiche donne accès aux grilles, à l’évolution des prix et aux marges saisies. L’onglet Composantes enregistre les coûts fixes en €/an, les coûts variables en €/MWh et les taxes par ligne tarifaire. Les quatre coûts fixes initialisés correspondent aux montants fournis dans le cahier des charges et peuvent être modifiés.
- **Simulateurs** · quatre onglets pour le pivot, les taxes, le reverse pricing et le TRVe. La sensibilité reconstruit le TTC par assiette à partir du HTT, des prélèvements fixes et variables et de la TVA. La marge correspond au revenu hors prélèvements et TVA moins les coûts saisis. Le scénario répartit l’écart TTC entre le client et le fournisseur et signale tout écart de base avec le TTC de la grille. Le reverse pricing donne deux plafonds conditionnels. La projection TRVe applique les variations saisies aux tarifs des grilles sélectionnées. La marge estimée est disponible quand les composantes de la ligne sont renseignées.
- **Marché & Référentiels** · saisissez des valeurs datées et leur source pour TRVe, PRVG, CEE, garantie capacité, taxes et TURPE. Le calendrier réglementaire repose sur vos événements datés et sourcés. Les référentiels et le calendrier sont saisis manuellement.
- **Portefeuille Clients** · saisissez vos volumes, contrats actifs et résiliations par offre et mois. Les graphiques se découpent par offre, fluide ou clientèle. L’historique conserve les révisions des relevés.
- **Analyses & Positionnement** · la matrice rapporte la facture annuelle TTC au TRVe pour l’électricité (rouge) et au PRVG pour le gaz (bleu). Les deux comparaisons utilisent une même consommation et la puissance ou zone du référentiel. La heatmap affiche les tarifs par puissance. Les contrôles signalent les tarifs décroissants entre paliers successifs, selon l’option et le fluide.
- **Paramètres** · gérez les profils et la nomenclature. Les ajouts s’appliquent aux nouvelles grilles. Une valeur utilisée par une offre, une grille ou un profil doit être libérée avant renommage ou suppression.
