# Änderungsprotokoll und Captcha-Sperren

Manuelle Hop-Zuordnungen werden mit Zeitpunkt, tatsächlicher Client-IP,
Paket-ID, Hop-Index, Kontext sowie vorheriger und neuer Stations-ID protokolliert.
Auch Zurücksetzen auf Automatik und abgewiesene Speicherversuche werden erfasst.
Die IP wird über dieselbe freigegebene Proxy-Kette wie beim API-Limit bestimmt.

Das Protokoll liegt ausschließlich in der lokalen SQLite-Datenbank
`/var/lib/meshcore-web/packets.sqlite3`; es ist nicht über die öffentliche API
abrufbar. Bearbeiter-Passwörter, Captcha-Antworten, Captcha-IDs, Cookies und vollständige Request-Bodys
werden nicht gespeichert.

- `hop_preference_audit`: letzte 10.000 erfolgreiche und abgewiesene Versuche.
- `hop_preference_history`: letzte 2.000 erfolgreiche Änderungen, jetzt zusätzlich
  mit `client_ip`. Alte Einträge bleiben erhalten, ihre IP bleibt unbekannt (`NULL`).
- `captcha_failures`: falsche Antworten für das gleitende Fünf-Minuten-Fenster.
- `captcha_ip_bans`: IP-Sperren mit Beginn und Ablauf als Unix-Zeit.

Eine erfolgreiche Änderung und ihr Protokolleintrag werden in derselben
Transaktion gespeichert. Schlägt das Protokollieren fehl, wird die Änderung
zurückgerollt. Bei abgewiesenen Versuchen und gestörter Datenbank wird der
bereinigte Eintrag ersatzweise ins Dienstjournal geschrieben.

## Sperrregel

**Fünf falsche Antworten innerhalb von 300 Sekunden sperren die Client-IP
für 3.600 Sekunden.** Die fünfte falsche Antwort löst die Sperre sofort aus.
Falsche Bearbeiter-Passwörter sowie vorhandene, noch gültige Captchas derselben
Sitzung mit falscher Antwort zählen. Abgelaufene, fehlende, fremde oder bereits verbrauchte Captchas werden
abgewiesen und protokolliert, erhöhen diesen Zähler aber nicht.

Die Sperre gilt auf Anwendungsebene für alle neuen Anfragen an das Webboard,
einschließlich API, Captcha-Ausgabe und HTML. Antwort: HTTP `403`,
`error=ip_temporarily_blocked`, `blocked_until` und `Retry-After` in Sekunden.
Offene SSE-Verbindungen enden beim nächsten Ereignis, spätestens beim nächsten
zehnsekündigen Statusintervall. Weitere Zugriffe verlängern die Sperre nicht.

Zähler und Sperren überstehen einen Dienstneustart. Nach einer Stunde endet die
Sperre automatisch. Mehrere Nutzer hinter derselben NAT-Adresse teilen eine IP.
Das Captcha bestätigt nicht die sachliche Richtigkeit einer Stationszuordnung.

## Protokoll und aktive Sperren ansehen

Auf der VM als Administrator:

```sh
sudo python3 - <<'PY'
import json, sqlite3
con = sqlite3.connect('file:/var/lib/meshcore-web/packets.sqlite3?mode=ro', uri=True)
con.row_factory = sqlite3.Row
for row in con.execute('''SELECT datetime(created,'unixepoch') AS utc,
    client_ip,outcome,reason,http_status,packet_id,hop_index,context,
    old_node,new_node,datetime(blocked_until,'unixepoch') AS blocked_until_utc
    FROM hop_preference_audit ORDER BY id DESC LIMIT 50'''):
    print(json.dumps(dict(row), ensure_ascii=False))
print('Aktive Sperren:')
for row in con.execute('''SELECT client_ip,datetime(blocked_until,'unixepoch') AS until_utc
    FROM captcha_ip_bans WHERE blocked_until>strftime('%s','now')'''):
    print(dict(row))
con.close()
PY
```

