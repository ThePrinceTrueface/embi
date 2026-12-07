# AGENTS.md — Conventions et Méthodes de Travail (Embi AI)

Ce fichier définit les règles de travail à suivre dans ce dépôt pour toute session future.

## 1. Workflow Git & Versioning

- **Branches :**
  - `main` est réservée aux états stables et validés.
  - Le développement courant se fait sur `dev`.
  - Pour chaque modification contextuelle importante (nouvelle fonctionnalité, correctif isolé, refonte), créer une branche dédiée depuis `dev` (ex. `feat/<nom>`, `fix/<nom>`, `docs/<nom>`), puis fusionner dans `dev` une fois validée.
- **Commits :**
  - Toujours commiter à la fin de chaque tâche vérifiée (y compris pour un correctif isolé), avec un message clair et conventionnel (`feat: ...`, `fix: ...`, `chore: ...`, `docs: ...`).
  - Ne jamais commiter de secrets, clés API, fichiers temporaires IDE (`*.session.code.cmd`), artefacts de build (`dist/`) ou médias téléchargés (`downloads/`).
- **Tags :**
  - Créer un tag Git annoté (`git tag -a vX.Y.Z -m "..."`) uniquement lorsqu'un ensemble significatif de changements forme un état stable et nettement avancé par rapport à la version précédente.

## 2. Environnement & Shell (Windows PowerShell + `uv`)

- **Gestionnaire Python :** toujours utiliser `uv run` pour exécuter les outils et tests (`uv run pytest`, `uv run ruff`, `uv run embi`, `uv sync`).
- **PowerShell :** utiliser `;` pour séparer des commandes dans une même ligne (ne pas utiliser `&&` ni d'utilitaires Unix absents comme `head`).

## 3. Contrôle Qualité (obligatoire avant tout commit de code)

Exécuter dans cet ordre et vérifier que tout passe sans erreur :

```powershell
uv run ruff format src tests; uv run ruff check src tests; uv run pytest --tb=short -q
```

- Respecter les règles Ruff configurées dans `pyproject.toml` (notamment `B008` avec `Annotated[..., typer.Option(...)]` pour les options Typer non primitives, `SIM102`, longueur de ligne max 100).
- Tout nouveau comportement ou correctif doit être couvert par des tests unitaires dans `tests/` (avec mocks pour `yt-dlp`, `ffmpeg` et les appels IA).

## 4. Principes Produit & Architecture Embi AI

- **Déterminisme avant tout :** l'IA (`src/embi/ai/`) interprète l'intention et produit une proposition structurée ; la résolution (`src/embi/planning/`), la validation (`validation.py`) et l'exécution (`src/embi/execution/`) restent strictement déterministes.
- **Miniatures (`-t` / `--thumbnail`) :** intégrées dans le conteneur média par défaut (`ThumbnailMode.EMBED`), avec repli automatique en `sidecar` sur les conteneurs incompatibles (ex. `webm`).
- **Langues :** correspondance hiérarchique via `src/embi/planning/language.py` (`fr` ↔ `fr-FR`, `en` ↔ `en-EN`/`en-US`, etc.) pour les pistes audio et les sous-titres.
- **Configuration & Setup :** toute nouvelle capacité configurable doit être exposée proprement dans `EmbiConfig` (`src/embi/config/settings.py`), prise en charge dans `embi setup` (`src/embi/cli/commands/system.py`) et documentée dans `README.md`.
