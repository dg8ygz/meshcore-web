# Experimentelle RAK4631-Ethernet-Firmware

Dieser Quellpatch ergänzt MeshCore **repeater-v1.19.0**, Commit
`a2921870ce519bc05db29e1a8aa6d717ba19624c`, um den Paketstream für dieses Webboard.
Hardware: **RAK4631 mit RAK13800/W5100S**. Er ist kein allgemeines Image für andere
RAK-Modelle oder für die Companion-Firmware.

Der aktuelle Quellpatch `stream3.patch` baut **v1.19.0-stream3-public1**.
Er ergänzt Stream2 um einen Ethernet-Hardware-Watchdog. Der Watchdog startet
bei der ersten erlaubten TCP-5001-Verbindung und setzt den RAK nach 300 Sekunden
ohne bestätigte Übertragung zurück. Nur W5100S `SEND_OK` füttert ihn, einschließlich
Heartbeat-Übertragungen; Wiederverbindungen und Funkverkehr allein tun dies nicht.
Vor der ersten Verbindung und nach einem Reset ohne neue Verbindung bleibt er aus.
Er läuft auch im CPU-Schlaf weiter und benötigt keine funktionierende Hauptschleife.

Die vorgebauten Release-Dateien `rak-stream2-public1` sind weiterhin **Stream2
ohne diesen Watchdog**. Für Stream3 aus dem aktuellen Quellpatch bauen.
Die öffentliche Fassung hat eine konfigurierbare Collector-IP; ohne Build-Option
sperrt sie entfernte Clients. Die Standortfassung wird getrennt dokumentiert.

## Funktionen und Grenzen

- TCP 5001: NDJSON-Paketstream für einen Collector; RX/TX, Rohpaket, Boot-ID,
  Sequenz, Gerätezeit und Uptime. RSSI/SNR sind bei TX `null`.
- Heartbeat alle fünf Sekunden; Pufferstand, Verluste, TX/RX-Airtime und Rauschpegel.
- 64 Datensätze im RAM, älteste werden bei Überlauf verworfen. Funk-Callbacks
  kopieren nur in den Puffer. W5100S-Senden wartet nicht auf ein TCP-ACK;
  nach 1,5 Sekunden ohne Bestätigung wird der Streamclient getrennt.
- USB-Diagnose einer neuen CLI-Verbindung wird nur bei freiem Sendepuffer erzeugt.
- TCP 23 ist die **unverschlüsselte CLI ohne Anmeldung**. TCP 23 und 5001
  akzeptieren ausschließlich die konfigurierte Quell-IP. Das ersetzt keine
  Netztrennung oder sichere Verwaltung. Die Standard-Builds sperren beide Ports
  für entfernte Clients (`0.0.0.0`); es gibt keine eingebaute Betreiberadresse.
- Ein Unterbruch, Überlauf oder Repeaterneustart kann Pakete verlieren. Das ist
  kein verlustfreies Archiv. Funkparameter und Schlüsselverwaltung bleiben bei
  MeshCore; bestehende Geräteeinstellungen werden nicht in den Quellpatch kopiert.

## Bauen

Benötigt werden Git, Python 3, PlatformIO (getestet: 6.2.0) und Internetzugang
für Upstream und Abhängigkeiten. `build.py` lädt die **exakte** Upstream-Revision,
prüft und wendet den Patch an und baut UF2 sowie ein Application-only-DFU-ZIP.
Es führt keinen Upload aus. Ein vorhandenes Zielverzeichnis wird abgelehnt.

```sh
python3 -m venv .pio-venv
.pio-venv/bin/pip install platformio==6.2.0
python3 firmware/rak4631/build.py --pio .pio-venv/bin/pio \
  --collector-ip 192.0.2.10 --directory build/rak4631-custom
```

`192.0.2.10` ist ein Dokumentationsbeispiel: durch die tatsächliche feste IPv4
des Collectors/Verwaltungsrechners ersetzen. Hinter NAT zählt die am RAK
ankommende Quell-IP. Ohne `--collector-ip` entsteht die gesperrte Referenzfassung.
PlatformIO und Bibliotheken sind teilweise über Upstream-Versionsbereiche
aufgelöst; der geprüfte Paketstand liegt bei den Release-Artefakten. Ein späterer
Build ist daher nicht als byteidentisch zugesagt.

## Flashdateien und Geräteeinstellungen

