#!/bin/sh
# Start van de container. Draait als root alleen om de datamap van de juiste eigenaar te voorzien
# (bij Plesk en andere hosts is een gekoppelde map vaak van root), en start de app daarna als
# gebruiker benoemingen (uid 1000).
set -e
DATA="${BENOEMINGEN_DATA:-/data}"
if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA"
  if ! setpriv --reuid=1000 --regid=1000 --clear-groups test -w "$DATA"; then
    chown -R 1000:1000 "$DATA" || echo "Let op: de eigenaar van $DATA kan niet worden aangepast." >&2
  fi
  exec setpriv --reuid=1000 --regid=1000 --clear-groups "$@"
fi
if ! [ -w "$DATA" ]; then
  echo "Fout: de datamap $DATA is niet schrijfbaar voor gebruiker $(id -u). Pas de rechten aan of start de container als root." >&2
  exit 1
fi
exec "$@"
