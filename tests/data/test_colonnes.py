import tracemalloc

import numpy as np
import pytest

from tbot.core.types import Candle
from tbot.data.colonnes import MarcheAligne, charger, fenetre
from tbot.data.klines import INTERVALLE_MS, KlineStore


def bougies_de_test(n: int, depart: int = 0) -> list[Candle]:
    return [
        Candle(
            open_time_ms=depart + i * INTERVALLE_MS,
            open=100.0 + i, high=101.0 + i, low=99.0 + i, close=100.5 + i, volume=10.0,
        )
        for i in range(n)
    ]


def test_le_chargement_rend_six_colonnes_alignees(tmp_path):
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    c = charger(tmp_path, "BTC/USDT")
    tailles = {a.size for a in (c.open_time_ms, c.open, c.high, c.low, c.close, c.volume)}
    assert tailles == {100}
    assert c.open_time_ms.dtype == np.int64


def test_l_empreinte_memoire_est_bien_moindre_qu_en_objets(tmp_path):
    """C'est ce qui fait tenir l'univers entier en memoire.

    MESURE, ET CORRECTION DE LA MESURE : `sys.getsizeof(bougie)` ne compte que
    l'en-tete de l'objet — 80 octets pour un dataclass a `slots` — et IGNORE
    les six scalaires Python qu'il reference (228 octets en comptant leurs
    en-tetes, 236 avec le pointeur de la liste). Compare a ce 80, le magasin
    en colonnes paraitrait PERDANT (48 octets par bougie contre 80), ce qui
    est faux d'un facteur 5.

    Les deux mesures honnetes, prises ici et sur donnees reelles :
      - retenu en memoire : 48 octets par bougie en colonnes contre 236 en
        objets, soit x4,93 — invariant d'echelle ;
      - pic d'allocation, protocole du brief : x5,84 sur 100 000 bougies
        synthetiques, x5,7 sur une paire reelle de 895 284 bougies (38 Mo
        contre 216 Mo). C'est ce pic qui decide si l'univers tient, donc c'est
        lui qu'on assert.

    Le pic depend du PROTOCOLE, ce qui est en soi une reserve sur le seuil :
    x5,84 dans la suite complete, x5,28 pour ce test seul dans un processus
    neuf, et x4,71 — SOUS le seuil — si `charger` paie en plus le premier
    usage de pyarrow, cout fixe qu'aucune campagne ne repaie a chaque paire.
    La memoire RETENUE, elle, ne bouge pas : x4,92 dans les deux cas. Le x10,9
    annonce par le brief n'a ete reproduit par aucune de ces mesures.
    """
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies_de_test(100_000))

    tracemalloc.start()
    colonnes = charger(tmp_path, "BTC/USDT")
    octets_colonnes = tracemalloc.get_traced_memory()[1]
    tracemalloc.reset_peak()
    objets = store.lire("BTC/USDT")
    octets_objets = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    assert len(objets) == colonnes.open_time_ms.size
    assert octets_colonnes < octets_objets / 5


def test_la_fenetre_borne_sans_recopier_tout(tmp_path):
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    c = charger(tmp_path, "BTC/USDT")
    f = fenetre(c, 10 * 60_000, 20 * 60_000)
    assert f.open_time_ms[0] == 10 * 60_000
    assert f.open_time_ms[-1] < 20 * 60_000


