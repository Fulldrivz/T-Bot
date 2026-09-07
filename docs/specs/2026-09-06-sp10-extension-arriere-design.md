# SP10 — L'extension arrière data-only : l'univers point-dans-le-temps

## 1. Pourquoi ce document existe

La campagne 1 a rendu 0/6 (résultat final, registre 3 lignes). Le propriétaire a choisi
la continuation 1 (« plus de données, MÊME grille ») puis son accélération défendable
(2026-09-06) : **étendre la fenêtre vers le PASSÉ** avec des données jamais touchées par
le projet, plutôt qu'attendre le futur. Binance publie ses archives klines publiques
(`data.binance.vision`, fichiers mensuels 1m, **paires délistées conservées** — vérifié :
BTCUSDT remonte à 2017-12, MIRUSDT/ANCUSDT délistées y sont). La campagne 2 sera le
dernier verdict lisible du registre (α = 0,003125).

**Les deux pièges nommés avant de commencer** :
- **Le biais du survivant.** Le magasin actuel (105 paires) a été constitué en 2026 parmi
  les paires listées en 2026. Tester un signal d'ACHAT DE CREUX sur le passé avec les
  seules survivantes est positivement biaisé par construction — les creux qui sont morts
  manquent. La réparation est l'objet central de SP10 : reconstruire l'univers
  point-dans-le-temps, délistées comprises.
- **Le choix de régime.** Choisir la date de départ à la main, c'est choisir le bull 2021
  ou le crash 2022, donc le verdict. La borne arrière est une RÈGLE qui s'arrête toute
  seule (§3), décidée et pré-inscrite avant le premier octet téléchargé.

**L'impureté résiduelle, écrite noir sur blanc** : cette extension est décidée APRÈS un
0/6, et l'histoire des marchés 2017-2024 est publique — aucun protocole n'efface ce que
tout le monde sait. Ce que le protocole garantit : zéro regard mécanique (aucune mesure,
aucune passe, aucune visualisation sur les données nouvelles avant le tir), une borne
mécanique, un tir unique. C'est le maximum d'honnêteté disponible sur du rétrospectif.

## 2. L'univers point-dans-le-temps

- Énumération de TOUS les symboles spot du bucket d'archives (délistées comprises).
- **Le filtre d'éligibilité réplique SP1 à l'identique, verbatim de
  `tbot/data/universe.py`** : quote USDT ; exclusion `STABLES` = {USDCUSDT, FDUSDUSDT,
  TUSDUSDT, BUSDUSDT, DAIUSDT, USDPUSDT, EURUSDT, AEURUSDT} ; exclusion
  `SUFFIXES_LEVIER` = (UPUSDT, DOWNUSDT, BULLUSDT, BEARUSDT) ; ancres obligatoires
  BTCUSDT et ETHUSDT. Le filtre est par NOM, donc invariant dans le temps — il
  s'applique au passé sans adaptation.
- La sélection top-60-par-volume-du-train reste celle du harnais, fold par fold, sur
  l'univers complet de l'époque — AUCUN nouveau code de sélection.

## 3. La borne arrière : la marche à reculons qui s'arrête toute seule

Téléchargement mois par mois, **à reculons depuis 2024-09** (le bord actuel du magasin).
À chaque mois M on compte les paires **mesurables** :

    mesurable(paire, M) ⟺ l'archive du mois existe ET les heures de bougies vivantes
    du mois ≥ (MIN_HEURES / MIN_JOURS) × jours(M)

(« vivante » = volume > 0, la définition du moteur : une bougie à volume nul est une
bougie ABSENTE partout dans le système ; le comptage de la borne dit la même chose.)

— la même densité de plancher que SP1 (8000 h / 540 j ≈ 14,8 h/jour), au prorata du
mois ; un comptage de bougies, jamais une performance. **Le premier mois où le compte
passe sous 60, ou bien où une ancre (BTC/ETH) n'est pas mesurable, arrête la marche** ;
`debut_ms` de la campagne 2 = le premier instant du mois SUIVANT. Le téléchargement EST
le calcul de la borne : la règle s'arrête, personne ne choisit. La borne obtenue est
consignée (journal + document de pré-inscription complété d'une ligne factuelle).

**Erratum du 2026-09-07 (ruling C15, le remplissage uniforme)** : la marche part du
DERNIER mois présent au magasin — dérivé des ancres, plus aucune constante — et repasse
sur tous les couples (symbole, mois) que le magasin SP1 tient déjà, le manifeste faisant
seul l'idempotence, sans quoi les 163 symboles-îlots découverts au premier run réel
n'auraient jamais reçu leur segment 2024-09 → 2026-08 et le bassin de candidats ne serait
pas uniforme sur la fenêtre ; la règle d'arrêt ci-dessus, elle, est inchangée.

## 4. L'acquisition

- **Archives d'abord** : zips mensuels 1m + vérification `.CHECKSUM` (SHA-256 publié),
  décompression en flux, écriture dans le MÊME magasin (`KlineStore`, format
  `PAIRE_USDT.parquet`), les 105 paires actuelles étendues comme les autres. Reprise
  idempotente (un mois déjà écrit ne se retélécharge pas). TLS jamais désactivé.
- **L'API existante en secours SEULEMENT** : combler les trous que le contrôle
  d'intégrité nomme (mois absent des archives mais couvert par l'API).
