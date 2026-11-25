# rclone (voor back-ups naar externe opslag): een vaste versie van rclone.org, waarvan de controlesom is
# ondertekend door de rclone-ontwikkelaar. De bouw stopt als de handtekening of de controlesom niet klopt.
# Bijwerken: RCLONE_VERSIE verhogen in een eigen pull request.
FROM --platform=$BUILDPLATFORM debian:trixie-slim AS rclone
ARG RCLONE_VERSIE=1.76.0
# Vingerafdruk van de ondertekeningssleutel van Nick Craig-Wood (rclone.org/release_signing).
ARG RCLONE_SLEUTEL=FBF737ECE9F8AB18604BD2AC93935E02FF3B54FA
ARG TARGETARCH
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg gpgv unzip \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp/rclone
RUN set -eu; \
    zip="rclone-v${RCLONE_VERSIE}-linux-${TARGETARCH}.zip"; \
    curl -fsSLO "https://downloads.rclone.org/v${RCLONE_VERSIE}/${zip}"; \
    curl -fsSLO "https://downloads.rclone.org/v${RCLONE_VERSIE}/SHA256SUMS"; \
    export GNUPGHOME="$(mktemp -d)"; \
    gpg --batch --keyserver hkps://keyserver.ubuntu.com --recv-keys "$RCLONE_SLEUTEL" \
      || curl -fsSL https://rclone.org/KEYS | gpg --batch --import; \
    gpg --batch --export "$RCLONE_SLEUTEL" > sleutel.gpg; \
    test -s sleutel.gpg; \
    gpgv --keyring ./sleutel.gpg --output SHA256SUMS.ondertekend SHA256SUMS; \
    grep " ${zip}\$" SHA256SUMS.ondertekend | sha256sum -c -; \
    unzip -j "$zip" '*/rclone' -d /usr/local/bin; \
    chmod 755 /usr/local/bin/rclone; \
    echo "rclone ${RCLONE_VERSIE} (${TARGETARCH}) gecontroleerd: $(sha256sum "$zip")"

FROM python:3.13-slim

# LibreOffice (alleen Writer) voor PDF; Liberation-fonts als vervanging van Arial.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-writer-nogui fonts-liberation ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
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
