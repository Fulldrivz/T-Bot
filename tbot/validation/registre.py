"""Registre append-only du budget de multiplicite inter-campagnes.

Trois campagnes a FWER 5 % font 14,3 % global : une chance sur sept d'engager
de l'argent sur du bruit. Le budget divise alpha par deux a CHAQUE LIGNE du
registre — declarations de gel comprises, voir `alpha_disponible` — et sa somme
reste sous 5 % quel que soit le nombre de lignes.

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


def hash_gel(document: dict) -> str:
    """Empreinte du DOCUMENT gele entier : variantes ET mesures.

    `hash_grille` ne couvre que les variantes, et le laisser seul percerait la
    garde anti-retouche a l'endroit exact qui compte. Les `sigma` et `n` scelles
    au gel decident du marquage sous-puissante — mesure : sigma = 1,375 n'est
    pas sous-puissante a n = 5000 et l'est a n = 50 — et ce marquage est
    l'unique protection contre la relecture d'un echec statistique comme « pas
    d'edge ». Hors empreinte, ils seraient la seule entree du lanceur qu'on
    puisse truquer sans que rien ne diverge.

    Meme recette que `hash_grille` : sha256 d'un rendu JSON canonique, tronque
    a 16. `hash_gel` lui-meme est exclu de la charge, sans quoi il se scellerait.
    """
    for cle in ("variantes", "mesures"):
        if not document.get(cle):
            raise ValueError(f"document de gel sans {cle!r} : il n'y a rien a sceller")
    charge = {c: document[c] for c in sorted(document) if c != "hash_gel"}
    return hashlib.sha256(json.dumps(charge, sort_keys=True).encode()).hexdigest()[:16]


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
        """alpha offert a la LIGNE suivante : ALPHA_TOTAL x 2^-(c+1), c lignes ecrites.

        Somme geometrique < ALPHA_TOTAL. Le cran se paie a la LIGNE, pas a la
        campagne : une declaration de gel en est une, un re-gel aussi. Comme le
        lanceur exige une declaration de gel avant tout run, la premiere
        campagne recoit 2^-2 et non 2^-1 — barre plus dure, jamais plus lache.
        Consequence a enoncer plutot qu'a decouvrir : les « trois continuations »
        du S9 n'en font que DEUX si l'une re-gele une grille, son gel consommant
        un cran de plus.
        """
        return ALPHA_TOTAL * 0.5 ** (len(self.campagnes()) + 1)

    def enregistrer(
        self,
        hash_de_grille: str,
        alpha_consomme: float,
        verdict: str,
        sha_git: str,
        hash_donnees: str,
        fenetre: tuple[int, int] | None = None,
        note: str | None = None,
    ) -> int:
        """Ajoute une ligne et rend son numero de campagne.

        `fenetre` est la fenetre REELLEMENT executee (debut_ms, fin_ms). Les « jours
        calendaires » du S7.3 n'en sont pas : `_jours_test`, `_agreger_par_jour` et
        `courbe_strategie` decoupent en seaux de 24 h a partir de
        `debut_ms + 90 j + horizon + 1 barre`. Sur les donnees reelles, decaler `--debut-ms`
        de 6 h decale tous les seaux de 7,55 h et change d_t, le bootstrap et Romano-Wolf.
        Sans elle au registre, deux operateurs partant du meme `sha_git` et du meme
        `hash_donnees` ne peuvent pas savoir lequel a rendu le verdict consigne, alors que
        `empreinte_donnees` promet « une campagne est rejouable, ou elle n'est pas ».

        Les deux cles sont TOUJOURS ecrites, `null` comprises : une ligne de declaration de
        gel n'a pas de fenetre executee, et un schema stable se relit sans deviner.

        `note` est un TEXTE LIBRE, et la seule cle OPTIONNELLE de la ligne. Le §2 de SP9
        exige que l'amendement pre-enregistre soit reproduit « dans le code (docstring de la
        porte amendee) ET dans le registre au moment du re-gel » : le schema n'avait aucun
        champ pour le porter, et le journal etant append-only, geler sans lui aurait rendu
        l'omission definitive. La cle est OMISE quand rien n'est dit, plutot qu'ecrite
        `null` : les lignes deja consignees ne la portent pas, et un lecteur qui les relit
        ne doit voir aucun changement. Aucune longueur maximale — un plafond arbitraire
        tronquerait justement le paragraphe qu'on exige d'ecrire. Une note BLANCHE leve :
        elle annoncerait une declaration la ou il n'y en a aucune, et ne rien declarer
        s'ecrit en omettant le parametre.
        """
        if note is not None and not note.strip():
            raise ValueError(
                "note blanche au registre : une chaine vide annoncerait une declaration la "
                "ou il n'y en a aucune — ne rien declarer s'ecrit en omettant `note`")
        numero = len(self.campagnes())
        ligne = {
            "campagne": numero,
            "hash_grille": hash_de_grille,
            "alpha_consomme": alpha_consomme,
            "verdict": verdict,
            "sha_git": sha_git,
            "hash_donnees": hash_donnees,
            "debut_ms": None if fenetre is None else int(fenetre[0]),
            "fin_ms": None if fenetre is None else int(fenetre[1]),
        }
        if note is not None:
            ligne["note"] = note
        with self.chemin.open("a") as f:
            f.write(json.dumps(ligne, sort_keys=True) + "\n")
        return numero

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