def test_le_marche_aligne_expose_un_axe_temporel_commun(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("A/USDT", bougies_de_test(100))
    store.ecrire("B/USDT", bougies_de_test(100))
    m = MarcheAligne({p: charger(tmp_path, p) for p in ("A/USDT", "B/USDT")})
    assert m.horodatages().size == 100
    prix = m.prix_a(0)
    assert set(prix) == {"A/USDT", "B/USDT"}


def test_une_paire_absente_a_un_horodatage_est_signalee_absente(tmp_path):
    """Fail-closed : une paire qui ne cote pas a cet instant n'est pas a zero,
    elle est absente — et on ne peut pas y ouvrir de position."""
    store = KlineStore(tmp_path)
    store.ecrire("A/USDT", bougies_de_test(100))
    store.ecrire("B/USDT", bougies_de_test(50))
    m = MarcheAligne({p: charger(tmp_path, p) for p in ("A/USDT", "B/USDT")})
    assert "B/USDT" not in m.prix_a(m.horodatages().size - 1)


def test_la_vue_bornee_s_arrete_au_pas_courant(tmp_path):
    """Ce que voit une strategie : le passe de la paire, jamais son futur.

    La vue est une VUE numpy, pas une recopie : elle est bornee par
    construction, donc aucune lecture du futur n'est possible par accident.
    """
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    m = MarcheAligne({"BTC/USDT": charger(tmp_path, "BTC/USDT")})
    vue = m.vue_a("BTC/USDT", 10)
    assert vue.close.size == 11
    assert vue.open_time_ms[-1] == 10 * 60_000


def test_la_vue_d_une_paire_absente_leve(tmp_path):
    """Une paire qui ne cote pas ne rend pas une vue vide : elle leve."""
    store = KlineStore(tmp_path)
    store.ecrire("A/USDT", bougies_de_test(100))
    store.ecrire("B/USDT", bougies_de_test(50))
    m = MarcheAligne({p: charger(tmp_path, p) for p in ("A/USDT", "B/USDT")})
    with pytest.raises(KeyError):
        m.vue_a("B/USDT", 99)


def test_une_vue_refuse_d_etre_ecrite(tmp_path):
    """Une vue PARTAGE le buffer du marche. Ecrivable, une affectation d'une
    strategie corromprait les prix de tous les folds suivants."""
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    m = MarcheAligne({"BTC/USDT": charger(tmp_path, "BTC/USDT")})
    vue = m.vue_a("BTC/USDT", 10)
    with pytest.raises(ValueError):
        vue.close[0] = 1.0
    with pytest.raises(ValueError):
        vue.close[:] = 0.0
    assert fenetre(charger(tmp_path, "BTC/USDT"), 0, 10 * 60_000).open.flags.writeable is False


def test_une_vue_ne_donne_pas_acces_au_futur_par_accident(tmp_path):
    """Les trois chemins d'acces accidentel, ceux que le docstring promet :
    indexation hors borne, sur-slicing, reduction."""
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    m = MarcheAligne({"BTC/USDT": charger(tmp_path, "BTC/USDT")})
    vue = m.vue_a("BTC/USDT", 10)
    with pytest.raises(IndexError):
        vue.close[11]
    assert vue.close[0:50].size == 11
    assert float(vue.close.max()) == vue.close[10]


def test_une_bougie_a_volume_nul_est_absente_des_prix_vivants(tmp_path):
    """Spec S6.2 : une bougie sans transaction est une bougie ABSENTE.

    16,73 % des 60,9 M de bougies du magasin sont a volume nul, par series
    allant jusqu'a 79 minutes : leur prix est REPORTE, jamais servi. `prix_a`
    ne connait que l'absence de ligne ; `prix_vivants_a` oppose le contrat.
    """
    store = KlineStore(tmp_path)
    store.ecrire("A/USDT", bougies_de_test(100))
    mortes = [
        Candle(b.open_time_ms, b.open, b.high, b.low, b.close, 0.0 if i == 7 else b.volume)
        for i, b in enumerate(bougies_de_test(100))
    ]
    store.ecrire("B/USDT", mortes)
    m = MarcheAligne({p: charger(tmp_path, p) for p in ("A/USDT", "B/USDT")})
    assert set(m.prix_a(7)) == {"A/USDT", "B/USDT"}
    assert set(m.prix_vivants_a(7)) == {"A/USDT"}
    assert set(m.prix_vivants_a(8)) == {"A/USDT", "B/USDT"}
