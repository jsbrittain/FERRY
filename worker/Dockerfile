FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

WORKDIR /app

RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get upgrade -y && \
    rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --upgrade pip setuptools wheel

RUN useradd --system --create-home --shell /bin/false --uid 1000 ferry

# Install backend as a dependency so worker can import models, services, providers
COPY backend /backend
RUN pip install --no-cache-dir -e /backend

COPY worker/worker /app/worker

# Worker runs as ferry with supplementary docker group from compose
USER ferry
CMD ["python", "-m", "worker.main"]
