#!/usr/bin/env python3
"""Le rendu du poste : une page, zero decision, zero recalcul.

Toutes les donnees arrivent deja lues du ledger ; ce module les met en forme.
L'ordre des onglets vient de `donnees["ordre_paires"]`, jamais des cles de
`par_paire` : `sort_keys=True` les retrie alphabetiquement a l'embarquement, et
lire l'ordre de volume dans un dictionnaire trie donnerait l'alphabet.
Un ecran qui invente est pire que pas d'ecran : le JSON embarque EST la source
unique du JS, et les tests comptent les marqueurs contre le ledger.

Le seul calcul qui subsiste cote page est le `pnl / notional * 100` des marqueurs
et du tableau — un pourcentage d'AFFICHAGE, tire de deux champs du ledger, jamais
d'une valeur reconstituee. Le JSON, lui, reste brut : aucun arrondi a l'ecriture,
`sort_keys=True`, et aucune horloge murale nulle part, sans quoi deux rendus du
meme ledger cesseraient d'etre sha-identiques.
"""

import html
import json
from pathlib import Path

URL_LIB = ("https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.0/dist/"
           "lightweight-charts.standalone.production.js")
"""Epinglee a une version EXACTE. Une plage de versions ferait dependre le rendu
de la date de consultation, et une API qui bouge casserait la page en silence."""

STYLE = """
:root { color-scheme: dark; }
body { margin: 0; background: #0d1117; color: #c8d0da;
       font: 14px/1.5 -apple-system, "Segoe UI", Roboto, sans-serif; }
h1 { font-size: 17px; margin: 0 0 12px; font-weight: 600; letter-spacing: .01em; }
h2 { font-size: 14px; margin: 24px 0 8px; color: #8b96a5; font-weight: 600;
     text-transform: uppercase; letter-spacing: .08em; }
.page { max-width: 1180px; margin: 0 auto; padding: 24px 20px 48px; }
.repli { background: #4a2020; border-bottom: 1px solid #7a3030; color: #ffd7d7;
         padding: 10px 20px; }
.entete { display: flex; flex-wrap: wrap; gap: 8px 28px; background: #12161c;
          border: 1px solid #222a35; border-radius: 6px; padding: 14px 18px; }
.champ { display: flex; flex-direction: column; }
.cle { font-size: 11px; color: #7d8795; text-transform: uppercase;
       letter-spacing: .06em; }
.val { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px;
       color: #e6ecf3; }
.onglets { display: flex; flex-wrap: wrap; gap: 6px; margin: 20px 0 10px; }
.onglet { background: #12161c; color: #9aa5b3; border: 1px solid #222a35;
          border-radius: 4px; padding: 6px 12px; cursor: pointer;
          font-family: ui-monospace, Menlo, monospace; font-size: 12px; }
.onglet.actif { background: #1c2430; color: #e6ecf3; border-color: #3a4756; }
.cadre { height: 460px; border: 1px solid #222a35; border-radius: 6px;
         overflow: hidden; }
.courbe { height: 220px; border: 1px solid #222a35; border-radius: 6px;
          overflow: hidden; }
table.trades { border-collapse: collapse; width: 100%; margin-top: 12px;
               font-family: ui-monospace, Menlo, monospace; font-size: 12px; }
table.trades th { text-align: right; color: #7d8795; font-weight: 500;
                  padding: 6px 10px; border-bottom: 1px solid #222a35; }
table.trades td { text-align: right; padding: 5px 10px;
                  border-bottom: 1px solid #171d25; }
tr.gain td { color: #7fd6c6; }
tr.perte td { color: #f0a3a0; }
.vide { color: #7d8795; }
"""

