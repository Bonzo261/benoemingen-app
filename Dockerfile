FROM python:3.13-slim

# LibreOffice (alleen Writer) voor PDF; Liberation-fonts als vervanging van Arial.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-writer-nogui fonts-liberation \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
RUN useradd --create-home --uid 1000 benoemingen \
 && mkdir -p /data && chown benoemingen:benoemingen /data

ENV BENOEMINGEN_DATA=/data \
    PYTHONUNBUFFERED=1 \
    HOME=/home/benoemingen
USER benoemingen
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/inloggen')" || exit 1

# Eén worker: SQLite en de inlogbeveiliging houden rekening met één proces.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