Die Dateien stehen beim [GitHub-Release rak-stream2-public1](https://github.com/dg8ygz/meshcore-web/releases/tag/rak-stream2-public1). Vor Verwendung die
SHA256-Prüfsummen kontrollieren. Die vorgebauten Dateien verwenden die gesperrte
Referenzkonfiguration: Für Ethernetzugriff zuerst mit eigener Collector-IP bauen.

Die UF2 ist für den nRF52840 (Family-ID `0xADA52840`) und nur den
Anwendungsbereich ab `0x26000` bis unter `0xED000` bestimmt. Das DFU-ZIP enthält
nur die Anwendung und verlangt SoftDevice S140 6.1.1 (`0xB6`). Bootloader und
SoftDevice sind nicht enthalten. Die Prüfung kontrolliert diese Grenzen.

Vor Flashen Gerätekonfiguration und privaten Identitätsschlüssel getrennt sichern,
Bootloader/SoftDevice-Kompatibilität prüfen und einen lokalen Wiederherstellungsweg
bereithalten. Kein Mass-Erase und kein Überschreiben des Konfigurationsbereichs.
Bei einem fabrikneuen Gerät gelten die Upstream-Standardwerte, darunter das
Admin-Passwort `password`: vor dem Betrieb ändern. Funkfrequenz/Leistung für den
eigenen Einsatz prüfen. Ein Kopier-/DFU-Erfolg allein belegt keinen erfolgreichen
Start; danach Version, Identität, Funkbetrieb und frischen Heartbeat prüfen.

## Historischer Prüfstand Stream2 vom 13.12.2026

- Frischer Referenz-Build mit PlatformIO 6.2.0 erfolgreich, UF2 und DFU-ZIP erzeugt.
- UF2-Adressbereich `0x26000..0x9F700`, ohne Konfigurationsbereich ab `0xED000`.
- DFU-Manifest: nur Anwendung, S140 6.1.1 als Voraussetzung.
- Ringpuffer-Hosttest erfolgreich.
- Bauskript mit neuem Verzeichnis und Beispiel-IP ausgeführt: gepinnter Upstream
  geladen, Patch angewendet; alle 992 Quelldateien entsprechen dem gebauten Stand.
  Die zusätzliche PlatformIO-Umgebung übernimmt Ethernetflags und gewünschte IP.
- Keine erneute Hardwareabnahme dieser bereinigten Fassung. Der Funktionsnachweis
  des ursprünglichen Stream2-Stands überträgt sich nicht automatisch auf neue Builds.

## Tests und Lizenz

Der Hosttest kompiliert den echten Ringpuffer mit einem minimalen Arduino-Stub:

```sh
c++ -std=c++11 -DETHERNET_ENABLED \
  -Ifirmware/rak4631/tests \
  -Ibuild/rak4631-custom/examples/simple_repeater \
  firmware/rak4631/tests/test_ring.cpp \
  build/rak4631-custom/examples/simple_repeater/Telemetry.cpp -o /tmp/test-ring
/tmp/test-ring
```

Er prüft Überlauf, Reihenfolge, Sequenzen und ungültige Paketlänge. Er ersetzt
keine Hardwareprüfung der Ethernet-Zustandsmaschine. Am ursprünglichen Stream2
wurden Wiederverbindung und langsame Clients geprüft; bei sehr schnellen
CLI-Abfragen blieb ein einzelner Fehler offen. Kein Langzeitnachweis.

Upstream: https://github.com/meshcore-dev/MeshCore — MIT, Scott Powell /
rippleradios.com. Lizenztext in `LICENSE.MeshCore.txt`; bestehende Lizenzhinweise
im vollständigen Quellarchiv bleiben erhalten. Lokale Ergänzungen stehen ebenfalls
unter MIT. Private Schlüssel, Konfigurationsdumps und Betriebssicherungen sind
nicht Bestandteil der Veröffentlichung.

## Veröffentlichung

Veröffentlicht am 13.12.2026 als experimentelles Prerelease, Quellpaket und
Bauwerkzeuge im Webrepository ab Commit `5943d4c`. Das Release enthält neun
Dateien: UF2, HEX, DFU-ZIP, vollständiges Quellarchiv, Patch, Lizenz,
Paketversionsliste, Anleitung und SHA256-Prüfsummen. Uploadstatus und Dateigrößen
wurden nach Veröffentlichung gegen die lokalen Artefakte geprüft.

Die Release-Dateien sind ein eigener Firmware-Schnappschuss. Spätere Änderungen
an der Webanwendung aktualisieren diese Images nicht automatisch.

## Watchdog-Prüfung

`tests/test_watchdog.cpp` prüft den echten Watchdog-Code mit Register-Stubs:
keine Aktivierung ohne Verbindung, 300-Sekunden-Zähler, kein Füttern durch
Wiederverbindung, ACK-Fütterung und Überlauf von `millis()`. Das ersetzt keinen
Gerätetest. Die Hardware verwendet WDT RR0 exklusiv; keine zweite WDT-Implementierung
parallel einbauen. Quelle: [Nordic nRF52840 WDT](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/wdt.html).


Prüfstand Stream3, 13.12.2026: Referenz-Build und Application-only-DFU erfolgreich,
UF2-Bereich `0x26000..0x9F800`; Patch-Anwendung mit dem Bauskript und beide
Hosttests bestanden. Die Standortfassung wurde geflasht und mit 325 Sekunden
getrenntem Collector geprüft: neue Boot-ID, Resetgrund `2` (WDT), anschließend
frische Heartbeats und Funkpakete. Das ist ein gezielter Funktionstest, kein
Langzeitnachweis; das öffentliche Referenzimage wurde nicht separat geflasht.
