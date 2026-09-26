import pytest

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import DemandeSortie, Intention
from tbot.poste.journal_live import ConflitCommande, JournalLive


def cot(t=1_000):
    return CotationSpot("BTCUSDT", 100.0, 2.0, 100.1, 3.0, t, t + 50, (t + 50) * 10**6, "synthetic")


@pytest.fixture
def journal(tmp_path):
    j = JournalLive(tmp_path / "live.sqlite")
    yield j
    j.close()


def test_cotation_enregistree_puis_relue_dans_les_evenements(journal):
    cid = journal.enregistrer_cotation(cot(), "fill_entree")
    evenements, curseur = journal.evenements(after=0, limit=10)
    assert cid == 1 and curseur == 1
    assert evenements[0]["type"] == "cotation" and evenements[0]["details"]["bid"] == 100.0
    assert evenements[0]["details"]["t_marche_ms"] is None
    assert evenements[0]["ts_ms"] == 1_050 and isinstance(evenements[0]["message"], str)


def test_commande_idempotente_et_conflit_de_contenu(journal):
    journal.enregistrer_commande("r1", "order", {"pair": "BTCUSDT", "qty": 1}, 1_000)
    journal.enregistrer_commande("r1", "order", {"pair": "BTCUSDT", "qty": 1}, 1_001)
    with pytest.raises(ConflitCommande):
        journal.enregistrer_commande("r1", "order", {"pair": "BTCUSDT", "qty": 2}, 1_002)
    journal.maj_commande("r1", "executee", {"fill": 100.1}, 1_003)
    assert journal.commande("r1")["statut"] == "executee" and journal.commande("zz") is None
    assert journal.commande("r1")["resultat"] == {"fill": 100.1}


def test_intention_suit_ses_statuts_sans_reecrire_le_reste(journal):
    i = Intention("i1", "manual", "BTCUSDT", 4.0, 2.0, 86_400_000, 10_000, request_id="r1")
    journal.enregistrer_intention(i)
    assert journal.intentions("en_attente")[0]["id"] == "i1"
    journal.maj_intention("i1", "remplie", 12_100, cotation_id=1, prix=100.15, qty=0.5)
    ligne = journal.intentions("remplie")[0]
    assert ligne["t_intention_ms"] == 10_000 and ligne["prix"] == 100.15
    assert journal.intentions("en_attente") == []
    with pytest.raises(KeyError):
        journal.maj_intention("inconnue", "remplie", 0)


def test_sortie_et_incident(journal):
    sid = journal.enregistrer_sortie(DemandeSortie("d1", "stop_loss", 20_000), request_id="r7")
    journal.maj_sortie(sid, "fermee", 22_100, cotation_id=None, prix=97.9)
    assert journal.sorties("fermee")[0]["motif"] == "stop_loss"
    assert journal.sorties("fermee")[0]["request_id"] == "r7"
    iid = journal.enregistrer_incident("veille", 30_000, {"duree_ms": None})
    journal.clore_incident(iid, 35_000)
    types = [e["type"] for e in journal.evenements(0, 100)[0]]
    assert types == ["sortie", "sortie", "incident", "incident"]


def test_bougie_dupliquee_refusee(journal):
    journal.enregistrer_bougie("BTCUSDT", 60_000, 1, 2, 0.5, 1.5, 10.0, 130_000, "synthetic")
    with pytest.raises(ValueError, match="dupliquee"):
        journal.enregistrer_bougie("BTCUSDT", 60_000, 1, 2, 0.5, 1.5, 10.0, 130_000, "synthetic")
    assert journal.bougies("BTCUSDT")[0]["close"] == 1.5


def test_evenements_pagines_par_curseur(journal):
    for t in range(5):
        journal.enregistrer_cotation(cot(1_000 + t), "marque")
    page, curseur = journal.evenements(after=2, limit=2)
    assert [e["id"] for e in page] == [3, 4] and curseur == 4
    with pytest.raises(ValueError):
        journal.evenements(after=-1, limit=2)
