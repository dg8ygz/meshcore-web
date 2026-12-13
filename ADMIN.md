# Änderungsprotokoll und Captcha-Sperren

Manuelle Hop-Zuordnungen werden mit Zeitpunkt, tatsächlicher Client-IP,
Paket-ID, Hop-Index, Kontext sowie vorheriger und neuer Stations-ID protokolliert.
Auch Zurücksetzen auf Automatik und abgewiesene Speicherversuche werden erfasst.
Die IP wird über dieselbe freigegebene Proxy-Kette wie beim API-Limit bestimmt.

Das Protokoll liegt ausschließlich in der lokalen SQLite-Datenbank
`/var/lib/meshcore-web/packets.sqlite3`; es ist nicht über die öffentliche API
abrufbar. Captcha-Antworten, Captcha-IDs, Cookies und vollständige Request-Bodys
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
Nur ein vorhandenes, noch gültiges Captcha derselben Sitzung mit falscher Antwort
zählt. Abgelaufene, fehlende, fremde oder bereits verbrauchte Captchas werden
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

Wichtige Gründe: `saved`, `reset`, `captcha_wrong`, `captcha_expired`,
`captcha_invalid`, `captcha_missing`, `candidate_not_allowed`,
`revision_conflict`, `invalid_fields`, `invalid_json`, `payload_too_large`,
`request_not_allowed`, `rate_limit`, `ip_blocked`.
Bei früh abgewiesenen Anfragen sind Paket-, Hop- oder Kontextfelder möglicherweise
`NULL`, weil die unzulässige Eingabe nicht weiter verarbeitet wurde.

Tests: `python -m unittest discover -s tests -q`. Sie prüfen unter anderem
Migration, Transaktions-Rollback, Geheimnisschutz, Proxy-IP, Fünf-Minuten-Grenze,
Sperrdauer, Neustart-Persistenz und das Beenden offener Liveverbindungen.
