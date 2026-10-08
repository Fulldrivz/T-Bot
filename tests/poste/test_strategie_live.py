import pytest

from tbot.poste.strategie_live import (
    LOOKBACKS_MINUTES,
    PolitiqueFixe,
    admissibilite,
    decider,
    politique_depuis,
    vue_depuis_bougies,
)

MINUTE = 60_000
BASE = 1_700_000_040_000


def politique(**changements):
    base = {
        "signal": "fade_de_spike",
        "params": {"seuil_pct": -1.5},
        "version": "v1",
        "stop_loss_pct": 0.02,
        "take_profit_pct": 0.04,
        "horizon_ms": 3_600_000,
    }
    return politique_depuis(base | changements, "BTCUSDT")


def bougies(n, closes=None, volumes=None, debut=BASE):
    lignes = []
    for i in range(n):
        c = 100.0 if closes is None else closes[i]
        v = 1.0 if volumes is None else volumes[i]
        lignes.append(
            {
                "pair": "BTCUSDT",
                "open_time_ms": debut + i * MINUTE,
                "open": c,
                "high": c,
                "low": c,
                "close": c,
                "volume": v,
                "t_recu_ms": debut + (i + 1) * MINUTE,
                "source": "synthetic",
            }
        )
    return lignes


def test_politique_fixe_valide_et_hachee():
    p = politique()
    assert isinstance(p, PolitiqueFixe) and p.signal == "fade_de_spike" and p.version == "v1"
    assert p.variante.horizon_ms == 3_600_000 and p.variante.barrieres.tp_pct == 4.0
    assert p.variante.barrieres.sl_pct == 2.0 and p.variante.spread_bps == 0.0
    assert len(p.empreinte) == 16 and p.empreinte == politique().empreinte
    assert politique(version="v2").empreinte != p.empreinte  # la version fait partie de l'identite


@pytest.mark.parametrize(
    "changement,motif",
    [
        ({"signal": "creux_40"}, "signal"),
        ({"params": {}}, "seuil_pct"),
        ({"params": {"seuil_pct": 0.5}}, "seuil_pct"),
        ({"params": {"seuil_pct": "-1"}}, "seuil_pct"),
        ({"version": ""}, "version"),
        ({"take_profit_pct": 0.01}, "tp_pct"),
        ({"stop_loss_pct": 0.0}, "sl_pct"),
        ({"horizon_ms": 0}, "horizon"),
    ],
)
def test_politique_invalide_refusee(changement, motif):
    with pytest.raises(ValueError, match=motif):
        politique(**changement)


def test_saisonnalite_a_heures_declarees():
    p = politique(signal="saisonnalite", params={"heures": [7, 8, 12]})
    assert LOOKBACKS_MINUTES[p.signal] == 1
    with pytest.raises(ValueError, match="heures"):
        politique(signal="saisonnalite", params={"heures": []})
    with pytest.raises(ValueError, match="heures"):
        politique(signal="saisonnalite", params={"heures": [25]})


def test_vue_depuis_bougies_bornee_et_ordonnee():
    vue = vue_depuis_bougies(bougies(50), "BTCUSDT", lookback_minutes=31)
    assert len(vue) == 31 and vue.pair == "BTCUSDT"
    assert vue.open_time_ms[-1] == BASE + 49 * MINUTE and vue.volume.dtype.kind == "f"
    assert vue_depuis_bougies([], "BTCUSDT", lookback_minutes=31) is None
    with pytest.raises(ValueError, match="ordre"):
        vue_depuis_bougies(bougies(3) + bougies(1, debut=BASE), "BTCUSDT", lookback_minutes=31)


def test_admissibilite_lookback_insuffisant_puis_trou_puis_ok():
    p = politique()
    ok, motif, detail = admissibilite(p, bougies(30))
    assert not ok and motif == "lookback_insuffisant"
    assert detail == {"observed": 30, "required": 31, "contiguous": 30}
    trouees = bougies(20) + bougies(15, debut=BASE + 22 * MINUTE)  # deux minutes manquent
    ok, motif, detail = admissibilite(p, trouees)
    assert not ok and motif == "fenetre_trouee" and detail["manquantes"] == 2
    assert detail["contiguous"] == 15
    ok, motif, detail = admissibilite(p, bougies(31))
    assert ok and motif is None and detail == {"observed": 31, "required": 31, "contiguous": 31}


def test_decision_fade_de_spike_expliquee():
    p = politique(params={"seuil_pct": -1.5})
    closes = [100.0] * 30 + [98.0]  # -2 % en 30 min : sous le seuil, on entre
    d = decider(p, bougies(31, closes=closes))
    assert d.intent is not None and d.intent.pair == "BTCUSDT"
    assert d.intent.barrieres == p.variante.barrieres and d.intent.raison == "signal:fade_de_spike"
    assert d.ts_decision_ms == BASE + 31 * MINUTE  # la cloture de la derniere bougie
    assert d.details["rendement_30min_pct"] == pytest.approx(-2.0)
    assert d.details["seuil_pct"] == -1.5 and d.details["tire"] is True
    calme = decider(p, bougies(31))
    assert calme.intent is None and calme.details["tire"] is False
    assert calme.details["rendement_30min_pct"] == pytest.approx(0.0)


def test_decision_fade_refuse_une_fenetre_morte_sans_lever():
    p = politique()
    volumes = [1.0] * 31
    volumes[5] = 0.0  # une bougie sans transaction dans la fenetre : le signal ne tire pas
    d = decider(p, bougies(31, volumes=volumes))
    assert d.intent is None and d.details["fenetre_vivante"] is False


def test_decision_saisonnalite_expliquee():
    p = politique(signal="saisonnalite", params={"heures": [7]})
    heure_7 = (BASE // 86_400_000) * 86_400_000 + 7 * 3_600_000  # 07:00 UTC du jour de BASE
    d = decider(p, bougies(1, debut=heure_7 - MINUTE))  # la bougie 06:59 CLOT a 07:00
    assert d.ts_decision_ms == heure_7 and d.details["heure_utc"] == 7 and d.intent is not None
    d2 = decider(p, bougies(1, debut=heure_7 + 3_600_000 - MINUTE))  # clot a 08:00
    assert d2.intent is None and d2.details["heure_utc"] == 8


def test_decider_exige_l_admissibilite():
    with pytest.raises(ValueError, match="lookback_insuffisant"):
        decider(politique(), bougies(30))
