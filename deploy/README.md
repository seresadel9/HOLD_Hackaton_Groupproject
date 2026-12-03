# Deployment Runbook  (owner: D · backend recovery: A)

Fill in REAL values by hour 2. Placeholders below are not provisioned URLs.

| Service | URL | Start command |
|---|---|---|
| Frontend (Streamlit) | https://<frontend-domain> | `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT` |
| Backend (FastAPI) | https://<backend-domain> | `uvicorn src.gpa.api.main:app --host 0.0.0.0 --port $PORT --workers 1` |
| Health check | https://<backend-domain>/health | |
| WhatsApp webhook | https://<backend-domain>/webhooks/whatsapp | (configure in Meta app) |

## Env vars
Frontend: `API_BASE_URL` only (no LLM/provider keys).
Backend: see `.env.example`. Persistent volume mounted at `DATABASE_PATH`.

## Recovery
- Backend down: … (who: A)
- Frontend down: … (who: D)
- Emergency tunnel (presentation-only): …
