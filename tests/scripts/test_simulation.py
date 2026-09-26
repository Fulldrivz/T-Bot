import json

from scripts.simulation import main


def test_mode_synthetique_sans_serveur_cree_une_session_et_tourne(tmp_path, capsys):
    racine = str(tmp_path / "paper")
    code = main(["--synthetique", "--sans-serveur", "--tics", "3", "--racine", racine])
    assert code == 0
    sortie = capsys.readouterr().out
    assert "synthetic" in sortie and "aucun ordre reel" in sortie.lower()
    dossiers = [p for p in (tmp_path / "paper").iterdir() if (p / "session.json").exists()]
    assert len(dossiers) == 1
    etat = json.loads((dossiers[0] / "etat.json").read_text())
    assert etat["lifecycle"] == "running" and etat["feed_health"] == "fresh"


def test_serveur_demande_sans_module_http_est_une_erreur_claire(tmp_path, monkeypatch):
    import builtins

    vrai_import = builtins.__import__

    def sans_http(name, *args, **kwargs):
        if name == "tbot.poste.http":
            raise ImportError("module absent pour le test")
        return vrai_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", sans_http)
    racine = str(tmp_path / "paper")
    code = main(["--synthetique", "--tics", "0", "--racine", racine])
    assert code == 2


def test_serveur_recoit_capacites_et_worker_rejoint_avant_fermeture(tmp_path, monkeypatch):
    import sys
    import types

    recu = {}

    class FauxServeur:
        def serve_forever(self):
            recu["servi"] = True

        def shutdown(self):
            recu["arrete"] = True

    def make_server(service, port=8765, capabilities=None):
        recu["caps"] = capabilities
        recu["service"] = service
        return FauxServeur()

    faux_module = types.SimpleNamespace(make_server=make_server)
    monkeypatch.setitem(sys.modules, "tbot.poste.http", faux_module)
    racine = str(tmp_path / "paper")
    code = main(["--synthetique", "--tics", "2", "--racine", racine, "--port", "8799",
                 "--cadence-s", "0"])
    assert code == 0 and recu["arrete"]
    assert recu["caps"]["feeds"] == ["synthetic"] and recu["caps"]["manual"] is True
    assert recu["service"].thread_proprietaire() is None  # worker arrete et rejoint
