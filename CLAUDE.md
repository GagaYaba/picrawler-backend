# picrawler-backend

API FastAPI de PeeWee. Hexagonal : `domain/` sans framework ; matériel derrière `RobotPort`, IA derrière `AIPort`.

Vérifier avant de finir (coller les lignes de résumé) :
    pip install -e ".[dev]"
    ruff check .
    ruff format --check .
    python -m pytest          # couverture ≥ 80 %

Règles :
- Tout mouvement passe par `SafeRobot` ; ses limites (vitesse 20 à 70, 0,25 s, une commande à la fois, arrêt immédiat, assis à la perte de liaison) ne changent pas sans accord écrit.
- L'IA ne produit jamais de commande de servo : {texte, émotion dans une liste fermée} seulement.
- `SimulatedRobot` et `FakeAI` servent aux tests uniquement ; jamais de valeur simulée renvoyée par l'API en fonctionnement.
- Toute nouvelle implémentation de port rejoint les tests de contrat.
- Code et commentaires en anglais ; aucun secret (variables dans `.env.template`).
- Branches depuis `develop`, commits Conventional Commits en anglais.
- Aucune attribution à un assistant IA dans les commits, les descriptions et les commentaires de PR : pas de Co-Authored-By, Claude-Session, « Requested by » ni « Generated with Claude Code ». Le sujet IA du produit (module IA, assistant embarqué) n'est pas concerné.