SCRIPT = """
(function () {
  var socle = JSON.parse(document.getElementById("donnees").textContent);
  var repli = document.getElementById("repli");
  var VERT = "#26a69a", ROUGE = "#ef5350", BLEU = "#42a5f5";
  var THEME = {
    autoSize: true,
    layout: { background: { color: "#12161c" }, textColor: "#c8d0da" },
    grid: { vertLines: { color: "#1b222c" }, horzLines: { color: "#1b222c" } },
    rightPriceScale: { borderColor: "#2a323d" },
    timeScale: { borderColor: "#2a323d", timeVisible: true, secondsVisible: false }
  };

  function noeud(balise, classe, texte) {
    var e = document.createElement(balise);
    if (classe) { e.className = classe; }
    if (texte !== undefined) { e.textContent = texte; }
    return e;
  }

  function nombre(x, decimales) {
    return x === null ? "aucun" : Number(x).toFixed(decimales);
  }

  function horodatage(ms) {
    return new Date(ms).toISOString().replace("T", " ").slice(0, 16);
  }

  function champ(parent, cle, valeur) {
    var bloc = noeud("div", "champ");
    bloc.appendChild(noeud("span", "cle", cle));
    bloc.appendChild(noeud("span", "val", valeur));
    parent.appendChild(bloc);
  }

  function pourcent(trade) {
    // LE SEUL calcul de la page, et il est d'AFFICHAGE : deux champs du ledger.
    return (trade.pnl / trade.notional * 100).toFixed(4);
  }

  var identite = socle.identite, agregats = socle.agregats;
  var entete = document.getElementById("entete");
  champ(entete, "Signal", identite.signal);
  champ(entete, "Variante", identite.variante);
  champ(entete, "Fold", String(identite.fold));
  champ(entete, "Fenetre de jeu (UTC)",
        horodatage(identite.fenetre[0]) + "  ->  " + horodatage(identite.fenetre[1]));
  champ(entete, "Hash de gel", identite.hash_gel);
  champ(entete, "SHA git", identite.sha_git.slice(0, 12) +
        (identite.arbre_propre ? " (arbre propre)" : " (ARBRE MODIFIE)"));
  champ(entete, "Trades", String(agregats.n_trades));
  champ(entete, "PnL net total", nombre(agregats.pnl_net_total, 4));
  champ(entete, "Edge moyen (%/trade)", nombre(agregats.edge_moyen_pct, 4));

  if (typeof LightweightCharts === "undefined") {
    repli.hidden = false;
    return;
  }

  function marqueurs(trades) {
    var liste = [];
    trades.forEach(function (t) {
      liste.push({ time: t.entry_ts_ms / 1000, position: "belowBar", color: BLEU,
                   shape: "arrowUp", text: "achat" });
      liste.push({ time: t.exit_ts_ms / 1000, position: "aboveBar",
                   color: t.pnl >= 0 ? VERT : ROUGE, shape: "arrowDown",
                   text: t.exit_reason + " " + pourcent(t) + " %" });
    });
    liste.sort(function (a, b) { return a.time - b.time; });
    return liste;
  }

  function tableau(parent, trades) {
    var table = noeud("table", "trades");
    var tete = noeud("tr");
    ["Entree (UTC)", "Sortie (UTC)", "Motif", "Prix entree", "Prix sortie",
     "Notionnel", "PnL net", "PnL %"].forEach(function (c) {
      tete.appendChild(noeud("th", null, c));
    });
    table.appendChild(tete);
    trades.forEach(function (t) {
      var tr = noeud("tr", t.pnl >= 0 ? "gain" : "perte");
      [horodatage(t.entry_ts_ms), horodatage(t.exit_ts_ms), t.exit_reason,
       nombre(t.entry_px, 8), nombre(t.exit_px, 8), nombre(t.notional, 4),
       nombre(t.pnl, 4), pourcent(t)].forEach(function (c) {
        tr.appendChild(noeud("td", null, c));
      });
      table.appendChild(tr);
    });
    parent.appendChild(table);
  }

  // `ordre_paires` et NON `Object.keys(par_paire)` : le JSON est embarque avec
  // sort_keys, qui retrie les cles alphabetiquement et detruirait l'ordre de
  // volume du train — celui qui decide quelles paires k_max a servies.
  var paires = socle.ordre_paires;
  var onglets = document.getElementById("onglets");
  var zone = document.getElementById("graphiques");
  var vues = {}, boutons = {}, construits = {};

  function construire(pair) {
    var paquet = socle.par_paire[pair];
    var cadre = noeud("div", "cadre");
    vues[pair].appendChild(cadre);
    var graphe = LightweightCharts.createChart(cadre, THEME);
    var bougies = graphe.addCandlestickSeries({
      upColor: VERT, downColor: ROUGE, borderVisible: false,
      wickUpColor: VERT, wickDownColor: ROUGE });
    bougies.setData(paquet.candles.map(function (c) {
      return { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close };
    }));
    var volumes = graphe.addHistogramSeries({
      priceFormat: { type: "volume" }, priceScaleId: "" });
    volumes.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    volumes.setData(paquet.candles.map(function (c) {
      return { time: c.time, value: c.volume,
               color: c.close >= c.open ? "#1e4a45" : "#552c2c" };
    }));
    bougies.setMarkers(marqueurs(paquet.trades));
    graphe.timeScale().fitContent();
    tableau(vues[pair], paquet.trades);
  }

  function activer(pair) {
    paires.forEach(function (p) {
      vues[p].hidden = p !== pair;
      boutons[p].className = p === pair ? "onglet actif" : "onglet";
    });
    if (!construits[pair]) {
      construits[pair] = true;
      construire(pair);
    }
  }

  paires.forEach(function (p) {
    var bouton = noeud("button", "onglet", p);
    bouton.addEventListener("click", function () { activer(p); });
    onglets.appendChild(bouton);
    boutons[p] = bouton;
    var vue = noeud("div", "vue");
    vue.hidden = true;
    zone.appendChild(vue);
    vues[p] = vue;
  });
  if (paires.length > 0) {
    activer(paires[0]);
  } else {
    zone.appendChild(noeud("p", "vide",
      "Aucun trade sur cette fenetre : il n'y a rien a poser sur des chandeliers."));
  }

  var courbe = LightweightCharts.createChart(document.getElementById("courbe"), THEME);
  courbe.addLineSeries({ color: BLEU, lineWidth: 2 }).setData(socle.equity);
  courbe.timeScale().fitContent();
})();
"""

