#!/usr/bin/env python3
"""Les refus qui precedent tout calcul de campagne, et l'identite du run.

Separe du lanceur parce que ces gardes doivent etre lisibles SANS lire les neuf etapes :
ce sont elles qui rendent contraignantes les regles que le markdown ne contraint pas —
grille gelee confrontee au registre, budget de multiplicite, frontiere de reserve — et
c'est leur position AVANT `campagne.executer` qui compte autant que leur contenu.

Aucune n'ecrit quoi que ce soit. Elles levent, ou elles rendent la valeur qui permet de
continuer.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.validation.folds import JOUR_MS, Fold  # noqa: E402
from tbot.validation.registre import Registre  # noqa: E402

CAMPAGNES_MAX = 3
RESERVE_JOURS = 180
"""Tranche scellee du S9, identique au defaut de `folds.decouper` : c'est elle que la garde
de frontiere oppose a l'ancre consignee au gel."""


class _RegistreDeReference:
    """Registre fictif de N lignes, sans fichier : il INTERROGE `Registre.alpha_disponible`
    au lieu d'en recopier la formule, pour que le plancher suive toute revision du budget de
    `registre.py` au lieu de diverger le jour ou l'une des deux copies bouge."""

    def __init__(self, lignes: int) -> None:
        self._lignes = [None] * lignes

    def campagnes(self) -> list:
        return self._lignes


ALPHA_PLANCHER = Registre.alpha_disponible(_RegistreDeReference(CAMPAGNES_MAX))
"""Budget restant a la CAMPAGNES_MAX-ieme campagne, LU du registre. Un cran se paie a la LIGNE,
gels compris : apres la declaration de gel et CAMPAGNES_MAX - 1 verdicts il reste exactement
cette valeur, et en dessous la suivante serait une variante de plus, pas une campagne.
Corollaire : une continuation qui RE-GELE consomme un cran, il n'en reste alors que deux."""

def verifier_la_reserve(grille: dict, fin_ms: int, reserve_jours: int = RESERVE_JOURS) -> int:
    """Refuse si la fenetre du lanceur MORD la frontiere de reserve consignee au gel.

    Deux ancres coexistaient sans se parler : `tronquer_hors_reserve` coupe a
    `dernier_ts_de_la_paire - 180 j`, `folds.decouper` a `--fin-ms - 180 j`. La condition
    d'incoherence est exactement « une paire cote au-dela de `--fin-ms` » : tout `--fin-ms`
    inferieur au dernier horodatage d'une paire fait mesurer le gel dans la tranche que les
    folds tiennent pour scellee — et la garantie que `tronquer_hors_reserve` existe pour
    porter (« un gel qui a vu la reserve est un mensonge ex-ante qu'aucun verdict ulterieur
    ne rattrape ») est annulee sans qu'aucune sortie ne le signale.

    La provenance du gel consigne son ancre GLOBALE ; on la compare ici a celle des folds.
    Le sens du refus est asymetrique et voulu : un gel qui s'arrete AVANT la frontiere des
    folds est conservateur (il a vu moins que ce qu'il pouvait), l'inverse est le mensonge.
    """
    provenance = grille.get("provenance")
    if not provenance:
        raise ValueError(
            "grille gelee sans provenance : impossible de verifier que le gel n'a pas vu la "
            "reserve du lanceur — relancer la passe de mesure et re-geler")
    frontiere_gel = int(provenance["frontiere_reserve_ms"])
    frontiere_folds = fin_ms - reserve_jours * JOUR_MS
    if frontiere_gel > frontiere_folds:
        raise ValueError(
            f"la fenetre du lanceur mord la frontiere consignee au gel : le gel s'est arrete a "
            f"{frontiere_gel}, les folds tiennent pour scelle tout ce qui suit "
            f"{frontiere_folds} (--fin-ms {fin_ms} moins {reserve_jours} jours) — soit "
            f"{(frontiere_gel - frontiere_folds) / JOUR_MS:.3f} jour(s) de reserve deja vus "
            "par la grille qui doit y etre jugee")
    return frontiere_folds


def verifier_avant_run(registre: Registre, hash_execute: str) -> float:
    """Les deux gardes qui precedent tout calcul : la grille, puis le budget. Rend l'alpha
    disponible. `verifier_grille` leve sur un registre vide : sans declaration prealable, il
    n'existe rien contre quoi verifier la grille."""
    registre.verifier_grille(hash_execute)
    alpha = registre.alpha_disponible()
    if alpha < ALPHA_PLANCHER:
        raise ValueError(f"budget de multiplicite epuise : alpha disponible {alpha} < "
                         f"{ALPHA_PLANCHER} apres {len(registre.campagnes())} lignes de registre "
                         f"— chaque ligne (gel compris) divise le budget par deux, et "
                         f"{CAMPAGNES_MAX} verdicts au plus tiennent au-dessus du plancher")
    return alpha


def bases_de_la_campagne(racine_bases: Path, hash_gel: str, hash_donnees: str) -> Path:
    """Le repertoire de bases PROPRE a cette campagne : `racine/<gel8>-<donnees8>/`.

    `Ledger` et `Journal` persistent entre lancements et rien ne les cloisonnait. Deux
    consequences mesurees. (1) Sur la continuation 1 du S9 — « plus de donnees, avec la MEME
    grille » — les folds se decalent, aucun decision_id ne collisionne, et `courbe_strategie`
    relit les trades de la campagne precedente sous le meme run_id : 68 lignes apres la
    premiere campagne, 135 apres la seconde. Or c'est `n_trades` qui dimensionne
    `long_aleatoire` « a nombre d'operations egal », et les sorties hors fenetre sont rabattues
    sur le premier ou le dernier jour. (2) Sur un relancement a l'identique, l'index d'unicite
    leve `sqlite3.IntegrityError`, que la clause de garde de `main()` n'attrape pas.

    Les DEUX empreintes entrent : le gel identifie la grille, `hash_donnees` identifie le
    magasin. Une meme grille rejouee sur plus de donnees est une AUTRE campagne, et doit
    l'etre jusque dans son ledger.
    """
    return Path(racine_bases) / f"{hash_gel[:8]}-{hash_donnees[:8]}"


def _gardes_d_entree(registre: Registre, grille: dict, folds: list[Fold], fin_ms: int) -> float:
    """Tout ce qui doit tomber AVANT qu'un seul chiffre de campagne soit calcule.

    Trois refus, dans cet ordre : un decoupage vide, une grille hors registre ou hors budget,
    une fenetre qui mord la frontiere de reserve consignee au gel. Rend l'alpha du registre.
    """
    if not folds:
        raise ValueError(
            "aucun fold : la fenetre declaree ne laisse rien une fois la reserve retiree — "
            "un decoupage vide n'est pas un resultat, c'est une configuration a corriger")
    alpha = verifier_avant_run(registre, grille["hash_gel"])
    verifier_la_reserve(grille, fin_ms)
    return alpha
