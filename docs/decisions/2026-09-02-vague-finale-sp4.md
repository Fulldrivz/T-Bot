# Vague finale SP4 — arbitrages du contrôleur (source : revue-finale.json, 30 agents, 0 erreur)

## À CORRIGER (un commit par thème, ordre imposé)

**W1 — Le json porte la décomposition (grave confirmé 3/3).** Par (signal, variante) : edges PAR
FOLD, n_trades PAR FOLD, trades PAR PAIRE, jours distincts avec trade. Le panel a dû RE-EXÉCUTER
un fold pour décomposer la seule cellule positive (3 paires, ~30 jours, corr +0,92) — un artefact
de décision doit être auditable sans re-calcul.

**W2 — Le verdict impute les critères échoués (moyen confirmé).** Chaque représentant liste
NOMMÉMENT ses barres manquées avec l'écart (« edge 0,311 < 0,5 : manque 0,189 pt ; médiane
14 < 30 : manque 16 »). La docstring le promettait déjà.

**W3 — Le livrable porte son identité et ne s'écrase pas (grave confirmé).** Nom versionné
(fenêtre + hash_gel court + n° de passe), en-tête avec fenêtre exacte, hash_gel, k_max, SHA git
+ propreté de l'arbre. Refus d'écraser un existant. (Le miroir exact du constat SP3 sur
campagne_<hash>.md.)

**W4 — R aligné à 60 partout + k_max consigné (moyen confirmé ×3 dimensions).**
FENETRE_RECORD_JOURS de la campagne : 90 → 60. Le signal MESURABLE est le signal DÉPLOYABLE, ou la
passe ne mesure rien : dans un train de 90 j on ne peut pas jouer ET avoir 90 j d'historique clos.
Écart à la spec §4 documenté avec la mesure du panel (R=90 : 30/450 jours tirés, 2 folds à zéro ;
R=60 : 37/450). GEOMETRIE consigne k_max.

**W5 — Fermer sqlite avant rmtree (moyen confirmé, cause du résidu réel).** Ledger/Journal
obtiennent un close() (ou context manager), mesurer_couple ferme avant suppression. Le
journal.sqlite-journal orphelin observé en réel est la preuve.

**W6 — Les constantes gelées épinglées par tests (moyen confirmé, mutation k=3→24 passait).**
Tests verbatim : 0,5 / 30 / 0,20 / spread 7,0 / percentile 1,0 / k=3 / R=60 / minimum_obs=1000.

**W7 — Mineurs confirmés, un commit :** ORDER BY (ou tri explicite) avant la somme des edges
(déterminisme de principe, pas seulement de fait) ; exception dédiée SeuilNonMesurable(ValueError)
dans seuils.py remplaçant la correspondance de texte ; croisement ResultatFold vs ledger
(n_trades) en assertion de cohérence dans mesurer_couple ; constante LOOKBACK_MAX_MINUTES=10080
documentée + garde dans le gabarit ; colonne « Folds » remplacée par « Folds avec trade ».

**W8 — Les rulings conditionnels survivent dans le code (base factuelle confirmée).** Docstring de
heures_favorables : « si ce signal arme une campagne, exclure d'abord les observations dont le
délai réel dépasse horizon + 5 min (ruling SP4, réserve t.1-2) ». Docstring de fabrique_du_fold :
« si fade_de_spike arme une campagne, le pré-filtre de mesurabilité doit s'appliquer au chemin de
campagne d'abord (ruling SP4) ».

## PARQUÉ avec ruling

- Univers de sélection (volume jours 30-60) ≠ déploiement (jours 60-90) : INHÉRENT à la mesure
  dans le train — utiliser le volume 60-90 chevaucherait le jeu. Mitigé par W3/W4 (k_max et
  fenêtre consignés) + une note dans l'en-tête du .md. La campagne reste l'arbitre.
- JournalSature 2 (campagne) vs 3 (passe) : documenté des deux côtés, sémantiques différentes.
- Critère de concentration aveugle à la concentration PAR PAIRE : critère gelé de la spec ; W1
  rend la concentration par paire VISIBLE ; toute révision du critère = passe n°2 déclarée.
- « +0,311 sous la MDE » : PAS un défaut de code (réfuté 2-1 sur le mécanisme — la porte à 0,5 est
  PLUS sévère que la détection) ; l'arithmétique (t=1,39, IC [−0,13;+0,75]) entre au rapport final
  au propriétaire comme lecture du résultat.
- Invocation du plan (`mesurer_signaux.py` nu) ≠ CLI réelle (--debut/--fin requis) : le plan est
  l'histoire, le .md réel documente la vraie commande. Différé.
