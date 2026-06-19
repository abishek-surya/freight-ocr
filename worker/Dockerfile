FROM python:3.11-slim

# System deps:
# - gcc, libpq-dev: needed for psycopg2 (Postgres driver) to compile
# - libgl1, libglib2.0-0: needed by OpenCV (which PaddleOCR uses)
# - libgomp1: OpenMP runtime, needed by PaddlePaddle
# - poppler-utils: PDF to image conversion
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user matching the host user (UID/GID 1000).
RUN groupadd -g 1000 app && useradd -u 1000 -g 1000 -m -s /bin/bash app

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# PaddleOCR/PaddleX downloads font files into its own package directory at
# runtime. As a non-root user this fails with PermissionError. Make the fonts
# directory writable for our app user so font downloads succeed.
# This is a known PaddleOCR quirk — it should use a user-writable cache path
# but uses the package install path instead. Worth filing upstream.
RUN mkdir -p /usr/local/lib/python3.11/site-packages/paddlex/utils/fonts \
    && chown -R app:app /usr/local/lib/python3.11/site-packages/paddlex/utils/fonts

COPY app/ ./app/

# PaddleOCR caches models in $HOME/.paddlex by default.
ENV HOME=/cache
RUN mkdir -p /cache && chown -R app:app /cache

USER app

CMD ["python", "-m", "app.worker"]
