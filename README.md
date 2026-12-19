# MeshCore Web

Webboard für den Paketstream eines eigenen MeshCore-Empfängers: Livekarte,
Heatmap, SNR, Chat und Funkstatistik. Python/aiohttp, SQLite und Leaflet;
kein Frontend-Build nötig.

Die Idee entstand durch die [MeshCore-Livekarte von DM0MAX](https://dm0max.de/live/meshcore/karte),
insbesondere die animierten Funkpfade. Vielen Dank für die Inspiration!

**[Installation: Pakete, Apache und systemd](INSTALL.md)** ·
**[API](API.md)** · **[Administration und Logs](ADMIN.md)** ·
**[RAK-Firmware](firmware/rak4631/README.md)** · **[Streamformat](TELEMETRY.md)** · **[Änderungen](CHANGELOG.md)**

## Voraussetzungen

Getestet auf Debian 13 mit Python 3.13 und systemd. Für den dokumentierten
Webbetrieb werden Apache, Python mit venv, CA-Zertifikate und nftables benötigt.
Die [Installationsanleitung](INSTALL.md) enthält die vollständige Paketliste und
kopierbare Befehle. Node.js und Playwright werden nur für Browsertests gebraucht.

Der Empfänger muss **NDJSON-Telemetrie über TCP** liefern, normalerweise Port 5001.
Das ist weder MQTT noch die Standard-USB-Companion-Schnittstelle. Der passende
RAK4631-/RAK13800-Patch und dessen Bauanleitung liegen im Firmware-Verzeichnis.
Die Webinstallation verändert keine Firmware. Gerätekonfiguration und private
Schlüssel gehören nicht ins Repository.

## Ansichten

| Seite | Inhalt |
|---|---|
| Live | RX-/TX-Pakete, animierte Pfade, Stationsfilter im gesamten Pfad |
| Heatmap | Häufigkeit beobachteter RX-Pfadabschnitte, Zeit- und Nachbarfilter |
| SNR | Lokale Empfangsqualität sowie getrennt markierte Discovery-/Trace-Berichte |
| Chat | Eigene Gruppenpakete, Kanalfilter mit Zählern; unlesbare Inhalte standardmäßig ausgeblendet |
| Stats | RX-/TX-Funkzeit, Rauschpegel, Paketaufkommen und Top-4-Pakettypen über sieben Tage |

Im Funkverkehr einen Namen oder eine 1-/2-/3-Byte-ID eingeben und **Filter anwenden**
drücken. Zeitraum und RX/TX bleiben kombinierbar; leere Eingabe hebt den Filter auf.
Die Legende startet eingeklappt. Blitze markieren Empfang und Aussendung;
Stationsmarker unterscheiden den eigenen Empfänger, beobachtete und vermutete Knoten.

Wenn ein Büroproxy den SSE-Paketstream puffert oder unterbricht, wechseln die
Liveansichten automatisch auf kurze HTTPS-Abfragen alle fünf Sekunden.
Empfang und Speicherung laufen unabhängig von einer pausierten Anzeige weiter.

## Bedeutung der Daten

Funkpakete stammen nur vom eigenen Empfänger. Namen und Positionen ergänzt zuerst
der offizielle MeshCore-Katalog, danach DM0MAX. Fremde Paketstreams werden nicht
übernommen. Die Collectorzeit ist maßgeblich; ungeprüfte Senderzeit und
unsynchronisierte Gerätezeit werden getrennt gekennzeichnet.

Kurze Hashpräfixe sind kein Identitätsnachweis. Die Karte begrenzt bekannte
Positionen auf 1.000 km um den Empfänger. Mehrdeutige Hops bleiben Vermutungen;
unbekannte Zwischenstationen werden nicht als direkte Verbindung übersprungen.
Besucher können mögliche Kandidaten ansehen; dauerhafte gemeinsame Änderungen
benötigen Bearbeiter-Passwort und Captcha. Sie verändern weder Rohpakete noch
ursprüngliche Pfadstatistik, Heatmap oder SNR-Messungen.

Lokale SNR/RSSI gehören zum letzten empfangenen Funkhop. Fremde Discovery-/Trace-
Berichte sind unsigniert und separat gekennzeichnet. Ein TX-Blitz beweist keinen
Empfang auf der Gegenseite. Positionen signierter Knoteninfos bleiben Angaben
des Senders, keine unabhängige Standortbestätigung.

Private/unbekannte Kanäle bleiben verschlüsselt. Bekannte öffentliche Hashtag-
Kanäle lassen sich über `MESHCORE_PUBLIC_CHANNELS` konfigurieren; keine privaten
Kanalschlüssel und keine Sendefunktion. Kanalkürzel allein sind nicht eindeutig.
Absendername und Senderzeit eines Chattexts sind ungeprüfte Angaben.

## Betrieb und Grenzen

- HTTP-Backend auf `127.0.0.1:8765`, Apache-Pfad `/meshcore/`.
- Maximal sieben Tage bzw. ungefähr 100.000 Rohpakete. SQLite-WAL;
  Top-4-Stundensummen bleiben unabhängig davon sieben Tage plus laufende Stunde.
- API: 30 Anfragen/10 Sekunden je Client-IP, zusätzlich globale Arbeitslimits.
  SSE: maximal vier Verbindungen/IP und 50 insgesamt. Details: [API.md](API.md).
- Collector prüft Gerätedaten und verbindet nach Unterbrechungen erneut.
  Der Telemetriekanal bleibt unverschlüsselt und gehört ins vertrauenswürdige Netz.
- Leaflet liegt lokal mit Lizenz unter `static/vendor/`. Kartenkacheln lädt der
  Browser von OpenStreetMap; Katalogabfragen benötigen ausgehenden Internetzugang.
- Lokale Konfiguration, Datenbanken, Backups, Passwörter und Identitäten werden
  nicht veröffentlicht. `requirements.lock.txt` hält den getesteten Python-Stand fest.

Öffentliche Beispielinstanz/API: `https://hamnet-bielefeld.de/meshcore/`.
