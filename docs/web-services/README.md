# API de PeeWee — fiche projet

1. Piloter et superviser à distance PeeWee, un robot compagnon à domicile (SunFounder PiCrawler), en toute sécurité.
2. L'application web d'exploitation, seul appelant aujourd'hui, avec un jeton d'opérateur ; ni partenaire, ni application mobile. Le robot est appelé par l'API, il ne l'appelle pas.
3. Commander un mouvement (posture, marche, virage) ; déclencher l'arrêt d'urgence ; lire l'état du robot.
4. Posture / mouvement, télémétrie, arrêt d'urgence, pulsation.
5. Tant que l'arrêt d'urgence est actif, tout mouvement est refusé (409).
