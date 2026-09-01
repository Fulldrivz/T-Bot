"""Assemblage du marche d'un fold : quelles paires, et sur quelle fenetre.

Separe de l'orchestrateur parce que ce sont deux questions distinctes : ce
module repond a « quelles paires existent a ce fold, et avec quels prix », le
rejeu portefeuille repond a « que fait-on de ces prix ». Il est aussi le seul
endroit ou l'univers est reconstruit A CHAQUE FOLD sur le volume du TRAIN :
trier par la liquidite d'aujourd'hui vaut +15,3 %/an d'information du futur.
"""

from pathlib import Path

import numpy as np

from tbot.data.colonnes import FenetreVide, MarcheAligne, PaireColonnes, charger, fenetre
from tbot.data.klines import KlineStore
from tbot.data.universe import univers_du_fold
from tbot.validation.folds import Fold

BARRES_PAR_HEURE = 60
"""Bougies 1 minute : le pas de la volatilite horaire du filtre d'univers."""

TAILLE_UNIVERS_FOLD = 60
"""Nombre de paires retenues par fold, le chiffre de la spec S4 : « la mesure
porte sur 60 paires deja pre-filtrees, le design en trie 60 parmi ~450 ». C'est
aussi le defaut de `univers_du_fold` et de `selectionner_univers`.

Passer `taille=len(trains)` rendait la troncature `classables[:taille]` INERTE :
le classement par volume du train n'avait alors aucun effet de selection, et
l'univers effectif etait celui du telechargement (105 fichiers parquet choisis
par ordre alphabetique et anciennete), pas celui du fold. Mesure sur les
donnees reelles : 95 paires classables contre 60 retenues.
"""


def _copie(c: PaireColonnes) -> PaireColonnes:
    """Detache les colonnes de leur tableau d'origine.

    Une tranche numpy garde son tableau source vivant : garder la fenetre de
    train de chaque candidat retiendrait TOUT l'historique de chacun, soit
    l'inverse du gain memoire que le magasin en colonnes existe pour obtenir.
    """
    return PaireColonnes(c.pair, *(np.array(a) for a in c.tableaux()))


class _VolumeDesColonnes:
    """Adaptateur de volume pour `univers_du_fold`, lu dans les colonnes.

    Meme contrat fail-closed que `VolumeStore.moyenne_sur` : une fenetre sans
    aucune bougie leve. Une paire dont on ne sait rien n'est pas une paire a
    volume nul — un zero la ferait tomber en bas du classement au lieu d'en
    sortir.
    """

    def __init__(self, trains: dict[str, PaireColonnes]):
        self._trains = trains

    def moyenne_sur(self, pair: str, debut_ms: int, fin_ms: int) -> float:
        c = self._trains[pair]
        masque = (c.open_time_ms >= debut_ms) & (c.open_time_ms < fin_ms)
        if not masque.any():
            raise ValueError(
                f"aucun volume pour {pair!r} entre {debut_ms} et {fin_ms} — non classable"
            )
        return float(np.mean(c.volume[masque] * c.close[masque]))


def _volatilite_horaire_pct(c: PaireColonnes) -> float | None:
    """Ecart-type des rendements horaires du train, en %. None si non mesurable.

    None, et non zero : une paire non mesurable est absente du dictionnaire
    remis a `univers_du_fold`, donc ecartee — pas classee comme paire plate.
    """
    closes = c.close[::BARRES_PAR_HEURE]
    if closes.size < 3:
        return None
    return float(np.std(np.diff(closes) / closes[:-1], ddof=1) * 100.0)


def _train_du_fold(racine: Path, pair: str, fold: Fold) -> PaireColonnes | None:
    """Fenetre de train d'une paire, detachee. None si elle n'y cote pas.

    `FenetreVide` et non `ValueError` : un `ValueError` nu attraperait aussi un
    desalignement de colonnes ou une fenetre inversee, qui sont des BUGS, et
    les ferait disparaitre en « paire non classable ». Seule l'absence de
    bougie dans le train est une condition de marche.
    """
    try:
        train = fenetre(charger(racine, pair), fold.train_debut_ms, fold.train_fin_ms)
    except FenetreVide:
        # Aucune bougie dans le train : la paire n'est pas classable a cet
        # instant. Ce n'est pas un volume nul, c'est une absence.
        return None
    return _copie(train)


def paires_du_fold(
    racine_klines: Path, fold: Fold, taille: int = TAILLE_UNIVERS_FOLD
) -> list[str]:
    """Les `taille` paires les plus liquides du TRAIN, DANS CET ORDRE.

    Deux contrats, pas un :
      - SELECTION : la troncature `classables[:taille]` retire reellement les
        paires hors du top-N. Avec `taille=len(trains)` elle ne retirait rien,
        et le §4 (« l'univers est reconstruit a chaque fold sur le volume quote
        des 30 derniers jours du train ») n'etait tenu par personne.
      - ORDRE : la liste rendue est classee par volume decroissant, et cet
        ordre est celui que l'orchestrateur sert au moteur. Le jeter pour un
        `sorted()` alphabetique faisait juger la strategie sur les trois
        premieres paires de l'alphabet — mesure sur les donnees reelles, a
        k_max=3 : 1MBABYDOGE, 1000SATS et 1INCH tradees, BTC/USDT jamais,
        alors qu'elle est premiere par volume et 52e alphabetiquement.
    """
    candidats = KlineStore(racine_klines).paires_disponibles()
    if not candidats:
        raise ValueError(f"aucune paire stockee dans {racine_klines}")

    trains: dict[str, PaireColonnes] = {}
    volatilites: dict[str, float] = {}
    for pair in candidats:
        train = _train_du_fold(racine_klines, pair, fold)
        if train is None:
            continue
        trains[pair] = train
        vol = _volatilite_horaire_pct(train)
        if vol is not None:
            volatilites[pair] = vol

    return univers_du_fold(
        _VolumeDesColonnes(trains), volatilites, fold, sorted(trains), taille=taille
    )


def marche_du_fold(racine_klines: Path, paires: list[str], fold: Fold) -> MarcheAligne:
    """Les paires du fold seulement, du debut du TRAIN a la fin du test.

    Le train est charge avec le test pour donner son amorcage a la strategie :
    la boucle ne demarre qu'au premier pas du test, donc aucune decision n'est
    prise ni remplie avant lui, et rien du futur n'entre. Les paires ecartees
    par l'univers ne sont jamais chargees.
    """
    return MarcheAligne({
        p: _copie(fenetre(charger(racine_klines, p), fold.train_debut_ms, fold.test_fin_ms))
        for p in paires
    })
