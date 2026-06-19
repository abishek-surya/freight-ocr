FROM python:3.11-slim

# System deps for psycopg2 and image handling.
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user matching the host user (UID/GID 1000).
# This way, files written to bind-mounted volumes are owned by `abish` on the host,
# not by root. Avoids needing sudo to clean up test files.
RUN groupadd -g 1000 app && useradd -u 1000 -g 1000 -m -s /bin/bash app

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

# Switch to non-root user for runtime
USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
