"""Le pas de temps du moteur de campagne, dans son ordre impose.

Extrait de `campagne.py` pour que l'orchestrateur (« quels folds, quelles
variantes, quel ledger ») et le pas de temps (« que se passe-t-il a cette
barre ») restent lisibles separement, et sous la limite de 400 lignes.

L'ORDRE EST IMPOSE, pas choisi :
  1. les intentions emises au pas precedent se remplissent a l'OUVERTURE d'ici ;
  2. les barrieres de TOUTES les positions ouvertes sont evaluees ensuite ;
  3. la strategie decide en dernier, sur une vue qui s'arrete au pas courant.

Inverser 1 et 3 remplirait a la barre de decision (look-ahead d'une barre,
mesure : 0,0275 % par aller-retour offert a la strategie) ; inverser 2 et 3
laisserait une position deja touchee occuper une place de `k_max`.

CE QUE LA VARIANTE GELEE LIE ICI : ses barrieres (verifiees a chaque intention,
fail-closed) et son horizon (le butoir du time-stop). Sans cette laisse, la
campagne rejouait les memes trades quelles que soient les barrieres gelees.

CONTRAT S6.2 — une bougie a volume nul est une bougie ABSENTE. Le pas ne voit
que `prix_vivants_a` : ni fill, ni evaluation de barriere, ni mark de sizing au
prix d'une bougie sans transaction. Une position dont la paire est morte est
marquee a son DERNIER PRIX VIVANT, jamais au prix reporte.
"""

from tbot.core.sizing import position_size
from tbot.core.types import Candle
from tbot.data.colonnes import OUVERTURE, MarcheAligne
from tbot.engine.barrieres import evaluer
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET
from tbot.engine.replay import Intent
from tbot.validation.journal_campagne import PAIRE_PORTEFEUILLE, censurer_kmax

MOTIF_FIN_DE_FOLD = "fin_de_fold"
"""Le `exit_reason` d'une position que la CLOTURE a fermee, pas une barriere.

C'est une CENSURE au sens de l'analyse de survie : le trade n'a pas fini sa
course, la fenetre s'est fermee dessus. La part qu'elle represente est une
colonne du tableau des signaux (`decomposition_signaux`), et elle croit avec
l'horizon — a 7 jours dans une fenetre de jeu de 29, un quart des entrees en
releve. Le motif est nomme ici, la ou il est ECRIT : en litteral des deux cotes,
une reformulation aurait rendu la colonne muette au lieu de la faire echouer."""

__all__ = ["MOTIF_FIN_DE_FOLD", "avancer_un_pas", "cloturer_fold"]


def _ts(ctx: dict, indice: int) -> int:
    return int(ctx["marche"].horodatages()[indice])


def _decision_id(ctx: dict, pair: str, ts_ms: int, phase: str = "") -> str:
    """Identifiant auto-descriptif : run, paire, instant, phase du pas.

    La phase distingue les moments ou la meme paire est jugee au MEME
    horodatage (remplissage, signal, censure, cloture) : sans elle, deux
    lignes de meme cle feraient lever l'index d'unicite du journal."""
    suffixe = f"#{phase}" if phase else ""
    return f"{ctx['ledger'].run_id}|{pair}:{ts_ms}{suffixe}"


def _rejeter(ctx: dict, pair: str, ts_ms: int, raison: str, phase: str = "") -> None:
    """Journalise une contrefactuelle. Un rejet n'engage aucun capital."""
    ctx["journal"].enregistrer(
        _decision_id(ctx, pair, ts_ms, phase), pair, ts_ms, ACTION_REJET, raison
    )


def _bougie(marche: MarcheAligne, pair: str, indice: int) -> Candle:
    """La bougie courante d'une paire, materialisee pour evaluer ses barrieres.

    Seules les positions OUVERTES en produisent une : au plus k_max par pas,
    contre une par paire et par pas si le magasin rendait des objets."""
    v = marche.vue_a(pair, indice)
    return Candle(
        open_time_ms=int(v.open_time_ms[-1]), open=float(v.open[-1]), high=float(v.high[-1]),
        low=float(v.low[-1]), close=float(v.close[-1]), volume=float(v.volume[-1]),
    )


def _notionnel_ouvert(ctx: dict) -> float:
    """Le VRAI notionnel engage : c'est ce qui rend le plafond de 75 % opposant."""
    return sum(pos["notional"] for pos in ctx["ouvertes"].values())


