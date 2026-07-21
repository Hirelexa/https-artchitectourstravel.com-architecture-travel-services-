FROM python:3.10-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY backend/trip-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=8007
CMD ["sh", "-c", "uvicorn backend.trip-service.app.main:app --host 0.0.0.0 --port ${PORT}"]