Wichtige Gründe: `saved`, `reset`, `editor_wrong`, `editor_required`, `editor_unconfigured`, `captcha_wrong`, `captcha_expired`,
`captcha_invalid`, `captcha_missing`, `candidate_not_allowed`,
`revision_conflict`, `invalid_fields`, `invalid_json`, `payload_too_large`,
`request_not_allowed`, `rate_limit`, `ip_blocked`.
Bei früh abgewiesenen Anfragen sind Paket-, Hop- oder Kontextfelder möglicherweise
`NULL`, weil die unzulässige Eingabe nicht weiter verarbeitet wurde.

Tests: `python -m unittest discover -s tests -q`. Sie prüfen unter anderem
Migration, Transaktions-Rollback, Geheimnisschutz, Proxy-IP, Fünf-Minuten-Grenze,
Sperrdauer, Neustart-Persistenz und das Beenden offener Liveverbindungen.

## Passive SNR-Berichte

Die SNR-Seite bietet unter **Messquelle**: alle, lokal, Discovery und Trace.
Lokale Strecken sind durchgezogen, gemeldete Strecken gestrichelt mit Pfeil
zum messenden Empfänger. Unbekannte Sender erhalten nur einen Empfängermarker;
mehrdeutige Empfänger bleiben in der Liste. Die Info-Ansicht erklärt die Grenzen.

Die Auswertung liest auch ältere Rohpakete. Es gibt keine Datenbankmigration,
keine zusätzlichen Funkabfragen und keine Änderungen an Geräteidentität oder Firmware.
Ein eigener protokollierter Discovery-Aufruf kann die Senderzuordnung ergänzen;
ansonsten bleiben fremde Anfrager unbekannt. Die Zeitfilter verwenden Collectorzeit.

