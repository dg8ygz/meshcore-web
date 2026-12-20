# Installation unter Debian 13

Getestet mit Debian 13, Python 3.13 und systemd. Die Anleitung richtet eine neue
Instanz unter `/opt/meshcore-web` ein. Bei bestehenden Installationen zuerst
Konfiguration und Datenbank sichern; vorhandene Dateien nicht blind überschreiben.
Alle Einrichtungsbefehle als **root** ausführen.

## Pakete

| Zweck | Pakete |
|---|---|
| Webzugang und Protokollrotation | `apache2`, `logrotate` |
| Anwendung und virtuelle Python-Umgebung | `python3`, `python3-venv`, `ca-certificates` |
| Dienstbenutzer und Gerätesperre | `adduser`, `nftables` |
| Für die folgenden Einrichtungs-/Prüfbefehle | `git`, `curl`, `nano` |

```sh
apt-get update
apt-get install -y apache2 logrotate python3 python3-venv ca-certificates \
  adduser nftables git curl nano
```

Python-Abhängigkeiten: `aiohttp`, `cryptography`, `msgpack` und deren Abhängigkeiten.
Sie werden in die virtuelle Umgebung installiert, mit den getesteten Versionen
in `requirements.lock.txt`. Ein systemweites `python3-pip` ist dafür nicht nötig.
SQLite gehört zur Python-Standardbibliothek; kein separater Datenbankserver nötig.
Auch PHP, MQTT-Broker und Node.js sind für den Webbetrieb nicht erforderlich.

