"""Registre append-only du budget de multiplicite inter-campagnes.

Trois campagnes a FWER 5 % font 14,3 % global : une chance sur sept d'engager
de l'argent sur du bruit. Le budget alpha_c = 5 % x 2^(-c) garde la somme sous
5 % quel que soit le nombre de campagnes.

Une regle ecrite en markdown n'est pas contraignante. Ce registre l'est parce
que le lanceur le LIT et REFUSE de produire un verdict hors grille.
"""

import hashlib
import json
from pathlib import Path

ALPHA_TOTAL = 0.05


def hash_grille(variantes: list[dict]) -> str:
    """Empreinte stable d'une grille, independante de l'ordre des variantes."""
    if not variantes:
        raise ValueError("une grille vide n'a pas d'empreinte")
    canonique = sorted(json.dumps(v, sort_keys=True) for v in variantes)
    return hashlib.sha256("\n".join(canonique).encode()).hexdigest()[:16]


class Registre:
    """Journal append-only des campagnes et du budget alpha consomme."""

    def __init__(self, chemin: str | Path):
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)

    def campagnes(self) -> list[dict]:
        if not self.chemin.exists():
            return []
        return [
            json.loads(ligne)
            for ligne in self.chemin.read_text().splitlines()
            if ligne.strip()
        ]

    def alpha_disponible(self) -> float:
        """alpha_c = ALPHA_TOTAL x 2^-(c+1), somme geometrique < ALPHA_TOTAL."""
        return ALPHA_TOTAL * 0.5 ** (len(self.campagnes()) + 1)

    def enregistrer(
        self,
        hash_de_grille: str,
        alpha_consomme: float,
        verdict: str,
        sha_git: str,
        hash_donnees: str,
    ) -> None:
        ligne = {
            "campagne": len(self.campagnes()),
            "hash_grille": hash_de_grille,
            "alpha_consomme": alpha_consomme,
            "verdict": verdict,
            "sha_git": sha_git,
            "hash_donnees": hash_donnees,
        }
        with self.chemin.open("a") as f:
            f.write(json.dumps(ligne, sort_keys=True) + "\n")

    def verifier_grille(self, hash_attendu: str) -> None:
        """Leve si la grille executee n'est pas celle qui a ete gelee.

        C'est ce qui rend la regle contraignante : sans cette verification,
        « la grille est gelee » n'est qu'une intention.
        """
        campagnes = self.campagnes()
        if not campagnes:
            raise ValueError("aucune campagne enregistree : rien a verifier")
        gele = campagnes[-1]["hash_grille"]
        if gele != hash_attendu:
            raise ValueError(
                f"grille executee ({hash_attendu}) differente de la grille gelee "
                f"({gele}) — aucun verdict ne peut etre produit"
            )
