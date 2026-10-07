# Pinned deliberately: the host may run a newer Python than some wheels ship for.
# The container is the reproducible target -- "git clone && docker compose up".
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
COPY tests ./tests
# Operator scripts (S2-B's ingest-rate report) need to be runnable *somewhere*.
# Without this they existed only in the repo: the host has no psycopg and the
# image had no scripts/, so the one deliverable whose acceptance criterion is
# "run it and write the numbers down" could not be run at all.
COPY scripts ./scripts

# Non-root: the crawler needs no write access to anything but its own stdout.
RUN useradd --create-home --uid 1000 appuser && chown -R appuser:appuser /app
USER appuser

CMD ["python", "-m", "lol_intel.crawler"]
