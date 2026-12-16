# MeshCore Web

Webboard für den Paketstream eines eigenen MeshCore-Empfängers: Livekarte mit
animierten Funkpfaden, Verkehrs-Heatmap, SNR-Karte, Funkstatistik und Paketarchiv mit Zeitfiltern.
Python/aiohttp, SQLite und Leaflet; kein Frontend-Build nötig.

Die Idee zu diesem Projekt entstand durch die [MeshCore-Livekarte von DM0MAX](https://dm0max.de/live/meshcore/karte), insbesondere die Darstellung empfangener Pakete als animierte Funkpfade. Vielen Dank an DM0MAX für die Inspiration!

## API

Auch im Webboard unter „Wie liest man die Karte?“ sind Repository und API-Hilfe verlinkt.

[Änderungsprotokoll und Captcha-Sperren](ADMIN.md): fünf falsche Antworten
in fünf Minuten sperren die tatsächliche Client-IP für eine Stunde.

**[API-Dokumentation: Endpunkte, Parameter und Beispiele](API.md)**

Öffentlich: `https://hamnet-bielefeld.de/meshcore/api` · JSON-Abfragen und
Live-Paketstream über SSE. **Maximal 30 Anfragen pro 10 Sekunden je Client-IP**;
bei Überschreitung HTTP `429` mit `Retry-After`. Laufende SSE-Ereignisse zählen
nicht einzeln. Zugriff auf den RAK oder dessen Geräteport ist dafür nicht nötig.

## Funktionen

- **Stats** (`/stats`): RX/TX-Funkzeit, Rauschpegel in dBm, Paketaufkommen und
  Pakettypen für Stunde, Tag oder Woche. Kurven einzeln ausblenden; Werte mit
  Maus oder Zeitregler ablesen. Funkhistorie ab Einrichtung, sieben Tage Speicherung.
  Die vier häufigsten Pakettypen erscheinen zusätzlich als Stundenverlauf über
  sieben Tage plus laufende Stunde, unabhängig vom allgemeinen Zeitraumfilter.
  Gestaltung der Statistik inspiriert vom OpenHop-Dashboard.

- RX/TX-Paketliste, Rohpakete im Detail und Zeitfilter Stunde/Tag/Woche/komplett.
- Prüfung signierter Knoteninfos; private oder unbekannte Kanäle bleiben verschlüsselt.
- Metadaten: eigene Funkdaten, danach MeshCore-Katalog, danach DM0MAX als Ergänzung.
  Fremde Paketstreams werden nicht in die eigene Historie importiert.
- Kartenradius 1.000 km. Für mehrdeutige 1–3-Byte-Hops verwendet die Livekarte
  gekennzeichnete räumliche Vermutungen: bis 300 km zum direkt zugeordneten
  Nachbarn, ersatzweise bis 200 km zum letzten vorher bekannten Hop.
  Besucher können Kandidaten nach Captcha dauerhaft für denselben Kontext wählen.
  Diese Annahmen bleiben von Heatmap, SNR und ursprünglicher Pfadstatistik getrennt.
  Fehlende Positionen und unbekannte Zwischenstationen bleiben Lücken.
- RX folgt dem aufgezeichneten Pfad. TX bewegt sich vom Empfänger aus rückwärts
  entlang des zusammenhängenden bekannten Pfadendes als Sendeeffekt; das beweist
  keinen Empfang bei anderen Stationen.
- Lokale SNR/RSSI gehören zum letzten empfangenen Funkhop. Die SNR-Karte ergänzt
  passiv mitgehörte Discovery-/Trace-SNR-Berichte, separat filterbar und als
  unsigniert gekennzeichnet. Airtime aus Gerätezählern.
- Collectorzeit ist maßgeblich; die MeshCore-Ersatzuhr wird als unsynchronisiert
  erkannt, auch bei gespeicherten Paketen.
- SSE-Liveupdates, maximal sieben Tage/ungefähr 100.000 Pakete, begrenzte Abfragen.

## Voraussetzung: Telemetriestream

Der Collector erwartet **NDJSON über TCP**, üblicherweise Port 5001. Das ist
kein MQTT-Client und keine Standard-MeshCore-USB-Companion-Schnittstelle.
Die eingesetzte Firmware muss diesen Stream bereitstellen. Der passende
RAK4631-/RAK13800-Quellpatch, Bauskript und Anleitung stehen unter
[firmware/rak4631](firmware/rak4631/README.md). Der aktuelle Patch baut Stream3
mit Watchdog. Ältere Flashdateien ohne Watchdog und deren vollständiger
Quellstand stehen beim Release [rak-stream2-public1](https://github.com/dg8ygz/meshcore-web/releases/tag/rak-stream2-public1). Gerätesicherungen und
private Identitätsschlüssel sind nicht enthalten.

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

Die Paketdetails bieten getrennt den vermuteten Verlauf und die Kandidatenkarte
für ein ausgewähltes Hop-Kürzel. Orange markiert Annahmen; ein Klick zeigt Name
und volle Kennung. Linien verbinden nur unmittelbar benachbarte zugeordnete oder
angenommene Wegpunkte. Die Kartenansicht lässt sich mit ✕ ausblenden; ein
Zeitraumwechsel schließt sie ebenfalls. Gespeicherte Wahlen bleiben dabei erhalten.

## Mehrdeutige Hops im Paketdetail

Für mehrdeutige 1-, 2- und 3-Byte-Hops schlägt die Karte standardmäßig räumlich passende
Stationen vor. **≈ und orange Linien bleiben Vermutungen**, auch wenn jemand sie
bestätigt. Unbekannte Zwischenstationen bleiben Lücken. Die ursprüngliche
Funkzuordnung, SNR-Auswertung und Heatmap werden durch diese Anzeige nicht verändert.

Ein Klick auf ein Paket und danach auf ein Hop-Kürzel öffnet seine Kandidaten.
**Vorschlag übernehmen** bestätigt den Vorschlag; alternativ lässt sich eine andere
Station auswählen. Erst **Dauerhaft für alle speichern** mit dem fünfstelligen
Bild-Captcha speichert die Wahl. Sie gilt für alle Besucher und weitere Pakete mit
**demselben Kürzel und Bezugsknoten am selben Empfänger**, nicht pauschal für dieses
Byte weltweit. Die SQLite-Speicherung übersteht einen Dienstneustart. Mit einem
weiteren Captcha lässt sich die gespeicherte Wahl auf Automatik zurückstellen.
Noch nicht gespeicherte Auswahlen sind lediglich Vorschauen.

**Kandidaten auf Karte ansehen** zoomt auf die räumlich zulässigen Kandidaten
und hebt sie orange hervor. Ein Klick auf eine Station öffnet ihre Angaben;
**Diese Station auswählen** führt zum Captcha und zur dauerhaften Speicherung.
Fehlt ein direkt benachbarter zugeordneter Hop, verwendet die Automatik den
nächstgelegenen Kandidaten bis 200 km vom letzten davor bekannten Hop.
Stationen ohne Koordinaten lassen sich so nicht räumlich zuordnen. Über
unbekannte Zwischenhops wird weiterhin keine direkte Linie gezeichnet.

Während die Hop-Karte geöffnet ist, zeigt sie ausschließlich den ausgewählten
Pfad bzw. dessen ausdrücklich eingeblendete Kandidaten. Neue Pakete werden weiter
empfangen und gespeichert, erzeugen dort aber keine Liveblitze oder anderen
Stationsmarker. Das Schließen der Hop-Karte stellt die Liveansicht wieder her.

Das Captcha ist eine einfache Bot-Hürde, keine Anmeldung oder Identitätsprüfung.
Jeder Besucher kann nach dem Captcha eine gemeinsame Anzeige-Vermutung ändern.
Die API prüft Sitzung, Einmalverwendung, Ablaufzeit, Datengröße, gültige Kandidaten
und die aktuelle Änderungsrevision. Die letzten 2.000 Änderungen werden in einer
separaten SQLite-Tabelle protokolliert. Rohpakete bleiben unverändert.

Optional kann `HOP_DEFAULT_HINTS` im Environment eine JSON-Zuordnung von
zweistelligen Hex-Kürzeln auf vollständige 64-stellige Knotenkennungen enthalten.
Diese Betreiberhinweise wirken nur bei räumlich passenden Kandidaten; eine gültige
gespeicherte Wahl hat Vorrang. Ohne räumlichen Anschluss wird kein Pfad erfunden.

Die gemeinsame Bearbeitung ist für den bereitgestellten Proxy-Pfad `/meshcore/`
konfiguriert; auch das Sitzungscookie ist auf diesen Pfad begrenzt.

Bereits offene Tabs nach der Aktualisierung neu laden. Versionskennungen an
JavaScript und CSS verhindern die Wiederverwendung einer alten Cache-Fassung.

## Sicherheitskorrekturen vom 12.12.2026

- Paket-IDs werden vor der SQLite-Abfrage auf positive 64-Bit-Werte begrenzt.
  Eine übergroße Zahl liefert 404 statt eines internen Fehlers (500).
- Getesteter Python-Stand: `cryptography==51.0.1`, `pip==26.3.1`;
  übrige Bibliotheken bleiben auf den in `requirements.lock.txt` festgelegten
  Versionen. Betriebssystem-Updates aktualisieren diese virtuelle Umgebung
  nicht automatisch.
- Ein vorgeschalteter Proxy muss die vollständige Content-Security-Policy
  erhalten. Nur `frame-ancestors` schützt vor Einbettung, begrenzt aber keine
  Skriptquellen. Die mitgelieferte Apache-Konfiguration enthält die vollständige
  Richtlinie; beim vorgeschalteten Proxy muss sie ebenfalls wirksam bleiben.
- Fail2ban-Sperren hinter einem Proxy brauchen eine vertrauenswürdig ermittelte
  Client-IP. Ungeprüfte Forwarded-Header sind kein Identitätsnachweis;
  andernfalls drohen Sperren gegen den gesamten Proxy.

69 Python-Tests prüfen Protokoll, Signaturen, Pfade, Referenzen, Messwerte,
HTTP-Grenzen, automatische Vorschläge, dauerhafte Kontextauswahl und Captcha.
Der Browsertest prüft Desktop und Mobilgeräte, Speichern und Zurücksetzen,
mehrere Sitzungen, ungelöste Lücken, HTML-ähnliche Stationsnamen und die ruhige
Hop-Karte bei neuen Paketen. Er startet einen isolierten lokalen Testserver mit
separater temporärer SQLite-Datei; niemals gegen die Produktivdatenbank ausführen.

```sh
python -m unittest discover -s tests -v
PLAYWRIGHT_MODULE=/pfad/zu/node_modules/playwright python tests/run_persistent_hops_browser.py
```

Für den Browsertest müssen Node.js, Playwright samt Chromium und die Python-
Abhängigkeiten installiert sein. `TEST_SCREENSHOT_DIR` speichert optionale Bilder.
Der Wrapper beendet seinen Testserver und entfernt seine temporäre Datenbank.

## Chat · Gruppennachrichten

Der Navigationslink **Chat** führt auf `/groups`. Die Seite zeigt ausschließlich eigene Gruppenpakete (Typ 5), zusammengefasst
nach Paketkennung. Zeit-/Richtungsfilter, RX-/TX-Kopien, Funkwerte, Paketdetails
und begrenztes Nachladen sind verfügbar. Die Kanalkennung ist nur ein Byte und
kein eindeutiger Kanalname. Public wird mit dem dokumentierten öffentlichen
Standardschlüssel gelesen; Kanal-Hash, MAC und Textformat werden geprüft.
Absendernamen und Senderzeit sind ungeprüfte Angaben im Nachrichtentext.
Optional: `MESHCORE_PUBLIC_CHANNELS=#test,#regional` in der lokalen Environment-
Datei aktiviert ausdrücklich bekannte öffentliche Hashtag-Kanäle (max. 127).
Es gibt keinen Import privater Kanalschlüssel und keine Sendefunktion.
Entschlüsselte Texte werden beim Abruf berechnet, nicht zusätzlich gespeichert.
Protokoll: https://github.com/meshcore-dev/MeshCore/blob/main/docs/companion_protocol.md

Auf der Gruppenseite sind verschlüsselte/nicht lesbare Nachrichten standardmäßig
ausgeblendet. „Verschlüsselte Nachrichten anzeigen“ blendet sie ein; Filter,
Zähler und Nachladen arbeiten auf derselben Auswahl (`show_encrypted=0|1`).

Das Pulldown **Gruppe** filtert zwischen „Alle Gruppen“, Public und den
eingerichteten öffentlichen Hashtag-Kanälen. Der Filter gilt vor Zählung und
Seiteneinteilung und bleibt bei Liveupdates/Nachladen erhalten. Eine einzelne
Gruppe wird über erfolgreich geprüfte Entschlüsselung zugeordnet, nicht allein
über ihren kollisionsanfälligen Kanal-Hash (`channel=Public` bzw. `channel=%23test`).

Das Gruppen-Pulldown zeigt die Anzahl unterschiedlicher Nachrichten je Kanal
und sortiert absteigend danach (bei Gleichstand alphabetisch). Die Zahlen
berücksichtigen Zeitraum und RX/TX-Auswahl, bleiben aber unabhängig von der
ausgewählten Gruppe und der geladenen Seite. Kanäle ohne Treffer stehen unten
mit 0; „Alle Gruppen“ bleibt als Rücksetzoption oben.


## Watchdogs und Collector-Ausfall vom 13.12.2026

Der Ausfall um 07:55 Uhr entstand beim manuellen SQLite-WAL-Checkpoint:
Eine gleichzeitig laufende Chat-Abfrage hielt einen Lesecursor offen.
`database table is locked` beendete bislang den Collector. Ein blockierter
Checkpoint wird jetzt verschoben; unerwartete Collectorfehler werden protokolliert
und lösen einen neuen Verbindungsversuch aus.

- **RAK / Stream3:** Hardware-Watchdog erst ab der ersten erlaubten TCP-5001-
  Verbindung. 300 Sekunden ohne bestätigte Übertragung lösen einen Gerätereset
  aus, auch bei festhängender Hauptschleife. Heartbeats zählen als Daten;
  Funkstille allein löst keinen Reset aus. Wiederverbindungen verlängern die
  Frist nicht. Nach einem Reset bleibt er bis zur nächsten Verbindung inaktiv.
- **Collector:** Erst nach der ersten Verbindung aktiv. Mehr als 300 Sekunden
  ohne gültige Streamdaten starten die Empfangsschleife neu. Ein unerwartetes
  Ende der Schleife wird sofort erkannt. Die Frist verwendet eine monotone Uhr.
- **Prozess:** systemd erwartet alle fünf Sekunden ein Lebenszeichen des
  Supervisors; nach 45 Sekunden ohne Lebenszeichen startet es den Dienst neu.
  Diese Prozessüberwachung läuft auch ohne RAK-Verbindung.

`/api/state` zeigt `status.collector_watchdog` mit Aktivierung, Stillstand und
Neustartzähler sowie `status.heartbeat.watchdog` und `reset_reason` vom RAK.
Ein Reset betrifft den RAK bzw. den Collector-Dienst, niemals die VM.
Datenbank und Gerätekonfiguration bleiben erhalten; während Ausfällen können
Funkpakete über den begrenzten Ringpuffer hinaus verloren gehen.

Tests: `python -m unittest discover -s tests -q`; Firmware-Watchdog-Hosttest:
`c++ -std=c++11 -Ifirmware/rak4631/tests -Ibuild/rak4631-custom/examples/simple_repeater firmware/rak4631/tests/test_watchdog.cpp -o /tmp/test-watchdog && /tmp/test-watchdog`.


Abnahme am 13.12.2026: 87 Python-Tests einschließlich SQLite-Sperre und echter
lokaler TCP-Wiederverbindung erfolgreich. Beide Firmware-Hosttests und beide
Firmware-Builds bestanden. RAK-Gerätetest mit 325 Sekunden getrenntem Collector:
Watchdog-Resetgrund `2`, neue Boot-ID, danach wieder Funkempfang. systemd-Neustart
mit absichtlich ausbleibender Prozessmeldung in isoliertem Testdienst nachgewiesen.

Nachkontrolle: 41 abgefragte Gerätekonfigurationsfelder und private Identität unverändert; SQLite `quick_check` meldet `ok`. USB-Wartungszugang nach erneuter Anmeldung wieder geprüft.

Die Livekarte berechnet Heartbeat- und Paketaltersanzeigen aus der Serverzeit plus monotoner Browserlaufzeit. Eine falsch gestellte oder nachgestellte Rechneruhr führt dadurch nicht mehr zu „Warte auf Heartbeat“. Echte 20 Sekunden ohne frisches Lebenszeichen werden weiterhin erkannt.

Stationsfenster in Live-, Hop-, Heatmap- und SNR-Karte enthalten einen Link zum
offiziellen MeshCore-Karteneintrag über den vollständigen öffentlichen Schlüssel.
Die Zieladresse ist `https://map.meshcore.io/?public_key=…`; `meshcore.io/map`
bettet diese Karte ein, reicht jedoch keine Knotenauswahl an sie weiter.

## Stats prüfen

```sh
python -m unittest discover -s tests -p 'test_board_stats.py'
# Separates Terminal: isolierte Beispieldaten, keine Funkverbindung
PYTHONPATH=. python tests/stats_browser_server.py
# Mit installiertem Playwright und Chromium:
node tests/stats_browser.cjs
```

Der Browsertest prüft Desktop/Mobil, Zeitfilter, Kurvenauswahl, Tastaturbedienung,
leere Historie und fehlgeschlagene Abrufe. Screenshots werden unter `/tmp` abgelegt.


### Sicherheit der gemeinsamen Kartenänderungen

Gemeinsame Hop-Zuordnungen benötigen seit 16.12.2026 ein Bearbeiter-Passwort;
ein gelöstes Captcha allein genügt nicht. Einrichtung: [ADMIN.md](ADMIN.md).
Die Leseseiten bleiben öffentlich. API-, Chat- und Live-Verbindungen sind begrenzt;
Einzelheiten stehen in [API.md](API.md).
