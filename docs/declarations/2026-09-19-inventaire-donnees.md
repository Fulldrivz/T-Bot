# Inventaire des données T-Bot — ce que l'on possède, ce qui est irremplaçable, comment ne rien perdre

> Déclaration factuelle du 2026-09-19 (Claude Code, tâche DATA-001 de `BRAINSTORM.md`).
> Demande du propriétaire, verbatim : « arriver à un bot de confiance **sans perdre ce que
> l'on a comme données** ». Ce document mesure ; il ne déplace rien, ne supprime rien, ne
> télécharge rien. Les trois gestes qui exigent une décision du propriétaire sont marqués ★.

## 1. Faits mesurés le 2026-09-19

| Fait | Mesure | Conséquence |
|---|---|---|
| Dépôt distant Git | `git remote -v` : **aucun** | aucune sauvegarde du code vérifiable depuis ce dépôt |
| Time Machine | `tmutil destinationinfo` : **aucune destination** | **aucune sauvegarde vérifiée** des données (une copie faite à la main ailleurs n'est pas exclue : à confirmer par le propriétaire) |
| iCloud | `data` est un lien vers `data.nosync` (commit 6a68818) | les parquets ne sont plus évincés, mais ils ne sont plus synchronisés non plus |
| Disque | 32 Go libres sur 460 Go (93 % plein) | espace contraint : avant toute campagne ou extension, chiffrer le budget de pic et de marge (la campagne 2 a laissé 21 Go, hors pics de calcul) ; une copie locale intégrale du magasin (39 Go) ne tient pas sur ce disque |
| Magasin | `data.nosync` = **39 Go** | voir §2 |
| Branche | `master` @ `fae28b6`, 9 entrées non suivies (recherche du 2026-09-09) | le code de recherche n'est ni commité ni sauvegardé |

## 2. Inventaire du magasin et classement pour la sauvegarde

Tailles : `du -sh` du 2026-09-19.

| Contenu | Taille | Reproductible ? | Priorité |
|---|---:|---|---|
| `registre_campagnes.jsonl`, `grille_gelee.json`, `grille_gelee_v2.json`, `grille_mesures.json`, `grille_candidate.md`, `campagne_*_c02.md`, `campagne_*_c03.md`, `rapport_extension.md`, `klines_archives_manifest.json`, `signaux_candidats*` | < 10 Mo | **NON** — ce sont les preuves des verdicts (4 lignes de registre, 2 gels, 2 campagnes) | 1 |
| `bases/bb85fe37-3fa7d23c/` (campagne 1) | 4,3 Go | NON — ledger + journaux de la campagne 1 (SHA git ac3c34d) | 2 |
| `bases/bb85fe37-a770c766/` (campagne 2) | 21 Go | NON — ledger + 68 journaux gz, ~11 h de calcul, SHA git 6a68818 | 2 |
| `recherche/` (3 dossiers du 2026-09-09) | 705 Mo | NON — cache source, déclarations empreintées, résultats ; des heures de calcul | 2 |
| `klines/` (669 parquets, 2020-06 → 2026-08) | 12 Go | OUI depuis `data.binance.vision` via le manifeste (24 971 couples, sha256 des archives) — **MAIS** le registre scelle l'empreinte du magasin `a770c76620645e68`, qui dépend des octets parquet (version pyarrow) : à traiter comme NON reproductible à l'identique | 3 |
| `visuel/` | 861 Mo | OUI (`scripts/poste_visuel.py`) | 4 |
| `campagne2_2026-09-08.log`, `marche_extension_2026-09-07.log`, `telechargement.log`, `mesure_signaux*.log` | < 100 Ko | NON (traces) | 3 |
| code non suivi : `tbot/recherche/`, `tests/recherche/`, `scripts/explorer_*.py`, 4 docs, `requirements-recherche.txt` | — | NON | 1 |

Total à sauvegarder : **~39 Go** (tout `data.nosync`) + le dépôt Git.

## 3. Empreintes SHA-256 des fichiers de priorité 1-2 (relevées le 2026-09-19)

Chemins relatifs à `data.nosync/`. Les trois empreintes « protégées » par les scripts de
recherche (`grille_gelee_v2.json`, `registre_campagnes.jsonl`,
`bases/bb85fe37-a770c766/ledger.sqlite`) sont identiques à celles consignées dans les
`declaration.json` du 2026-09-09 et à celles relevées par Codex le 2026-09-19.

<!-- sha256 -->
```
ab7c7d204c8bf06d7c3c89ba6a556bfa4faf22ddeb122247893a79c7b34ed7a1  registre_campagnes.jsonl
631c02d2f31799534d128a0ce52864c284a8acb3981346c70a07dc3634e54fc7  grille_gelee.json
f7ce2205c2e98e90e4cac063267f09fe14c1ee7ee5257c144ecd3e3dfe8f827c  grille_gelee_v2.json
0afc5063f7200dce8fe8ccadf5bd5fd9dd7e7b80c7edcf4ea1d857a02bbac5e2  grille_mesures.json
035b513f7ead7df80ef74b69bc3fe38620ca6e780766337fd1539e4a069c750d  grille_candidate.md
ab9f23969c4a81ebff190c28f6175c6aba23d2586bca8383a8be94828ede407a  campagne_bb85fe3790ef720d_c02.md
6cd2fdc516f04db165709d0b0e1be893d9edb71e3739ac65ed594233cca7edac  campagne_bb85fe3790ef720d_c03.md
c7bb4e2928ca51f2668c6f80245b2fc1ac8b238999b38fafcad1fce7e49a094b  rapport_extension.md
2767a6c9e2ab20c46a1b8c4340286443344f3752a6b039b2f142770c70f4d067  klines_archives_manifest.json
b3150f19797f6e2e62c11cf6a7a2c00d05c4082e33e01c940796e5139945c39e  signaux_candidats.json
fb3d4750e8185dc3ad76405fa0ccc0b923344a3a2458e0febae9e9fff4c0dd6e  signaux_candidats.md
e3c77e0c3bfced184bba0a94e774afe057e5221c0789b88b01d860025c5884e4  bases/bb85fe37-3fa7d23c/ledger.sqlite
4572d562d00b25d0145908c0173b38037f6805bea7001ffda76ec359a998e27d  bases/bb85fe37-a770c766/ledger.sqlite
4c9a9e1373f4418d93342522355375175d39f31db7e71ae723e11b6b5ca9bbe4  recherche/prevision_bougies_btc_v0_20260909/declaration.json
01e2bbb10a5b804cc0fd14611b7e6226402a4890b6fcbe0a7581f0a9cf858ea9  recherche/resistance_btc_v0_20260909/declaration.json
e23db91428d025169437a46574e5e08531d332918013873e015112af2bc88f4f  recherche/prevision_bougies_btc_v0_20260909/resultats.json
daeaf9c37c8cceb8f21812617073056469e51d30d20836a31e561b5180ac1d32  recherche/resistance_btc_v0_20260909/resultats.json
76592972e765464b4d410fba10d7e721a55845d133fd88e29f4d73b1f9359dee  recherche/exploration_source_20260909/rapport.md
b54b486623eb17ca6c9f50ae935019274badce96523952f1031a9cf6e2037697  recherche/prevision_bougies_btc_v0_20260909/rapport.md
90d94cf66bc20e56005a273501058c7bc302f1f2bfe342d85f7ad253974fe1d9  recherche/resistance_btc_v0_20260909/rapport.md
```
<!-- /sha256 -->

Vérification (sur l'original ou sur une copie, depuis la racine du dépôt) :

```sh
sed -n '/^<!-- sha256 -->$/,/^<!-- \/sha256 -->$/p' docs/declarations/2026-09-19-inventaire-donnees.md \
  | grep -E '^[0-9a-f]{64} ' | (cd data.nosync && shasum -a 256 -c -)
```

Empreinte du magasin de bougies (celle que le registre scelle à chaque verdict,
`scripts/excedents_campagne.py::empreinte_donnees`, sha256 des 669 parquets) :
`a770c76620645e68` = registre ligne 4 (campagne 2). **Recalculée le 2026-09-19 sur le magasin
actuel : `a770c76620645e68`, identique** — le magasin d'aujourd'hui est bit-identique à celui
qui a rendu le dernier verdict (18 s de calcul). Recalcul sur une copie :

```sh
.venv/bin/python -c "import sys; sys.path.insert(0,'.'); from pathlib import Path; \
from scripts.excedents_campagne import empreinte_donnees; print(empreinte_donnees(Path('<copie>/klines')))"
```

L'empreinte `3fa7d23c6de1b060` (lignes 1-3 du registre) est celle du magasin AVANT l'extension
arrière SP10 ; ce magasin-là n'existe plus tel quel, il est contenu dans l'actuel.

## 4. Doublons iCloud : inoffensifs, vérifiés, à ranger (★3)

Pendant la marche à reculons du 2026-09-07 (5 h 31, `data/` encore dans iCloud), iCloud a
produit dix copies de conflit `klines_archives_manifest N.json` (N = 2…12, 25 Mo au total)
et un dossier vide `data 2/` à la racine du projet. Vérifié le 2026-09-19 :

| Fichier | Entrées | Absentes du principal | SHA divergents |
|---|---:|---:|---:|
| manifest 2 … 8 | 681 → 8 487 | 0 | 0 |
| manifest 10, 11, 12 | 20 594 / 23 023 / 19 788 | 0 | 0 |
| **principal** `klines_archives_manifest.json` | **24 971** | — | — |

Chaque copie est un sous-ensemble strict du manifeste principal (instantanés successifs de
la marche). Le code ne lit que `klines_archives_manifest.json`
(`scripts/marche_archives.py::NOM_MANIFESTE`). Elles ne portent aucune information
supplémentaire.

★3 — Proposition : les **déplacer** (jamais supprimer) vers
`data.nosync/_doublons_icloud_2026-09-07/`, avec `data 2/`. Geste réversible, à faire
uniquement sur accord du propriétaire.

## 5. Runbook de sauvegarde (à exécuter quand ★1 et ★2 sont décidés)

★1 — **Dépôt distant privé.** Le propriétaire crée un dépôt privé (GitHub ou autre), puis :

```sh
git remote add origin <url-privee>
git push -u origin master
# après GIT-001 (commit de la recherche sur sa branche) :
git push origin recherche/exploratoire-2026-09-09
```

Le `.gitignore` exclut `/data/` et `/data.nosync/` : le dépôt distant ne contient jamais
les données, seulement le code, les docs et les déclarations.

★2 — **Copie du magasin sur un disque externe** (≥ 64 Go libres, APFS ou exFAT), **source au
repos** (aucune campagne, extension, téléchargement, passe de recherche ni suite de tests en
cours ; aucun SQLite ouvert en écriture), puis vérification indépendante de la copie.
Deux manifestes de fichiers ne garantissent rien sur une base qui change pendant la copie :
si un ledger SQLite devait être copié à chaud, passer par un instantané cohérent
(`sqlite3 <ledger> ".backup '<destination>'"`) avant `rsync`.

```sh
# 0. pré-conditions : volume réellement monté (jamais de pseudo-copie sur le disque interne
#    sous /Volumes), chemins cités (un nom de disque peut contenir des espaces), source au repos
DEST="/Volumes/<disque>"
mount | grep -qF " on ${DEST} (" || { echo "volume non monte : arret"; exit 1; }
pgrep -fl "lancer_campagne|etendre_magasin|telecharger_univers|mesurer_signaux|explorer_|pytest" \
  && { echo "processus actif sur les donnees : arret"; exit 1; }
lsof +D /Users/khalled/Desktop/T-Bot/data.nosync 2>/dev/null | grep -q . \
  && { echo "fichiers ouverts dans le magasin : arret"; exit 1; }

# 1. copie intégrale, préservant horodatages et permissions (le lien `data` n'est pas suivi)
rsync -a --checksum --itemize-changes /Users/khalled/Desktop/T-Bot/data.nosync/ "${DEST}/tbot-data/"

# 2. manifeste complet des deux côtés, tri en locale C des deux côtés, puis diff (vide = copie fidèle)
( cd /Users/khalled/Desktop/T-Bot/data.nosync && find . -type f -exec shasum -a 256 {} + | LC_ALL=C sort -k2 ) > "${DEST}/tbot-data.original.sha256"
( cd "${DEST}/tbot-data" && find . -type f -exec shasum -a 256 {} + | LC_ALL=C sort -k2 ) > "${DEST}/tbot-data.copie.sha256"
diff "${DEST}/tbot-data.original.sha256" "${DEST}/tbot-data.copie.sha256" && echo "copie fidele"

# 3. l'empreinte du registre, recalculée sur la copie (voir §3) : doit rendre a770c76620645e68
```

Cadence proposée ensuite : une copie après chaque campagne, chaque extension du magasin et
chaque passe de recherche ; la vérification §3 avant et après.

## 6. Règles de conservation (rappel de la doctrine, rien de nouveau)

- La **réserve scellée** (frontière `frontiere_reserve_ms` = 1772644740000, soit
  2026-03-04T17:19Z, dans `grille_gelee_v2.json`) et les mois postérieurs au 2026-09-01
  restent **non lus** par toute mesure, passe ou visualisation. Seule
  `scripts/telecharger_univers.py` les prolonge.
- `data/klines/` est en lecture seule pour tout script hors téléchargement/extension.
- Jamais `git add -A` ; `data/` et `data.nosync/` restent ignorés.
- Le registre est append-only ; il est à 4 lignes et le budget α est épuisé : aucune ligne
  supplémentaire n'est lisible. Le préserver tel quel EST le résultat du projet crypto.

## 7. Décisions attendues du propriétaire

- ★1 Créer un dépôt distant privé et y pousser `master` (et la branche de recherche après
  GIT-001).
- ★2 Désigner un disque externe (≥ 64 Go libres) pour la copie de `data.nosync`.
- ★3 Autoriser le déplacement (non la suppression) des dix manifestes doublons et de
  `data 2/` vers `data.nosync/_doublons_icloud_2026-09-07/`.
- ★4 Autoriser un **commit local** des 9 entrées non suivies de la recherche du 2026-09-09
  sur une branche dédiée (`recherche/exploratoire-2026-09-09`, chemins explicites, jamais
  `git add -A`), après les deux retouches mineures notées en revue (CC-002 de
  `BRAINSTORM.md`). Sans ce commit, ce code n'est protégé par rien. Aucun des deux agents ne
  commite sans cette demande explicite.

## 8. Ce que ce document n'a PAS fait

Aucun fichier déplacé, supprimé, renommé ou téléchargé. Aucune donnée de la réserve lue.
Aucune campagne, passe ou mesure lancée. Le seul écrit est ce fichier.
