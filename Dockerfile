# Spire soil-moisture downloader. Code is bind-mounted (see docker-compose.yaml),
# so a code change never needs a rebuild; only requirements.txt does.
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt
WORKDIR /app
ENTRYPOINT ["python", "/app/spire_soil_moisture.py"]