GABARIT = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titre}</title>
<style>{style}</style>
</head>
<body>
<div id="repli" class="repli" hidden>Librairie non chargee — les chandeliers exigent
le CDN epingle ci-dessous, donc une connexion. Les chiffres de l'en-tete, eux, sont lus
du ledger embarque dans la page et restent exacts.</div>
<div class="page">
<h1>{titre}</h1>
<div id="entete" class="entete"></div>
<h2>Paires tradees</h2>
<div id="onglets" class="onglets"></div>
<div id="graphiques"></div>
<h2>Equity — PnL realise cumule aux instants de sortie</h2>
<div id="courbe" class="courbe"></div>
</div>
<script type="application/json" id="donnees">{charge}</script>
<script src="{url}" onerror="document.getElementById('repli').hidden = false"></script>
<script>{script}</script>
</body>
</html>
"""


def rendre_page(donnees: dict) -> str:
    """La page entiere, autonome, batie sur le dict rendu par le rejeu-garde.

    `sort_keys=True` et l'absence totale d'horloge murale sont ce qui rend deux
    rendus du meme ledger sha-identiques. Le JSON n'est ni arrondi ni reformate :
    ce que le ledger a ecrit est ce que la page porte.
    """
    identite = donnees["identite"]
    titre = (f"Poste visuel — {identite['signal']} / {identite['variante']} "
             f"/ fold {identite['fold']}")
    # `</` ne peut apparaitre que DANS une chaine JSON, et `<\\/` s'y relit
    # exactement pareil : la sequence ne peut donc plus fermer le bloc <script>.
    charge = json.dumps(donnees, sort_keys=True).replace("</", "<\\/")
    return GABARIT.format(titre=html.escape(titre), style=STYLE, url=URL_LIB,
                          charge=charge, script=SCRIPT)


def ecrire_page(donnees: dict, chemin: Path) -> None:
    """Ecrit la page en UTF-8. REFUSE d'ecraser un chemin existant.

    Meme doctrine que la passe : un livrable ne s'ecrase pas en silence, ou deux
    rejeux differents porteraient le meme nom et le plus recent effacerait la
    preuve du precedent sans que rien ne le dise.
    """
    chemin = Path(chemin)
    if chemin.exists():
        raise ValueError(
            f"{chemin} existe deja : le poste n'ecrase aucun livrable. Supprimer le "
            "fichier, ou nommer une autre sortie, pour rendre cette page.")
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(rendre_page(donnees), encoding="utf-8")


__all__ = ["URL_LIB", "ecrire_page", "rendre_page"]
