#!/usr/bin/env python3
"""Contraintes structurelles de T-Bot, verifiees automatiquement.

Chaque regle repond a un fait mesure du legacy :
  - 403 `except: pass` sur 967 handlers, 93.7% sans aucun log
  - classe Bot de 4234 lignes, _open_position de 749 lignes
  - 247 `or 0.0` substituant une valeur plausible a une donnee absente
"""

import ast
import re
import sys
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


def _substitutions(texte: str, chemin: Path) -> list[str]:
    out = []
    for numero, ligne in enumerate(texte.splitlines(), start=1):
        if ligne.lstrip().startswith("#"):
            continue
        ligne_sans_commentaire = ligne.split("#", 1)[0]
        for motif, nom in MOTIFS_SUBSTITUTION:
            if motif.search(ligne_sans_commentaire):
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