- **Contrôles d'intégrité, licites et suffisants** : monotonie des horodatages,
  couverture par mois, rapport de qualité étendu (même format que SP1). Aucune
  statistique de rendement nulle part.
- Volume estimé : ~300-400 symboles × ~0,5 Mo/paire-mois ≈ 4-6 Go (magasin actuel
  1,2 Go ; disque 38 Gi libres).

## 5. La pré-inscription — commitée AVANT le premier octet

`docs/declarations/2026-09-06-preinscription-campagne-2.md`, épinglée par test
(existence + phrases-clés, comme le §2 de l'amendement) :
- la règle de borne du §3, verbatim ;
- la fenêtre : « de la borne mécanique au plus récent disponible au moment du tir »
  (le rafraîchissement avant tir passe par le flux SP1 existant) ;
- MÊME grille v2 (`bb85fe3790ef720d`), même signal `creux_40`, même coût (fee 7,5) ;
- l'engagement : zéro mesure, zéro passe, zéro visualisation sur les données nouvelles
  avant le tir ; UN SEUL tir ;
- l'impureté résiduelle du §1, reproduite ;
- le registre n'est PAS touché par la pré-inscription — le cran (0,003125) se paie au
  tir, pas à l'intention.

## 6. Les deux seules retouches de code hors acquisition

1. **Les marchés en flux dans le lanceur** : `lancer_campagne` précalcule aujourd'hui
   tous les marchés en amont (~100,9 Mo/fold — dette notée depuis SP4, tenable jusqu'à
   ~19 folds). La fenêtre étendue en produira ~60-80 : le précalcul passe PAR FOLD
   (l'orchestrateur consomme déjà fold par fold), résultats bit-identiques prouvés par
   test sur la fenêtre courte.
2. **Le test « délistée en plein fold »** : une position ouverte quand la paire meurt —
   le moteur traite déjà les bougies absentes (mark au dernier prix vivant, clôture à la
   dernière barre atteinte), mais ce chemin n'a jamais été exercé par un magasin de
   survivantes. On l'épingle par un test AVANT qu'il serve en campagne.

Vérifié en amont (2026-09-06, aucune retouche nécessaire) : la garde de réserve est
asymétrique (un gel arrêté avant la frontière reste licite quand `fin_ms` avance) ;
rien n'oppose `debut_ms` ; `hash_donnees` est CONSIGNÉ par ligne de registre mais
épinglé nulle part contre le gel — l'extension du magasin ne trébuche sur aucune garde,
et ce fait est un choix : le verdict nomme ses données, il ne fige pas le magasin.

## 7. Ce que SP10 ne fait pas

Pas de tir (le moment reste une décision séparée du propriétaire) ; aucun rendement
calculé ; aucune retouche aux barres, à la grille, au signal ; pas d'autres exchanges ;
pas de timeframe plus fin ; la réserve scellée reste scellée.

## 8. Critère de fin de lot

- [ ] `pytest -q` vert ; ruff ; `check_limits.py tbot` ET `scripts` à 0 (deux invocations).
- [ ] Pré-inscription commitée AVANT tout téléchargement massif, épinglée par test.
- [ ] Magasin étendu : univers point-dans-le-temps (délistées comprises), checksums
      vérifiés, rapport de qualité étendu, reprise idempotente prouvée.
- [ ] Borne arrière calculée par la marche, consignée (mois, compte de paires au mois
      d'arrêt), `debut_ms` de campagne 2 dérivé mécaniquement.
- [ ] Marchés en flux : bit-identique sur la fenêtre courte, mémoire bornée par fold.
- [ ] Test délistée-en-plein-fold vert.
- [ ] Artefacts antérieurs intacts au hash près (grilles v1/v2, registre 3 lignes —
      inchangé, la pré-inscription n'y écrit pas).