Protokollgrundlage: [MeshCore Trace-Verarbeitung](https://github.com/meshcore-dev/MeshCore/blob/main/src/Mesh.cpp)
und [Discovery-Payload](https://github.com/meshcore-dev/MeshCore/blob/main/docs/payloads.md#control-data).
Details zu Richtung, Duplikatfilter und API-Feldern: [API.md](API.md#heatmapsnr-activityperiodday).

Prüfung: `python -m unittest discover -s tests -q` und
`node tests/reported_quality_browser.cjs` (Playwright installiert). Die neuen Tests prüfen
Binärformat, negative SNR-Werte, Hashbreiten, Archivdaten, Empfangsrichtung,
unbekannte Sender, Mehrdeutigkeiten, Discovery-Zeitfenster und Trace-Duplikate.
Der Browsertest prüft Filter, Pfeile, fehlende Strecken, sichere Stationsnamen und Mobilansicht.

## Funkstatistik

Beim Start wird die Tabelle `radio_history` automatisch ergänzt; bestehende
Pakete bleiben erhalten. Vor einem Update ein SQLite-Onlinebackup erstellen.
Etwa ein Messstand pro Minute, sieben Tage Aufbewahrung (rund 11.000 Zeilen).
Der letzte Stand wird nach Dienstneustarts wieder geladen. Bootwechsel,
Zählerrücksprünge und Abstände außerhalb 30–180 Sekunden ergeben keine
Funkzeitdifferenz. Fehlende Messungen erscheinen als Lücken.

Es ist kein Firmwareupdate nötig, sofern der Heartbeat bereits
`radio.tx_air_secs`, `radio.rx_air_secs` und `radio.noise_floor` liefert.
Nicht vorhandene Geräte-Zähler werden nicht ergänzt oder als Null angezeigt.

Der Sieben-Tage-Verlauf verwendet zusätzlich `packet_hourly` und `stats_meta`.
Beim ersten Start werden vorhandene Rohpakete einmalig zu Stundensummen
zusammengefasst. Neue eindeutige Pakete erhöhen die Summen in derselben
Transaktion; Neustarts und doppelte Geräte-Sequenzen zählen nicht doppelt.
Die Stundensummen bleiben unabhängig vom Rohpaketlimit sieben Tage plus
laufende Stunde erhalten. Bereits gelöschte Historie wird nicht rekonstruiert.

## Bearbeiter-Zugang

Gemeinsame Hop-Zuordnungen benötigen ein zufälliges Bearbeiter-Passwort.
Es wird nicht im Repository oder im Browser-Speicher abgelegt und nicht protokolliert.
Die Oberfläche fragt es bei jedem Speichern ab; das Captcha bleibt eine zusätzliche
Bedienhürde. Fünf falsche Passwort-/Captcha-Eingaben in fünf Minuten sperren die IP
für eine Stunde. Fehlendes Passwort zählt nicht als Fehlversuch.

Vor Start mit der aktualisierten systemd-Unit als root einmal einrichten:

```bash
python3 - <<'PYKEY'
import os, secrets
fd = os.open('/etc/meshcore-editor', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as stream:
    stream.write(secrets.token_urlsafe(32) + '\n')
PYKEY
systemctl daemon-reload
systemctl restart meshcore-web
```

Eine vorhandene Datei wird absichtlich nicht überschrieben. Das Passwort kann
root mit `cat /etc/meshcore-editor` anzeigen. systemd reicht es mit `LoadCredential`
an den Dienst weiter; die Anwendung hält nur einen Vergleichsdigest. Für einen
Passwortwechsel die Datei sicher ersetzen und den Dienst neu starten.
Zum Bearbeiten HTTPS oder einen auf localhost endenden SSH-Tunnel verwenden.


## Eingabegrenzen und Protokolle

Der lokale Apache normalisiert den HTTPS-Status. Nur der konfigurierte vorgeschaltete
Proxy darf HTTPS bestätigen; Bearbeiter-Freigabe und Secure-Cookie nutzen dieselbe
Prüfung. Direkter HTTP-Lesezugang bleibt möglich. Anfragekörper sind auch am
Apache auf 1 KiB begrenzt.

Aufwendige API-Leseabfragen haben ein gemeinsames Arbeitsbudget: zwei aktiv,
vier wartend, zwei Sekunden Wartezeit, 30 Sekunden Bearbeitungszeit. Überlast
liefert 503/Retry-After. Die Laufzeitgrenze wirkt an asynchronen Unterbrechungspunkten;
sie ersetzt weder Datenmengenlimits noch die systemd-Speichergrenze.

Der Collector übernimmt nur definierte Felder mit geprüften Typen, Wertebereichen
und Paketlängen. JSON-Zeilen sind auf 4096 Byte begrenzt; doppelte Felder und
nicht endliche Zahlen werden abgewiesen. Das Verarbeitungsbudget erlaubt
50 Zeilen/s mit 128 Zeilen kurzzeitigem Vorrat, auch über Wiederverbindungen hinweg.
Ungültige optionale Funkmesswerte werden verworfen, ohne gültige Heartbeats zu verlieren.

`meshcore-device-guard.service` beschränkt den Dienstnutzer am konfigurierten RAK
auf dessen Telemetrie-Port. Konfiguration: `/etc/meshcore-device-guard.json`;
Anwendung über `systemctl reload meshcore-device-guard`. Änderungen von Geräte-IP
oder Port müssen in Anwendung und Guard übereinstimmen. Andere Firewalltabellen
werden nicht verändert. Die Gerätesoftware muss den Collector ebenfalls als
zulässigen Client einschränken (siehe Firmware-README).

**Verbleibende Grenze:** Der TCP-Gerätestream bleibt unverschlüsselt und vertraut
dem Netzpfad. Geräte-ID und IP-Freigabe ersetzen keine kryptografische
Gegenstellen-Authentisierung. Die HTTP-WAF schützt diesen Gerätekanal nicht.

Auf der VM liegen die Apache-Protokolle wie gewohnt unter `/var/log/apache2/`:

```sh
sudo tail -n 50 /var/log/apache2/access.log
sudo tail -n 50 /var/log/apache2/error.log
sudo journalctl -u meshcore-web --since "1 hour ago" --no-pager
```

Apache rotiert täglich und bewahrt 14 Rotationen auf. Bei weitergeleiteten
Aufrufen kann das Access-Log die Proxy-Adresse zeigen; die ursprüngliche Client-IP
steht im Access-Log des vorgeschalteten Proxys beziehungsweise im privaten
Änderungs-Audit. Fehlende/ungültige Geräteframes und Arbeitslimits erscheinen im
Dienstjournal; Limitmeldungen sind gedrosselt. Kennwörter, Cookies und vollständige
Anfragekörper werden dafür nicht protokolliert.
