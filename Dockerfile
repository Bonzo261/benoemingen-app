FROM python:3.13-slim

# LibreOffice (alleen Writer) voor PDF; Liberation-fonts als vervanging van Arial;
# rclone (uit de ondertekende Debian-pakketbron) voor back-ups naar externe opslag.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-writer-nogui fonts-liberation rclone ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY deploy/start.sh /usr/local/bin/start.sh
RUN useradd --create-home --uid 1000 benoemingen \
 && mkdir -p /data && chown benoemingen:benoemingen /data \
 && chmod +x /usr/local/bin/start.sh

ARG VERSIE=ontwikkel
ARG BOUWDATUM=""
ENV BENOEMINGEN_VERSIE=$VERSIE \
    BENOEMINGEN_BOUWDATUM=$BOUWDATUM \
    BENOEMINGEN_DATA=/data \
    BENOEMINGEN_PREFIX="" \
    PYTHONUNBUFFERED=1 \
    HOME=/home/benoemingen
# Geen USER-regel: start.sh zet de rechten van /data goed en start de app als uid 1000.
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:8000' + os.environ.get('BENOEMINGEN_PREFIX', '').rstrip('/') + '/inloggen')" || exit 1

# Eén worker: SQLite en de inlogbeveiliging houden rekening met één proces.
ENTRYPOINT ["/usr/local/bin/start.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
