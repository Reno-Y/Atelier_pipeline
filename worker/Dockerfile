# syntax=docker/dockerfile:1

# --- Stage 1 : builder (installe les dépendances dans un venv) ---
FROM python:3.12.16-slim-trixie AS builder
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
# --only-binary : wheels uniquement, aucun setup.py exécuté au build (SonarCloud docker:S8541)
RUN pip install --no-cache-dir --only-binary :all: -r requirements.txt

# --- Stage 2 : image finale minimale ---
FROM python:3.12.16-slim-trixie
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin worker
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY worker.py .
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1
USER 10001
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9100/metrics', timeout=2)"]
CMD ["python", "worker.py"]
