# Build from the repository root: docker build -f gaianet-ingestor/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home gaianet && mkdir /app/data && chown gaianet /app/data
COPY backend/gaianet ./gaianet
COPY gaianet-ingestor/main.py ./main.py
USER gaianet
ENV PORT=8080 GAIANET_DATA_DIR=/app/data PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn main:create_app --factory --host 0.0.0.0 --port ${PORT}"]
