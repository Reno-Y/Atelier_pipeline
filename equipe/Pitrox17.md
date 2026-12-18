# Fiche individuelle — @Pitrox17

> Copiez ce fichier en `equipe/<votre-login>.md` (séquence 0) et complétez-le au fil de l'atelier.
> Cette fiche compte dans votre note individuelle : soyez précis et honnête.

## Rôle(s)

John Zhan — API (dépôt des fichiers et suivi des traitements).

## Ce que j'ai livré

| PR | Titre | Issue fermée |
|---|---|---|
| [#6](https://github.com/Reno-Y/Atelier_pipeline/pull/6) | chore(team): add Pitrox17 as API | Aucune (Refs #1) |
| [#15](https://github.com/Reno-Y/Atelier_pipeline/pull/15) | Mise à jour de ma fiche individuelle | Aucune (Refs #1) |
| [#19](https://github.com/Reno-Y/Atelier_pipeline/pull/19) | Dépôt de fichiers, suivi des jobs et métriques | [#18](https://github.com/Reno-Y/Atelier_pipeline/issues/18) |

## Les reviews que j'ai faites

| PR relue | Ce que j'ai vérifié / proposé |
|---|---|
| [#8](https://github.com/Reno-Y/Atelier_pipeline/pull/8#pullrequestreview-6412900660) | J'ai comparé `compose.yml` au schéma d'architecture. Seuls l'API et Prometheus sont sur les deux réseaux `front` et `back`. |
| [#10](https://github.com/Reno-Y/Atelier_pipeline/pull/10) | J'ai comparé le contrat aux tests de l'API et [proposé de tester un fichier de 10 Mo](https://github.com/Reno-Y/Atelier_pipeline/issues/9#issuecomment-7843838805) pour tenir compte des en-têtes multipart. |

## Une difficulté rencontrée et comment je l'ai résolue

Flask compte les en-têtes multipart dans la taille de la requête. Une limite de 10 Mo rejetait donc aussi un fichier de 10 Mo. J’ai réservé 64 Kio supplémentaires pour la requête et vérifié séparément la taille du fichier. Le test accepte 10 Mo et refuse un octet de plus avec un code 413.

## Ce que j'ai appris d'un autre rôle

La relecture de Renaud (CI & Ops) m’a montré comment vérifier une option de Gunicorn dans l’image construite. J’ai contrôlé la présence de `--no-control-socket` dans `gunicorn --help`, puis vérifié que Compose indique `healthy` et que `/healthz` renvoie la version attendue.

## Score `./scripts/check.sh api` en fin d'atelier

```text
━━ Rôle API (api/)
  ✅ Image localhost:5000/pipeline-api:1.0.0 construite
  ✅ L'image tourne avec un utilisateur non-root (USER 10001)
  ✅ Dockerfile multi-stage (≥ 2 FROM)
  ✅ Image < 200 Mo (actuellement 195 Mo)
  ✅ HEALTHCHECK présent dans l'image
  ✅ GET /healthz → 200 {"status": "ok"}
  ✅ POST /upload → 202 + job_id
  ✅ GET /status/<id> → 200 (et 404 si inconnu)
  ✅ GET /metrics expose uploads_total, http_requests_total, upload_bytes
  ✅ Tests unitaires api/ (pytest)

━━ Score
  api     10 / 10
```

[Mesure intermédiaire et test de bout en bout](https://github.com/Reno-Y/Atelier_pipeline/actions/runs/50331430931/job/155259815895) sur `main` à `6e51797` avec le Worker de la PR #21 (`af3cc8e`). À revérifier sur la version finale.