def _equity(ctx: dict, prix: dict) -> float | None:
    """Equity mark-to-market a l'OUVERTURE VIVANTE, ou None si une position n'a
    jamais cote.

    A l'OUVERTURE et non au close : elle dimensionne un fill qui s'execute a
    l'ouverture de CETTE barre, instant ou le close n'a pas encore imprime.
    Marquer au close donnait a `position_size` et au plafond de 75 % une barre
    de futur — mesure sur un fold : -3,024911 % contre -3,034081 % honnete,
    soit 0,92 pb offerts a la strategie. Spec S6.1 : aucun prix de la barre de
    decision.

    S6.2 : une position dont la paire est en bougie MORTE est marquee a son
    DERNIER PRIX VIVANT. Ce n'est pas une valeur de repli inventee — c'est le
    dernier prix reellement cote, et une position ne s'ouvre que sur une bougie
    vivante, donc ce prix existe toujours. Marquer au prix reporte de la bougie
    morte dimensionnerait sur une cotation que personne n'a servie.

    Aucune autre valeur de repli : dimensionner sur une equity partiellement
    inconnue substituerait un prix plausible a un prix absent."""
    marks: dict[str, float] = {}
    for p in ctx["ouvertes"]:
        if p in prix:
            marks[p] = prix[p][OUVERTURE]
        elif p in ctx["dernier_vivant"]:
            marks[p] = ctx["dernier_vivant"][p]
    if len(marks) < len(ctx["ouvertes"]):
        return None
    return ctx["ledger"].equity(marks)


def _engager(
    ctx: dict, pair: str, intent: Intent, qty: float, entry_px: float, ts: int,
    equity: float, ouvert: float,
) -> None:
    """Engage le capital, PUIS l'etat interne, journalise en dernier.

    Meme ordre qu'au rejeu mono-paire : un journal-d'abord laisserait une ligne
    d'entree fantome sans trade, et un etat interne pose apres le journal
    laisserait, si celui-ci tombe, une position engagee que la boucle ne suit
    pas — donc que la cloture de fold ne fermerait pas."""
    decision_id = _decision_id(ctx, pair, ts)
    ctx["ledger"].record_entry(decision_id, pair, qty, entry_px, ctx["variante"].spread_bps, ts)
    ctx["ouvertes"][pair] = {
        "decision_id": decision_id,
        "barrieres": intent.barrieres,
        "entry_px": entry_px,
        "notional": qty * entry_px,
        "entree_ts_ms": ts,
    }
    ctx["journal"].enregistrer(
        decision_id, pair, ts, ACTION_ENTREE, intent.raison,
        # Les DEUX termes du plafond portefeuille au moment ou il a ete
        # applique : sans eux, une exposition relevee dans le ledger ne serait
        # rapportable qu'au capital de depart, jamais au plafond reellement
        # oppose (75 % de l'equity, qui en derive des le premier trade ferme).
        {"qty": qty, "prix": entry_px, "equity": equity, "notional_ouvert": ouvert},
    )


def _tenter_ouverture(ctx: dict, pair: str, intent: Intent, prix: dict, ts: int) -> None:
    """Remplit une intention a l'ouverture du pas courant, sous les plafonds."""
    if len(ctx["ouvertes"]) >= ctx["k_max"]:
        _rejeter(ctx, pair, ts, f"k_max={ctx['k_max']} positions deja ouvertes")
        return
    equity = _equity(ctx, prix)
    if equity is None:
        _rejeter(ctx, pair, ts, "portefeuille non valorisable : une position ouverte ne cote pas")
        return
    entry_px = prix[pair][OUVERTURE]
    _, stop_px = intent.barrieres.prix(entry_px)
    ouvert = _notionnel_ouvert(ctx)
    qty = position_size(equity=equity, entry_px=entry_px, stop_px=stop_px, open_notional=ouvert)
    if qty <= 0.0:
        _rejeter(ctx, pair, ts, "taille nulle : notional sous le minimum ou plafond atteint")
        return
    _engager(ctx, pair, intent, qty, entry_px, ts, equity, ouvert)


