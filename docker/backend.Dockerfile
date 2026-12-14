# Same Python version as the local tests; the pinned numpy needs 3.12 or newer
FROM python:3.13-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy and install python dependencies
COPY requirements.txt requirements-local-models.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Hugging Face embeddings and rerankers (CPU build of PyTorch): LOCAL_MODELS=true docker compose build backend
ARG LOCAL_MODELS=false
RUN if [ "$LOCAL_MODELS" = "true" ]; then \
      pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-local-models.txt; fi

# Copy application code
COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
