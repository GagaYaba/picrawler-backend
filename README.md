# picrawler-backend

![CI](https://github.com/GagaYaba/picrawler-backend/actions/workflows/ci.yml/badge.svg)

API de pilotage et de supervision de PiWee, robot compagnon construit sur le SunFounder PiCrawler. Elle fait le lien entre l'application web ([picrawler-frontend](https://github.com/GagaYaba/picrawler-frontend)) et le robot. Dépôt du projet : [picrawler-control](https://github.com/GagaYaba/picrawler-control).

## Architecture

Le matériel est derrière une seule interface, `RobotPort`. Le reste du backend ne dépend que de cette interface.

- `SafeRobot` enveloppe toute implémentation de `RobotPort` : vitesse de 20 à 70, 0,25 s entre deux actions, une commande à la fois, arrêt d'urgence immédiat, position assise à la perte de liaison.
- `ConnectionWatchdog` : l'interface d'exploitation appelle `PUT /v1/heartbeat` régulièrement. Sans battement pendant `HEARTBEAT_TIMEOUT_S` secondes (2 par défaut), le robot s'assoit.
- `SimulatedRobot` : implémentation en mémoire (posture, arrêt d'urgence, pose estimée) réservée aux tests et aux vérifications locales. Elle ne reproduit pas les effets mécaniques comme la dérive.
- Les tests de contrat (`tests/contract/`) s'appliquent à chaque implémentation de `RobotPort`.

## Structure

| Chemin | Contenu |
|---|---|
| `src/picrawler_backend/domain/` | Interface `RobotPort`, types de données et couche de sécurité, sans dépendance à un framework |
| `src/picrawler_backend/adapters/` | Implémentations de `RobotPort` |
| `src/picrawler_backend/api/` | Application FastAPI |
| `tests/unit/` | Tests unitaires |
| `tests/api/` | Tests de l'API |
| `tests/contract/` | Comportement exigé de toute implémentation de `RobotPort` |

## API

| Route | Méthode | Rôle |
|---|---|---|
| `/health` | GET | État du service, sans jeton |
| `/v1/heartbeat` | PUT | Battement de l'interface d'exploitation |
| `/v1/telemetry` | GET | Mesures du robot |
| `/v1/posture` | PUT | Posture cible (assis, debout) |
| `/v1/movements` | POST | Déplacement (marche, rotation), par `SafeRobot` |
| `/v1/movements` | GET | Historique des mouvements, du plus récent au plus ancien, paginé (`page`, `limit` ≤ 100) |
| `/v1/movements/{id}` | GET | Un mouvement de l'historique |
| `/v1/emergency-stop` | PUT | Enclenche (`active: true`) ou relâche l'arrêt d'urgence |

Contrat de référence : `docs/web-services/openapi.yaml`. Champs JSON en camelCase, erreurs en `application/problem+json`.

Toutes les routes `/v1` exigent l'en-tête `Authorization: Bearer <API_TOKEN>`.

## Installation et lancement

Python 3.12 ou plus.

```
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
export ROBOT_MODE=simulated MOVEMENT_LOG_PATH=data/movements.jsonl API_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
uvicorn --factory picrawler_backend.api:create_app --reload
```

Windows (PowerShell) : remplacer la troisième commande par `$env:ROBOT_MODE="simulated"; $env:MOVEMENT_LOG_PATH="data/movements.jsonl"; $env:API_TOKEN="<jeton d'au moins 32 caractères>"`.

`ROBOT_MODE`, `MOVEMENT_LOG_PATH` et `API_TOKEN` sont obligatoires : sans elles, l'API refuse de démarrer. L'API écoute sur `http://localhost:8000` ; `GET /health` répond sans jeton.

## Configuration

Copier `.env.template` vers `.env`. Ne jamais versionner `.env` ni aucun secret.

| Variable | Rôle |
|---|---|
| `ROBOT_MODE` | Implémentation du robot. Obligatoire, sans valeur par défaut : l'API refuse de démarrer sans elle. Valeur acceptée : `simulated` |
| `MOVEMENT_LOG_PATH` | Fichier journal des mouvements (historique et audit), une ligne JSON par mouvement accepté. Obligatoire, sans valeur par défaut |
| `API_TOKEN` | Jeton d'exploitation, d'au moins 32 caractères |
| `HEARTBEAT_TIMEOUT_S` | Délai sans battement avant la position assise (2 par défaut) |
| `CORS_ORIGINS` | Origines de navigateur autorisées, séparées par des virgules. Vide : aucune origine autorisée |

## Vérifications

```
ruff check .
ruff format --check .
python -m pytest
```

La CI exécute ces commandes, ainsi que `pip-audit` et Spectral sur le contrat OpenAPI (`npx @stoplight/spectral-cli lint docs/web-services/openapi.yaml`), sur Python 3.12 et 3.13. Une couverture inférieure à 80 % fait échouer les tests.

## Branches

Le développement se fait sur `develop`. Les branches de travail (`feat/`, `fix/`, `chore/`, `docs/`, `refactor/`, `ci/`, `test/`) partent de `develop` et sont fusionnées par pull request. `main` reçoit les versions, repérées par un tag sémantique.
