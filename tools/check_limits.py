#!/usr/bin/env python3
"""Contraintes structurelles de T-Bot, verifiees automatiquement.

Chaque regle repond a un fait mesure du legacy :
  - 403 `except: pass` sur 967 handlers, 93.7% sans aucun log
  - classe Bot de 4234 lignes, _open_position de 749 lignes
  - 247 `or 0.0` substituant une valeur plausible a une donnee absente
"""

import ast
import io
import re
import sys
import tokenize
from pathlib import Path

MAX_LIGNES_FICHIER = 400
MAX_LIGNES_FONCTION = 60
MOTIFS_SUBSTITUTION = [
    (re.compile(r"\bor\s+0\.0\b"), "or 0.0"),
    (re.compile(r"\bor\s+0\b(?!\.)"), "or 0"),
    (re.compile(r"_finite\([^,]+,\s*0\.0\)"), "_finite(x, 0.0)"),
]


def _except_pass(arbre: ast.AST, chemin: Path) -> list[str]:
    out = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.ExceptHandler):
            corps_utile = []
            for n in noeud.body:
                if isinstance(n, ast.Pass):
                    continue
                if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
                    continue
                corps_utile.append(n)
            if not corps_utile:
                out.append(f"{chemin}:{noeud.lineno}: except: pass interdit")
    return out


def _fonctions_trop_longues(arbre: ast.AST, chemin: Path) -> list[str]:
    out = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.FunctionDef | ast.AsyncFunctionDef):
            longueur = (noeud.end_lineno or noeud.lineno) - noeud.lineno + 1
            if longueur > MAX_LIGNES_FONCTION:
                out.append(
                    f"{chemin}:{noeud.lineno}: fonction > 60 lignes "
                    f"({noeud.name} fait {longueur})"
                )
    return out


def _sans_commentaires(texte: str) -> dict[int, str]:
    """Renvoie {numero_de_ligne: ligne privee de sa partie commentaire}.

    `tokenize` distingue un vrai commentaire d'un '#' situe dans une chaine.
    Un `split('#')` naif produit un faux negatif sur `s = 'text#x' or 0.0`.
    """
    lignes = dict(enumerate(texte.splitlines(), start=1))
    try:
        jetons = list(tokenize.generate_tokens(io.StringIO(texte).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # Repli fail-closed : on garde les lignes entieres, quitte a sur-signaler.
        # Ne jamais sous-signaler dans un garde-fou.
        return lignes
    for jeton in jetons:
        if jeton.type == tokenize.COMMENT:
            ligne, colonne = jeton.start
            if ligne in lignes:
                lignes[ligne] = lignes[ligne][:colonne]
    return lignes


def _substitutions(texte: str, chemin: Path) -> list[str]:
    out = []
    lignes_sans_commentaires = _sans_commentaires(texte)
    for numero, ligne in lignes_sans_commentaires.items():
        for motif, nom in MOTIFS_SUBSTITUTION:
            if motif.search(ligne):
                out.append(f"{chemin}:{numero}: substitution interdite ({nom})")
    return out


def verifier(racine: Path) -> list[str]:
    violations: list[str] = []
    for chemin in sorted(Path(racine).rglob("*.py")):
        texte = chemin.read_text(encoding="utf-8")
        lignes = texte.count("\n") + 1
        if lignes > MAX_LIGNES_FICHIER:
            violations.append(f"{chemin}: fichier > 400 lignes ({lignes})")
        try:
            arbre = ast.parse(texte, filename=str(chemin))
        except SyntaxError as e:
            violations.append(f"{chemin}: syntaxe invalide ligne {e.lineno}")
            continue
        violations += _except_pass(arbre, chemin)
        violations += _fonctions_trop_longues(arbre, chemin)
        violations += _substitutions(texte, chemin)
    return violations


if __name__ == "__main__":
    racine = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tbot")
    problemes = verifier(racine)
    for p in problemes:
        print(p)
    print(f"\n{len(problemes)} violation(s)")
    sys.exit(1 if problemes else 0)
