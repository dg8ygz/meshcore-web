# MeshCore Web

Webboard für den Paketstream eines eigenen MeshCore-Empfängers: Livekarte mit
animierten Funkpfaden, Verkehrs-Heatmap, SNR-Karte und Paketarchiv mit Zeitfiltern.
Python/aiohttp, SQLite und Leaflet; kein Frontend-Build nötig.

## Funktionen

- RX/TX-Paketliste, Rohpakete im Detail und Zeitfilter Stunde/Tag/Woche/komplett.
- Prüfung signierter Knoteninfos; verschlüsselte Nachrichten bleiben verschlüsselt.
- Metadaten: eigene Funkdaten, danach MeshCore-Katalog, danach DM0MAX als Ergänzung.
  Fremde Paketstreams werden nicht in die eigene Historie importiert.
- Kartenradius 1.000 km. Mehrdeutige 1-Byte-Hops: mögliche Stationen bis 300 km
  vom direkt benachbarten zugeordneten Hop, vorwärts oder rückwärts geprüft.
  Alle passenden Kandidaten stehen im Detail. Nur ein verbleibender räumlicher
  Kandidat wird mit ≈ zugeordnet; mehrere bleiben offen. Fehlende Positionen und
  unbekannte Zwischenstationen werden nicht durch erfundene Strecken ersetzt.
- RX folgt dem aufgezeichneten Pfad. TX bewegt sich vom Empfänger aus rückwärts
  entlang des zusammenhängenden bekannten Pfadendes als Sendeeffekt; das beweist
  keinen Empfang bei anderen Stationen.
- SNR/RSSI gehören zum letzten empfangenen Funkhop. Airtime aus Gerätezählern.
- Collectorzeit ist maßgeblich; die MeshCore-Ersatzuhr wird als unsynchronisiert
  erkannt, auch bei gespeicherten Paketen.
- SSE-Liveupdates, maximal sieben Tage/ungefähr 100.000 Pakete, begrenzte Abfragen.

## Voraussetzung: Telemetriestream

Der Collector erwartet **NDJSON über TCP**, üblicherweise Port 5001. Das ist
kein MQTT-Client und keine Standard-MeshCore-USB-Companion-Schnittstelle.
Die eingesetzte Firmware muss diesen Stream bereitstellen. Dieses Repository
enthält die Webanwendung, keine Geräte-Firmware oder Hardware-Backups.

Ein Heartbeat kommt etwa alle fünf Sekunden; `node` ist der öffentliche Schlüssel
des konfigurierten Empfängers. Alle Zahlen im Beispiel sind Testwerte:

```json
{"v":1,"type":"heartbeat","node":"0000000000000000000000000000000000000000000000000000000000000000","boot":1,"seq":0,"uptime_ms":1000,"queued":0,"dropped":0,"radio":{"tx_air_secs":0,"rx_air_secs":0,"noise_floor":-110}}
{"v":1,"type":"packet","boot":1,"seq":1,"ts":0,"uptime_ms":1100,"dir":"rx","rssi":-100,"snr":5.5,"raw":"15001234"}
```

`seq` zählt Pakete innerhalb eines `boot`; `ts` ist die RTC-Zeit des Empfängers.
`raw` enthält das gesamte MeshCore-Paket als Hex. Für Aussendungen gilt `dir=tx`.
`radio` ist optional. Nach 20 Sekunden ohne Heartbeat erscheint der Stream gestört.

## Lokal starten

Getestet mit Python 3.13 auf Debian 13.

```sh
git clone https://github.com/dg8ygz/meshcore-web.git
cd meshcore-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp deploy/meshcore-web.env.example .env
```

In `.env` Empfängeradresse, **öffentlichen** Knotenschlüssel, Namen und Koordinaten
anpassen. Die Nullkennung und Beispielkoordinaten sind Platzhalter.

```sh
set -a
. ./.env
set +a
export MESHCORE_DB="$PWD/data/packets.sqlite3"
.venv/bin/python app.py
```

Aufruf: `http://127.0.0.1:8765/`. Das Backend bindet an Loopback.
Für Zugriff aus dem Netz einen Reverse Proxy verwenden.

## Als Dienst

Vorlagen unter `deploy/`: systemd-Service, Apache-Konfiguration und Environment-
Beispiel. Anwendung und virtuelle Umgebung liegen dabei unter `/opt/meshcore-web`,
die lokale Konfiguration unter `/etc/meshcore-web.env`. Der Dienst benötigt den
Systembenutzer `meshcore`; systemd erstellt `/var/lib/meshcore-web` für seine Daten.
Apache benötigt `proxy`, `proxy_http`, `headers` und `deflate`; die Vorlage stellt
`/meshcore/`, `/meshcore/heatmap` und `/meshcore/quality` bereit.

```sh
systemctl status meshcore-web --no-pager
journalctl -u meshcore-web -n 40 --no-pager
```

Die Oberfläche hat keine eingebaute Anmeldung. Zugriffsschutz/TLS bei Bedarf am
Reverse Proxy konfigurieren. Der Telemetrieport gehört ins vertrauenswürdige Netz.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -q
node --check static/app.js
```

Optionaler Browser-Smoke-Test gegen eine gestartete Instanz:

```sh
npm install
npx playwright install chromium
BASE_URL=http://127.0.0.1:8765/ npm run test:browser
```

`requirements.lock.txt` dokumentiert die getestete Python-Umgebung.
Lokale Konfigurationen, Identitätsschlüssel, Backups, Datenbanken und Testausgaben
sind nicht Bestandteil dieses Repositorys. Leaflet liegt mit seiner Lizenz unter
`static/vendor/`. Kartenkacheln kommen direkt von OpenStreetMap.

Die Paketdetails bieten „Hops auf Karte anzeigen“: zugeordnete Hops und alle
räumlich passenden Kandidaten erscheinen für das ausgewählte Paket auf der
Livekarte. Orange markiert mögliche Stationen; ein Klick zeigt Name, Hash und
Kennung. Mehrdeutige Kandidaten bekommen keine erfundenen Verbindungslinien.
Die Auswahl lässt sich mit ✕ ausblenden; ein Zeitraumwechsel entfernt sie ebenfalls.
