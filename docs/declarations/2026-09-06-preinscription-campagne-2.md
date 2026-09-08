# Pré-inscription de la campagne 2 — extension arrière

## Motif et engagement

La campagne 1 a rendu 0/6. Nous avons décidé de continuer avec le même signal et la même grille, en étendant la fenêtre de données **vers le passé** avec les archives Binance publiques, plutôt que d'attendre le futur. Cette extension est décidée **après** un verdict, et l'histoire des marchés 2017-2024 est publique — aucun protocole n'efface ce que tout le monde sait.

Ce que notre protocole garantit :

- **L'impureté résiduelle, écrite noir sur blanc** : cette extension est décidée APRÈS un 0/6, et l'histoire des marchés 2017-2024 est publique — aucun protocole n'efface ce que tout le monde sait. Ce que le protocole garantit : zéro regard mécanique (aucune mesure, aucune passe, aucune visualisation sur les données nouvelles avant le tir), une borne mécanique, un tir unique. C'est le maximum d'honnêteté disponible sur du rétrospectif.
- zéro mesure, zéro passe, zéro visualisation sur les données nouvelles avant le tir.
- UN SEUL tir ; aucune sélection a posteriori.
- Le registre n'est pas touché par cette pré-inscription — le cran (0,003125) se paie au tir, pas à l'intention.

## Grille, signal et coût

- Grille v2, identique à la campagne 1 : hash `bb85fe3790ef720d`
- Signal : `creux_40` (achat de creux, même paramétrage)
- Coût de passage : fee 7,5

## La borne arrière : règle mécanique

Téléchargement mois par mois, **à reculons depuis 2024-09** (le bord actuel du magasin). À chaque mois M on compte les paires **mesurables** :

```
mesurable(paire, M) ⟺ l'archive du mois existe ET les heures de bougies vivantes
du mois ≥ (MIN_HEURES / MIN_JOURS) × jours(M)
```

(« vivante » = volume > 0, la définition du moteur : une bougie à volume nul est une bougie ABSENTE partout dans le système ; le comptage de la borne dit la même chose.)

La même densité de plancher que SP1 (8000 h / 540 j ≈ 14,8 h/jour), au prorata du mois ; un comptage de bougies, jamais une performance.

**Règle d'arrêt** : Le premier mois où le compte passe sous 60, ou bien où une ancre (BTC/ETH) n'est pas mesurable, arrête la marche. Le téléchargement EST le calcul de la borne : la règle s'arrête, personne ne choisit.

**Formule de `debut_ms`** : `debut_ms` de la campagne 2 = le premier milliseconde UTC du mois SUIVANT le mois d'arrêt. La borne obtenue est consignée ; ce calcul est mécanique, nul choix humain ne l'intervient.

## Fenêtre de données

De la borne mécanique au plus récent disponible au moment du tir — c'est-à-dire le rafraîchissement avant tir via le flux SP1 existant.

## Erratum du 2026-09-07 — le remplissage uniforme

_Ajout **additif** et **daté**, écrit AVANT toute mesure. Rien au-dessus n'est réécrit : le paragraphe « à reculons depuis 2024-09 » reste en place, l'historique git fait foi de l'antériorité de la règle ; cet erratum le corrige ici, en dessous._

**Le fait mesuré.** Le premier téléchargement réel (chronométrage borné à 2 mois) a écrit 235 couples (symbole, mois) de 2024-08 au manifeste : 72 paires déjà au magasin étendues d'un mois, et **163 symboles-îlots** (ex. ACAUSDT, ALPHAUSDT) qui n'existent au magasin QUE pour 2024-08. Une marche partant de la constante 2024-08 à reculons ne remplit jamais leur segment 2024-09 → 2026-08 : le bassin de candidats ne serait pas uniforme sur la fenêtre (~675 symboles éligibles côté archives, ~105 paires au magasin sur la partie récente), et la sélection top-60-par-volume du harnais verrait un univers artificiellement rétréci sur toute la partie récente — précisément le biais du survivant que SP10 répare.

**Archive == magasin, vérifié.** BTCUSDT 2024-10 : 44 640 bougies communes entre l'archive publique et le magasin constitué par l'API SP1, 0 différence sur o/h/l/c/v, 0 bougie exclusive de part et d'autre. `KlineStore.ecrire` déduplique par `open_time_ms` : repasser un mois déjà présent est un no-op sur des données identiques.

**Règle C15** — ce que la marche fait désormais :

1. Le mois de départ par défaut est le **DERNIER mois présent au magasin**, dérivé du magasin lui-même (le maximum des `open_time_ms` des ancres BTC/ETH, lu en UTC) ; aucune constante de départ ne subsiste dans le code. `--jusqua` reste disponible en explicite pour les tests et le chronométrage.
2. La marche traite **tous** les couples (symbole, mois) du mois de départ à reculons, **y compris ceux que le magasin SP1 tient déjà** : le magasin SP1 n'est ni spécial ni protégé. Le **manifeste** est la SEULE source d'idempotence — un couple qui y figure n'est jamais retéléchargé ; un couple qui en est absent l'est, même si le parquet porte déjà le mois.
3. La règle d'arrêt est **inchangée** : le premier mois où le compte de paires mesurables passe sous 60, ou bien où une ancre (BTC/ETH) n'est pas mesurable, arrête la marche ; `debut_ms` = premier milliseconde UTC du mois SUIVANT.

**Portée.** La règle de borne, la grille, le signal, le coût et la fenêtre du tir sont INCHANGÉS ; cet erratum renforce la garantie point-dans-le-temps sur le segment récent, il ne la relâche pas.

## La borne obtenue (factuel, ajouté après la marche)

La marche à reculons a tourné le 2026-09-07 (5 h 31, `scripts/etendre_magasin.py`,
commit `606ea6b`), depuis 2026-08 (dernier mois du magasin, dérivé des ancres) :

- **Mois d'arrêt : 2020-06 — 47 < 60 paires mesurables.** Le mois précédent franchi,
  2020-07, en comptait 64. Personne n'a choisi cette date : la règle s'est arrêtée seule.
- **`debut_ms` de la campagne 2 = 1593561600000** (premier ms UTC de 2020-07, soit
  2020-07-01T00:00:00Z) — la formule de la règle, appliquée.
- Couverture : 75 mois (2020-06 → 2026-08), 24 971 couples (symbole, mois), 669 symboles
  au magasin (délistées comprises), 3 checksums rejoués sur échantillon : conformes.
- Divergences archive/magasin : 109 bougies sur 78 couples, TOUTES en 2026-08 (1 à 3 par
  paire) — les dernières bougies du téléchargement API initial (arrêté le 31/08 à 16:18),
  encore en cours au moment de leur récupération ; vérifié contre l'API : les valeurs
  finalisées d'aujourd'hui sont identiques à l'archive. L'archive porte la version finale.
- Trous d'archives : 82, sur 3 symboles (CVCUSDT 2023-01→04, FTTUSDT 2022-12→2023-08,
  USDSUSDT 2020-07→2026-03). Vérifié contre l'API : ce sont des absences RÉELLES de marché
  (relistings le 2023-05-12, le 2023-09-22, et un autre jeton sous le symbole USDS le
  2026-04-09). Rien n'est comblé ; le moteur traite une bougie absente comme absente.
- Grilles v1 et v2, registre (3 lignes) : intacts au hash près. Aucune mesure de
  performance n'a été calculée sur les données nouvelles. Aucun tir n'est engagé.