def _remplir_en_attente(ctx: dict, indice: int, prix: dict) -> None:
    """Etape 1 du pas : les intentions du pas precedent se remplissent ICI."""
    en_attente, ctx["en_attente"] = ctx["en_attente"], {}
    ts = _ts(ctx, indice)
    for pair, intent in en_attente.items():
        if pair not in prix:
            _rejeter(ctx, pair, ts,
                     "paire sans cotation vivante a l'ouverture : intention abandonnee")
            continue
        _tenter_ouverture(ctx, pair, intent, prix, ts)


def _fermer(ctx: dict, pair: str, prix_sortie: float, ts: int, raison: str) -> None:
    ctx["ledger"].record_exit(
        ctx["ouvertes"][pair]["decision_id"], prix_sortie, ctx["variante"].spread_bps, ts, raison
    )
    del ctx["ouvertes"][pair]


def _fermer_les_touchees(ctx: dict, indice: int, prix: dict) -> None:
    """Etape 2 du pas : barrieres de TOUTES les positions, puis butoir d'horizon.

    Le butoir est `variante.horizon_ms` — l'horizon GELE de la variante, jamais
    une valeur portee par l'intention : sans cela une strategie se donnerait un
    horizon hors grille, et la variante ne bornerait plus rien.

    Une position dont la paire ne cote pas VIVANTE ici n'est ni evaluee ni
    fermee : on ne la valorise ni au prix d'une autre minute, ni au prix
    reporte d'une bougie sans transaction (S6.2). Elle est reprise des que sa
    paire recote, et fermee d'office a la cloture du fold sinon."""
    ts = _ts(ctx, indice)
    for pair, pos in list(ctx["ouvertes"].items()):
        if pair not in prix:
            continue
        touche = evaluer(pos["barrieres"], pos["entry_px"], _bougie(ctx["marche"], pair, indice))
        if touche is not None:
            raison, prix_sortie = touche
            _fermer(ctx, pair, prix_sortie, ts, raison)
            continue
        if ts - pos["entree_ts_ms"] >= ctx["variante"].horizon_ms:
            _fermer(ctx, pair, prix[pair][OUVERTURE], ts, "horizon")


def _verifier_contrat(ctx: dict, intent: Intent, pair: str, ts: int) -> None:
    """Un manquement est un BUG de strategie : journalise ET releve. Le
    transformer en rejet silencieux masquerait le bug.

    Les BARRIERES de l'intention doivent etre EXACTEMENT celles de la variante
    gelee. Sans cette garde, `intent.barrieres` decidait seule du sizing et des
    sorties : mesure du panel, trois variantes gelees a barrieres distinctes
    (tp2/sl1, tp3/sl1,5, tp8/sl8) produisaient des sequences de trades
    identiques au bit pres — meme sha, meme rendement. L'axe que la passe de
    mesure designe comme LE discriminant (l'echelle de barriere : 448,0 ->
    110,5 trades/30 j) etait alors totalement inerte a la campagne, et le gel
    mentait sur ce qu'il gelait."""
    attendues = ctx["variante"].barrieres
    if intent.pair != pair:
        faute = (f"paire {intent.pair!r} etrangere a la paire interrogee {pair!r} : contrat de "
                 "strategie viole — les prix interroges ne valorisent pas une autre paire")
    elif intent.barrieres != attendues:
        faute = (f"barrieres {intent.barrieres} etrangeres a la variante {ctx['variante'].nom!r} "
                 f"qui gele {attendues} : contrat de strategie viole — une campagne qui "
                 "n'oppose pas les barrieres gelees ne teste pas la grille qu'elle declare")
    elif not isinstance(intent.raison, str) or not intent.raison.strip():
        faute = "raison d'entree vide : contrat de strategie viole"
    else:
        return
    _rejeter(ctx, pair, ts, faute, phase="signal")
    raise ValueError(faute)


