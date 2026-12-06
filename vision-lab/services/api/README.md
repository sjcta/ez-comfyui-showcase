# Vision Lab API

Independent API prototype for Vision Lab.

Run:

```text
python3 -m vision_lab_api.main
```

Because this service is intentionally dependency-light in the first prototype, run it with the service and core source paths on `PYTHONPATH`:

```text
PYTHONPATH=src:../../packages/vision-core/src python3 -m vision_lab_api.main
```

Endpoints:

- `GET /api/v1/health`
- `GET /api/v1/providers`
- `POST /api/v1/runs`
- `POST /api/v1/assets/images`