Die Paketinstallation verwendet normalerweise fertige Python-Wheels. Falls die
Zielarchitektur keine passenden Wheels hat, können Compiler, Python-Header,
OpenSSL-/libffi-Header, `pkg-config` und eine passende Rust-Toolchain erforderlich
werden. Dann die [Build-Anforderungen von cryptography](https://cryptography.io/en/latest/installation/)
beachten; keine willkürlichen alten Versionen installieren, um den Build zu umgehen.

## Anwendung und Konfiguration

```sh
id meshcore >/dev/null 2>&1 ||
  adduser --system --group --home /nonexistent --no-create-home meshcore

git clone https://github.com/dg8ygz/meshcore-web.git /opt/meshcore-web
cd /opt/meshcore-web
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python -m pip check
install -o root -g root -m 600 deploy/meshcore-web.env.example /etc/meshcore-web.env
nano /etc/meshcore-web.env
```

Eintragen: `RAK_HOST` (feste Geräte-IP), `RAK_PORT`, `RAK_NODE_ID` (vollständiger
**öffentlicher** Schlüssel), `RAK_NODE_NAME`, `RAK_LAT` und `RAK_LON`.
Die Nullkennung und Beispieladressen müssen ersetzt werden. Private Geräteschlüssel
gehören nicht in diese Datei. Die Python-Anwendung lädt die Environment-Datei
über systemd, nicht selbständig beim manuellen Start.

Das Gerät muss den dokumentierten NDJSON-Telemetriestream bereitstellen und die
Collector-IP zulassen; Standard-MeshCore-Firmware allein genügt dafür nicht.
Firmwarebau und Flashen sind getrennte Schritte: [RAK4631-Anleitung](firmware/rak4631/README.md).
Die Webinstallation flasht kein Gerät und benötigt keinen USB-Zugriff.

Ein Bearbeiter-Passwort für gemeinsame Kartenänderungen einmalig erzeugen:

```sh
python3 - <<'PY'
import os, secrets
path = '/etc/meshcore-editor'
if not os.path.exists(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(secrets.token_urlsafe(32) + '\n')
PY
```

Die Datei bleibt root-eigen und wird über systemd-Credentials übergeben. Das
Passwort bei Bedarf als root lokal anzeigen (`cat /etc/meshcore-editor`), nicht
in Git oder Logs kopieren. Lesen bleibt öffentlich; Speichern benötigt zusätzlich
Captcha und sicheren Transport. Details: [ADMIN.md](ADMIN.md#bearbeiter-zugang).

## Gerätesperre und Dienst

Die Sperre erlaubt dem Benutzer `meshcore` am RAK nur den Telemetrie-Port.
Sie ist keine allgemeine Server-Firewall und sperrt nicht dessen übrigen
Internetzugang. Bestehende Firewalltabellen bleiben erhalten.

```sh
cd /opt/meshcore-web
install -o root -g root -m 644 deploy/meshcore-device-guard.py /usr/local/sbin/
install -o root -g root -m 644 deploy/meshcore-device-guard.service /etc/systemd/system/
install -o root -g root -m 600 deploy/meshcore-device-guard.json.example /etc/meshcore-device-guard.json
nano /etc/meshcore-device-guard.json
```

`address` und `port` müssen exakt zum RAK in `/etc/meshcore-web.env` passen.
Die Guard-Konfiguration verlangt eine IP-Adresse, keinen DNS-Namen.

```sh
install -o root -g root -m 644 deploy/meshcore-web.service /etc/systemd/system/
install -d -m 755 /etc/systemd/system/meshcore-web.service.d
install -o root -g root -m 644 deploy/meshcore-device-guard.conf \
  /etc/systemd/system/meshcore-web.service.d/40-device-guard.conf
systemctl daemon-reload
systemctl enable --now meshcore-device-guard.service
systemctl enable --now meshcore-web.service
```

systemd erstellt `/var/lib/meshcore-web` für Datenbank und Katalogcache. Code und
virtuelle Umgebung bleiben root-eigen; der Dienst läuft als `meshcore`.
Die Guard-Unit lädt ihre Regeln beim Boot selbst. **Kein** `flush ruleset` und
kein zusätzliches Aktivieren von `nftables.service` ist für diesen Guard nötig.
Nach einer Geräte-IP-/Portänderung beide Konfigurationen anpassen, dann:

```sh
systemctl reload meshcore-device-guard
systemctl restart meshcore-web
```

## Apache installieren und aktivieren

Die Paketinstallation oben installiert Apache. Nun dessen Module und die
Konfiguration aktivieren:

```sh
cd /opt/meshcore-web
a2enmod proxy proxy_http headers deflate filter env alias
install -o root -g root -m 644 deploy/meshcore-web.conf /etc/apache2/conf-available/
a2enconf meshcore-web
apache2ctl configtest
systemctl enable --now apache2
systemctl reload apache2
```

Erreichbar unter `http://SERVER-IP/meshcore/`, mit `/heatmap`, `/quality`, `/groups`
und `/stats` als Unterseiten. Das Python-Backend bleibt auf `127.0.0.1:8765`.
Die Vorlage leitet `/` auf `/meshcore/` um. Bei einem bereits genutzten Webserver
diese Root-Weiterleitung entfernen und die Regeln nur im passenden VirtualHost
aktivieren. Keine bestehende Website-Konfiguration ersetzen.

### HTTPS über einen vorgeschalteten Proxy

Die obige Grundinstallation stellt HTTP-Lesezugang im vertrauenswürdigen Netz
bereit. Für öffentliche Nutzung und Bearbeitung wird HTTPS am vorgeschalteten
Proxy eingesetzt. `deploy/meshcore-public-proxy.conf` ist ein Include für dessen
bestehenden HTTPS-VirtualHost: Backend-Adresse anpassen, dieselben Proxy-Module
und für TLS `ssl` aktivieren. Ein gültiges Zertifikat samt passendem Hostnamen
muss dort bereits eingerichtet sein. Das Include erzeugt kein Zertifikat.

Am Backend zwei Einstellungen gemeinsam ändern (Beispiel-Proxy-IP `192.0.2.2`):

1. In `/etc/meshcore-web.env`:
   `MESHCORE_TRUSTED_PROXIES=127.0.0.1,::1,192.0.2.2`
2. In `/etc/apache2/conf-available/meshcore-web.conf` die vorhandene
   `RequestHeader set X-Forwarded-Proto`-Zeile **ersetzen** durch:

```apache
RequestHeader set X-Forwarded-Proto "expr=%{REQUEST_SCHEME}" "expr=%{CONN_REMOTE_ADDR} != '192.0.2.2'"
```

Nur der tatsächliche vorgelagerte Proxy darf so HTTPS bestätigen. Keine ganzen
Clientnetze freigeben. Der Edge-Proxy muss den Header selbst setzen, wie in der
Vorlage gezeigt. Danach Apache-Konfiguration auf beiden Hosts prüfen, Apache
neu laden und `meshcore-web` für die Environment-Änderung neu starten.
Die Transportprüfung erwartet bei dieser Architektur einen nicht-lokalen
Edge-Proxy in der Weiterleitungskette; allein TLS im Backend-VirtualHost ist
kein Ersatz für diese Einrichtung.

Für lokale Wartung ohne Edge-Proxy ist ein SSH-Tunnel möglich:
`ssh -L 8765:127.0.0.1:8765 BENUTZER@SERVER`. Über das Backend direkt dient `/`
zur Leseprüfung; die gemeinsame Bearbeitung verwendet den Proxy-Pfad `/meshcore/`.

## Funktion und Logs prüfen

```sh
systemctl is-active meshcore-device-guard meshcore-web apache2
curl -fsS http://127.0.0.1/meshcore/api/live
journalctl -u meshcore-web -n 40 --no-pager
tail -n 30 /var/log/apache2/access.log
tail -n 30 /var/log/apache2/error.log
```

`healthy: true` bedeutet: Telemetrie verbunden und frischer Heartbeat. Ohne Gerät
kann die Website funktionieren, während der Collector korrekt eine Störung zeigt.
Eine öffentliche HTTPS-Seite zusätzlich von außen aufrufen. Erfolgreicher
Dienststart allein bestätigt weder Funkempfang noch die Proxy-Einrichtung.

## Tests und optionale Werkzeuge

```sh
cd /opt/meshcore-web
.venv/bin/python -m unittest discover -s tests -q
```

Nur für Browserentwicklung: `apt-get install nodejs npm`, dann im Checkout
`npm install` und `npx playwright install --with-deps chromium`. Playwright samt
Browserbibliotheken ist für den produktiven Betrieb nicht erforderlich.
Isolierte Browsertests: `node tests/packet_filter_browser.cjs` und
`node tests/live_events_browser.cjs`. Sie starten eigene lokale Testserver.

Firmwarebau benötigt zusätzlich die in der Firmware-Anleitung aufgeführten
Werkzeuge. `sqlite3` als CLI ist optional zur Administration; Python kann die
Datenbank bereits ohne dieses zusätzliche Paket verwenden.

Referenzen: [Debian python3-venv](https://packages.debian.org/trixie/python3-venv),
[Apache Header-Verarbeitung](https://httpd.apache.org/docs/2.4/mod/mod_headers.html),
[aiohttp](https://docs.aiohttp.org/en/stable/).


### Öffentliche Routingregionen

`regions.py` enthält die bekannten öffentlichen Regionsnamen in `PUBLIC_REGIONS`.
Für einen anderen Standort diese Liste entsprechend der Repeater-Konfiguration
anpassen. Private Regionsschlüssel werden nicht benötigt oder gesucht.

Beim ersten Start nach diesem Update entstehen die zusätzlichen SQLite-Tabellen
`region_events` und `region_meta` in der bestehenden Anwendungsdatenbank.
Vorhandene Rohpakete werden schrittweise nachgetragen; die Stats-Seite zeigt den
Fortschritt als Hinweis. Die Regionszählung behält sieben Tage, auch wenn das
Roharchiv früher bereinigt wird. Bei bereits gelöschten Rohpaketen kann keine
ältere Regionshistorie rekonstruiert werden. Rohpakete bleiben unverändert.
