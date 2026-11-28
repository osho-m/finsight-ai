# Deployment

FinSight runs as one Docker image. The default command starts the Streamlit UI on port 8501. Start the API from the same image with `uvicorn api:app --host 0.0.0.0 --port 8000`.

Every host needs outbound network access. On first start the app loads the SEC snapshot from `data/snapshot/`, then downloads prices and news, which takes a few minutes for the full price history. With the default SQLite database this happens again after every restart; set `DATABASE_URL` to Postgres to keep the data.

## Hugging Face Spaces (UI)

The live demo is the Docker Space [oshom/finsight-ai](https://huggingface.co/spaces/oshom/finsight-ai). Its settings (`sdk: docker`, `app_port: 8501`) live in `deploy/space-header.md`, the YAML front matter the Space needs at the top of its README. The file is kept out of the GitHub README because GitHub renders it as a table. The Hub rejects a push if `emoji` is not a real emoji or `short_description` is longer than 60 characters.

The Space keeps its own git history. `deploy/sync_space.sh` builds one commit on top of it with main's files and the header added to the README, so publishing is a normal push:

```bash
git remote add space https://huggingface.co/spaces/oshom/finsight-ai   # once
commit=$(deploy/sync_space.sh)
git push space "$commit":refs/heads/main
```

Optional Space secrets:

- `OPENAI_API_KEY`, or the `FINSIGHT_LLM_*` variables: generated RAG answers and LLM headline sentiment.
- `FINNHUB_API_KEY`: a full 30-day news window.

## Docker Compose (UI, API and Postgres)

```bash
docker compose up --build
```

The UI is on http://localhost:8501 and the API on http://localhost:8000. Both bind to 127.0.0.1 only. The API loads the snapshot into Postgres on its first start, and the UI waits for the API's health check. Settings pass through from your shell or a `.env` file; see `.env.example`.

## API only (Render, Railway, any container host)

```bash
uvicorn api:app --host 0.0.0.0 --port $PORT
```

Before exposing the API:

- set `FINSIGHT_API_KEYS`, or every endpoint except `/` and `/metrics` stays open;
- set `DATABASE_URL` to a Postgres URL (`postgresql+psycopg://...`);
- point the health check at `GET /`, and Prometheus at `GET /metrics`.

`render.yaml` describes this setup for Render. The rate limiter counts per process, so each replica enforces its own limit.

## Refreshing data

- SEC data: `python -m finsight.ingest --export-snapshot` (set `SEC_USER_AGENT` first), then commit `data/snapshot/`.
- Calibration: `python -m finsight.backtest`, then commit `data/calibration.json`. A running server picks up the new file without a restart.