def _ouvrir_si_possible(ctx: dict, indice: int, prix: dict, fin: int) -> None:
    """Etape 3 du pas : la strategie decide, tant qu'il reste de la place.

    La capacite compte les positions ouvertes ET les intentions en attente :
    une intention est une position a l'ouverture suivante, et l'omettre
    laisserait k_max + len(en_attente) positions coexister. Chaque paire
    interrogee produit une ligne de journal, entree ou rejet ; celles que la
    capacite epuisee laisse de cote sont declarees en bloc (censure).

    L'ORDRE d'interrogation est celui de l'univers du fold — le classement PAR
    VOLUME DU TRAIN — et jamais l'ordre alphabetique. La capacite ne decroit
    que sur une intention ACCEPTEE et la boucle casse des qu'elle est epuisee :
    l'ordre decide donc de QUI est trade. Mesure du panel sur les donnees
    reelles, a k_max=3 : la campagne tradait 1MBABYDOGE, 1000SATS et 1INCH, et
    JAMAIS BTC/USDT — premiere par volume, 52e alphabetiquement. Elle jugeait
    la strategie sur des micro-caps choisies par leur nom, en leur facturant le
    spread MEDIAN de l'univers."""
    capacite = ctx["k_max"] - len(ctx["ouvertes"]) - len(ctx["en_attente"])
    ts = _ts(ctx, indice)
    disponibles = [p for p in ctx["ordre"] if p in prix]
    examinees = 0
    for pair in disponibles:
        if capacite <= 0:
            break
        examinees += 1
        if pair in ctx["ouvertes"] or pair in ctx["en_attente"]:
            continue
        intent = ctx["strategie"].decider(ctx["marche"].vue_a(pair, indice))
        if intent is None:
            _rejeter(ctx, pair, ts, "aucun signal", phase="signal")
            continue
        _verifier_contrat(ctx, intent, pair, ts)
        if indice + 1 >= fin:
            _rejeter(ctx, pair, ts, "aucune ouverture suivante dans le test", phase="signal")
            continue
        ctx["en_attente"][pair] = intent
        capacite -= 1
    if examinees < len(disponibles):
        # Ces paires n'ont pas ete refusees : elles n'ont pas ete VUES. Sans
        # cette ligne, leur absence du journal serait indiscernable d'un refus.
        censurer_kmax(ctx["journal"], _decision_id(ctx, PAIRE_PORTEFEUILLE, ts, "censure"),
                      ts, len(disponibles) - examinees, len(disponibles))


def avancer_un_pas(ctx: dict, indice: int, fin: int) -> None:
    """Un pas de temps, dans l'ordre exact impose par le look-ahead.

    Le pas ne voit QUE les bougies vivantes (S6.2) : une bougie a volume nul
    est absente du dictionnaire de prix, donc invisible au remplissage, aux
    barrieres et a la strategie."""
    prix = ctx["marche"].prix_vivants_a(indice)
    ctx["dernier_vivant"].update({p: v[OUVERTURE] for p, v in prix.items()})
    _remplir_en_attente(ctx, indice, prix)
    _fermer_les_touchees(ctx, indice, prix)
    _ouvrir_si_possible(ctx, indice, prix, fin)


def _derniere_bougie(marche: MarcheAligne, pair: str, indice: int) -> Candle:
    """La bougie VIVANTE de `pair` au pas `indice`, ou a sa derniere cotation
    reelle anterieure. Une bougie a volume nul n'est pas une cotation (S6.2) :
    fermer un fold a son close liquiderait a un prix jamais servi."""
    for j in range(indice, -1, -1):
        try:
            bougie = _bougie(marche, pair, j)
        except KeyError:
            continue
        if bougie.volume > 0.0:
            return bougie
    raise KeyError(f"{pair!r} n'a aucune cotation vivante jusqu'au pas {indice}")


def cloturer_fold(ctx: dict, dernier: int) -> None:
    """Aucune position ne deborde du fold : tout est ferme a la derniere barre.

    10,00 % des entrees a 3 jours deborderaient sinon, et une position
    orpheline bloquerait la reconciliation. Une paire qui ne cote plus est
    fermee a sa DERNIERE cotation VIVANTE connue — jamais au prix d'une autre
    paire, jamais a zero, jamais au prix reporte d'une bougie morte. Seul fill
    au close du moteur : il n'existe pas d'ouverture suivante dans la fenetre
    de test."""
    ts = _ts(ctx, dernier)
    for pair in list(ctx["en_attente"]):
        # Phase propre : sur interruption, la meme paire a pu etre rejetee au
        # remplissage du MEME pas, et deux lignes de meme cle feraient lever
        # l'index d'unicite du journal — masquant l'incident d'origine.
        _rejeter(ctx, pair, ts, "fin de fold : intention jamais executable", phase="cloture")
    ctx["en_attente"].clear()
    for pair in list(ctx["ouvertes"]):
        bougie = _derniere_bougie(ctx["marche"], pair, dernier)
        _fermer(ctx, pair, bougie.close, bougie.open_time_ms, MOTIF_FIN_DE_FOLD)
