FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    tesseract-ocr \
    poppler-utils \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Security: prepare non-root system user and ensure storage directories have proper ownership
RUN groupadd -g 10001 appgroup && \
    useradd -u 10001 -g appgroup -s /bin/sh -d /app appuser && \
    mkdir -p /app/storage/resumes && \
    chown -R appuser:appgroup /app/storage

EXPOSE 5000

ENV PORT=5000
ENV HOST=0.0.0.0

CMD ["python", "run.py"]
