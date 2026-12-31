FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home gaianet && mkdir /app/data && chown gaianet /app/data
COPY gaianet ./gaianet
USER gaianet
ENV PORT=8080 GAIANET_DATA_DIR=/app/data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn gaianet.api:create_app --factory --host 0.0.0.0 --port ${PORT}"]
