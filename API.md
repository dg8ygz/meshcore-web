# HTTP-API

Die API liefert die Daten des eigenen Collectors als JSON und Liveereignisse
als **Server-Sent Events (SSE)**. Sie benötigt keinen Zugriff auf den Funkempfänger.

- Öffentliche Instanz: **https://hamnet-bielefeld.de/meshcore/api**
- Eigene Installation hinter dem mitgelieferten Proxy: `/meshcore/api`
- Backend direkt: `http://127.0.0.1:8765/api`

Die API hat keine eigene Anmeldung und keine Versionsnummer im URL-Pfad.
Ein Betreiber kann den Zugriff am Proxy schützen. Zusätzliche Antwortfelder
sollten Clients ignorieren. Fremde Browser-Webseiten erhalten keine CORS-Freigabe;
serverseitige Clients und `curl` können die öffentliche Instanz abrufen.

## Schnellstart

```sh
API_BASE='https://hamnet-bielefeld.de/meshcore/api'
curl -fsS "$API_BASE/state"
curl -N "$API_BASE/events"
```

Der zweite Aufruf bleibt offen; mit Strg+C beenden. Das ist kein MQTT oder
WebSocket. Der separate Geräteport TCP 5001 liefert **NDJSON vom RAK an genau
einen zugelassenen Collector**; er ist nicht die öffentliche HTTP-API.
Das Geräteprotokoll ist in der [README](README.md#voraussetzung-telemetriestream)
und unter [Firmware](firmware/rak4631/README.md) beschrieben.

## Limit: 30 Anfragen je 10 Sekunden und IP

Alle `/api`- und `/api/*`-Anfragen teilen ein gleitendes Zehn-Sekunden-Fenster:
maximal 30 zugelassene Anfragen je Client-IP, unabhängig von Endpunkt,
HTTP-Methode oder Query-Parametern. Auch fehlgeschlagene zugelassene Aufrufe zählen.
HTML, JavaScript, CSS und Kartenkacheln zählen nicht zu diesem API-Limit.

Eine SSE-Verbindung zählt beim Aufbau einmal. Ihre laufenden Ereignisse zählen
nicht einzeln. Eine Wiederverbindung zählt erneut. Mehrere Nutzer hinter
derselben öffentlichen NAT-Adresse teilen sich das Kontingent.

Bei Überschreitung kommt **HTTP 429**, zum Beispiel:

```http
HTTP/1.1 429 Too Many Requests
Retry-After: 7
Cache-Control: no-store
Content-Type: application/json
```

```json
{"error":"rate_limit_exceeded","message":"Maximal 30 API-Anfragen pro 10 Sekunden je IP-Adresse.","retry_after":7}
```

`Retry-After` und `retry_after` nennen die Wartezeit in Sekunden. Abgewiesene
Anfragen verlängern die Sperrfrist nicht. Reguläre JSON-Antworten enthalten
`X-RateLimit-Limit`, `X-RateLimit-Remaining` und `X-RateLimit-Window`.
Für häufige Aktualisierungen SSE verwenden; bei `429` erst nach der Wartezeit
neu anfragen. Die Weboberfläche berücksichtigt diese Frist automatisch.

**Proxy-Konfiguration:** `MESHCORE_TRUSTED_PROXIES` enthält eine kommaseparierte
Liste exakter Proxy-IP-Adressen, standardmäßig `127.0.0.1,::1`. Bei mehreren
Proxy-Stufen deren Adressen ergänzen. `X-Forwarded-For` wird nur von diesen
Proxys und von rechts nach links bis zum ersten nicht als Proxy freigegebenen Absender ausgewertet.
Ein beliebiger Client darf seine Identität nicht durch eigene Header ersetzen.
Das Kontingent liegt im RAM des einzelnen Backend-Prozesses und beginnt bei
einem Dienstneustart neu; mehrere Backend-Prozesse würden einen gemeinsamen
Limiter benötigen.

## Endpunkte

Die Pfade gelten relativ zu `API_BASE`:

| Methode | Pfad | Inhalt |
| --- | --- | --- |
| GET | `/state` | Empfängerstatus, sichtbare Knoten, jüngste Pakete und Zähler |
| GET | `/packets` | Gefilterte Paketliste, ohne Rohpakete |
| GET | `/packet/{id}` | Einzelpaket einschließlich Rohdaten und Hop-Kandidaten |
| GET | `/activity` | Heatmap-Strecken, Nachbarn und SNR/RSSI-Auswertung |
| GET | `/groups` | Zusammengefasste Gruppennachrichten und Kanalzähler |
| GET | `/stats?period=day` | Funkzeit, Rauschpegel, Paketaufkommen und Pakettypen |
| GET | `/events` | Dauerhafter SSE-Ereignisstrom |
| GET | `/live?cursor=…` | Neue Ereignisse als endliche JSON-Antwort für Proxies ohne SSE |
| GET | `/hop-captcha` | Captcha für eine gemeinsame Anzeige-Vermutung |
| GET | `/hop-captcha/{id}.svg` | Captcha-Bild, benötigt dasselbe Session-Cookie |
| POST | `/hop-preferences` | Anzeige-Vermutung nach Captcha speichern oder entfernen |

Die API bietet keine Befehle zum Funksenden, Flashen oder Ändern der
Gerätekonfiguration.

## Filter, Zeitangaben und Grenzen

`period=hour|day|week|all`, Standard `hour`; `direction=all|rx|tx`, Standard `all`.
Die Richtungswahl gibt es bei `/packets` und `/groups`.
`all` bedeutet die verfügbare Historie, nicht unbegrenzte Aufbewahrung:
höchstens sieben Tage beziehungsweise ungefähr 100.000 Paketkopien.

Collector-Zeitangaben sind Unix-Sekunden, teils mit Nachkommastellen.
`received_at`, `first_seen` und `last_seen` sind für die zeitliche Einordnung
maßgeblich. `device_ts` ist die möglicherweise unsynchronisierte Empfängeruhr;
`device_time_status` kennzeichnet sie mit `unset`, `fallback` oder
`unverified` gemäß aktuellem Antwortformat. `uptime_ms` sind Millisekunden.
RSSI steht in dBm, SNR in dB; `null` bedeutet keinen Messwert.

### Status: `/state?period=hour`

Antwortfelder: `status`, `receiver`, `nodes`, `packets`, `counts_hour`,
`stored`, `coverage`, `neighbors`.

- `status.connected`: TCP-Verbindung zum RAK besteht.
- `status.healthy`: verbunden und Heartbeat jünger als 20 Sekunden.
- `status.last_heartbeat`, `last_packet`, `server_time`: Zeitbasis und letzte Daten.
- `status.heartbeat`: letzte Gerätemeldung inklusive Boot-ID, Sequenz und Pufferverlusten;
  Stream3 ergänzt `watchdog` und `reset_reason` (`2` = Hardware-Watchdog).
- `status.collector_watchdog`: Aktivierung, Stillstand, Neustartzähler und letzter Anlass.
- `status.radio`: Airtime-Auswertung; `stale`/`error` beachten, Prozentwerte können `null` sein.

`period` beeinflusst die sichtbaren Knoten/Nachbarn. `packets` enthält immer
höchstens die 60 jüngsten Archivpakete; `counts_hour` bleibt auf die letzte Stunde
bezogen. Für eine zeitlich gefilterte Paketliste `/packets` nutzen.

### Pakete: `/packets?period=day&direction=rx&limit=100`

Antwort: `{"packets":[...]}`; neueste ID zuerst. Standardlimit 100, Maximum 300;
ganzzahlige Limits werden auf 1–300 begrenzt. Es gibt hier keinen Seiten-Cursor.

Optional: `station=ABCD12` oder `station=Bergstation`. Der Filter sucht im gesamten
Pfad nach 1-/2-/3-Byte-IDs (2/4/6 Hexzeichen, optional mit Leerzeichen, `:` oder `-`)
oder nach einem Teil des angezeigten Stationsnamens, ohne Groß-/Kleinschreibung.
Hex-Eingaben treffen den Anfang einer längeren ID; unbekannte kurze Hops werden
nicht zu einer längeren Identität ergänzt. Namen berücksichtigen zugeordnete
Stationen einschließlich angezeigter Vermutungen, nicht alle ungewählten Kandidaten.
Ursprung und eigene Station zählen, wenn sie im angezeigten Pfad vorkommen.
Direktrouten können über vorhandene Pfad-IDs gefunden werden, auch ohne Namen.
Eine reine Hex-Eingabe mit 2/4/6 Zeichen wird als ID statt als Name interpretiert.
Leere Eingabe hebt den Stationsfilter auf; maximal 80 Zeichen. Die Suche erfolgt
vor dem Ergebnislimit über die gespeicherten Pakete im gewählten Zeitraum.
Maximal zwei Stationssuchen gleichzeitig; weitere erhalten HTTP 429 mit Retry-After.

Wichtige Paketfelder: `id`, `received_at`, `direction`, `kind`, `label`, `seq`,
`boot`, `device_ts`, `device_time_status`, `rssi`, `snr`, `path`, `packet_hash`,
`route_info`, `display_route`.

`GET /packet/123` liefert das Detail direkt als Objekt, zusätzlich mit `raw`
(Hexdaten) und gegebenenfalls `display_route.hops[].nearby_candidates`.
Die ID stammt aus der Paketliste; fehlende oder ungültige IDs ergeben `404`.
`route_info` enthält die ursprüngliche Zuordnung, `display_route` zusätzlich
gekennzeichnete Anzeige-Vermutungen. Kurze Hop-Hashes beweisen keine Identität.

### Heatmap/SNR: `/activity?period=day`

Antwortfelder: `receiver`, `period`, `generated_at`, `radius_km`, `rx_packets`,
`mapped_packets`, `observed_nodes`, `edge_count`, `max_count`, `edges`, `neighbors`,
`reported_quality`.
`edges` enthält höchstens 300 Strecken mit `from`, `to`, `count`, `last_seen`,
`probable`; `edge_count` nennt die ungekürzte Anzahl. Ergebnisse werden 30 Sekunden
gecacht. Bei dieser Auswertung entspricht `all` dem Sieben-Tage-Zeitraum.

Nachbarn enthalten, soweit vorhanden, `snr_avg/min/max/last/samples` und
entsprechende `rssi_*`-Felder. SNR/RSSI gelten ausschließlich für den letzten
empfangenen Hop zum eigenen Empfänger. Wiederholte RX-Kopien zählen als weitere
Beobachtungen; TX und manuelle Anzeige-Vermutungen verändern diese Statistik nicht.

`reported_quality` ergänzt **passiv mitgehörte, unsignierte** Discovery- und
Trace-SNR-Berichte. Diese Werte werden nicht in `neighbors` oder `edges` gemischt.
Auch gespeicherte Rohpakete werden ausgewertet; zusätzliche Funkabfragen gibt es nicht.

- `reports`: höchstens 300 Messreihen, neueste zuerst. Pro Messreihe: `source`
  (`discovery`/`trace`), `from`, `to`, `verified=false`,
  `snr_avg/min/max/last/samples`, `last_seen` (Collectorzeit) und `packet_hash`
  der letzten berücksichtigten Beobachtung. Kein fremder RSSI wird erfunden.
- Endpunkte: `prefix`, `node` (oder `null`), `state`, `candidates`.
  Zustände: `unknown_sender`, `unknown`, `ambiguous`, `out_of_range`, `probable`,
  `reported_id`, `local_request`. `reported_id` ist eine unbestätigte Schlüsselangabe.
  Kurze Präfixe werden nur bei einem regional verbleibenden Katalogtreffer zugeordnet;
  Kandidaten ohne Koordinaten bleiben erhalten. Keine manuellen Hop-Annahmen.
- Richtung: **Sender → messender Empfänger**. Trace-SNR Nummer *i* gehört zu
  Route[*i*−1] → Route[*i*]; für *i*=0 bleibt der Sender unbekannt. Das normale
  `path`-Feld eines Trace ist leer: seine ursprünglichen Bytes sind SNR-Werte.
  Discovery nennt den messenden Antwortgeber, nicht den ursprünglichen Sender.
  Nur ein eigener protokollierter Zero-Hop-TX-Aufruf mit gleichem Tag innerhalb
  von 60 Sekunden erlaubt `local_request` als Senderzuordnung.
- Bei unbekanntem Sender kann eine Messreihe mehrere verschiedene Sender enthalten;
  sie beschreibt **keine einzelne Verbindung**. Fehlende Endpunkte nie überbrücken.
- `packets`, `samples`, `duplicate_samples`, `invalid_packets`, `group_count`,
  `omitted_samples`, `truncated` geben Umfang und Begrenzung an. Identische Werte
  desselben Payload-Hash/Hop-Index zählen innerhalb von 300 Sekunden nur einmal
  (Duplikatcache: 20.000 Einträge). Maximal 2.000 Messreihen werden aggregiert;
  zusätzliche Samples werden als `omitted_samples` gezählt. `samples` umfasst
  auch nicht dargestellte Reihen; die Oberfläche zählt nur ihre aktuelle Auswahl.

In `/packet/{id}` enthalten passende Pakete zusätzlich `trace` (`tag`, `flags`,
`hash_bytes`, `route`, `snr`) oder `discovery` (`type`, `tag`, bei Antworten
`node_type`, `snr`, `reporter_prefix`). SNR-Werte stehen in dB.

### Chat: `/groups`

Zusätzlich zu `period` und `direction`:

| Parameter | Standard | Bedeutung |
| --- | --- | --- |
| `channel` | leer | Alle Gruppen; alternativ exakter Name aus `public_channels` |
| `show_encrypted` | `0` | `1` zeigt auch nicht lesbare Nachrichten |
| `limit` | `50` | 1–100 unterschiedliche Nachrichten |
| `snapshot` | aktuelle größte Paket-ID | Obere ID-Grenze für weitere Seiten |
| `before` | keine Begrenzung | Exklusiver Cursor aus `next_before` |

```sh
curl -fsS --get "$API_BASE/groups" \
  --data-urlencode 'period=day' --data-urlencode 'channel=#nrw' \
  --data-urlencode 'limit=20'
```

Das `#` muss URL-kodiert sein (`%23`); sonst interpretiert der Client es als Fragment.
`Public` und `#public` sind unterschiedliche Kanäle. Ungültige Gruppenfilter,
unbekannte Kanäle oder Limits außerhalb des Bereichs ergeben `400`.

Antwortfelder: `messages`, `total_messages`, `total_copies`, `snapshot`,
`next_before`, `show_encrypted`, `channel`, `public_channels`, `group_counts`,
`all_groups_total`, `healthy`.

Nachrichten enthalten `last_id`, `hash`, `first_seen`, `last_seen`, `copies`,
`rx`, `tx`, `status`, `channel`, `sender`, `text`, `sent_at`, `rssi`, `snr`, `hops`.
`status` ist `decoded`, `encrypted` oder `invalid`. `sender` und `sent_at` sind
unbestätigte Angaben aus dem Nachrichtentext. Nur eingerichtete öffentliche Kanäle
werden dekodiert; unbekannte Inhalte bleiben unlesbar.

Für die nächste Seite dieselben Filter und `snapshot` mitsenden und
`before=next_before` setzen. Bei `next_before=null` endet die Liste.
Der Snapshot fixiert die obere ID-Grenze; relative Zeitfilter laufen weiter.
`group_counts` zählt unterschiedliche Nachrichten aller Kanäle im Filterzeitraum,
unabhängig von gewähltem Kanal und Seite. `total_*` bezieht sich auf die gewählte
Gruppe. Unbekannte verschlüsselte Nachrichten können in `all_groups_total`
enthalten sein, ohne einem bekannten Kanal zugerechnet zu werden.

### Live: `/events`

Antworttyp `text/event-stream`. Jede Nachricht besteht aus `id:`, `event:` und
`data:` mit JSON, abgeschlossen durch eine Leerzeile.

| Ereignis | Daten / Verhalten des Clients |
| --- | --- |
| `status` | Statusobjekt wie `state.status`; sofort beim Verbinden und danach regelmäßig |
| `packet` | Neues Paket wie in `/packets`, ohne `raw` |
| `nodes` | Aktualisierte sichtbare Knotenliste |
| `route_preferences` | Neue `revision`; betroffene Paketdetails neu laden |
| `resync` | `{}`; Zustand/Historie neu abrufen, da Ereignisse verpasst wurden |

```javascript
const stream = new EventSource('/meshcore/api/events');
stream.addEventListener('packet', event => console.log(JSON.parse(event.data)));
stream.addEventListener('resync', () => { /* Zustand mit GET /api/state neu laden */ });
```

Maximal 50 gleichzeitige Streams, je Verbindung 64 gepufferte Ereignisse.
`id:` ist ein Cursor für `/live`. SSE selbst wertet `Last-Event-ID` nicht aus;
nach einem SSE-Reconnect den Zustand neu laden. Der Proxy sollte
`text/event-stream` nicht komprimieren/puffern.

### Proxy-kompatible Aktualisierung: `/live`

Normale HTTPS-GET-Anfrage, Antwort `application/json` mit `Content-Length` und
`Cache-Control: no-store`. Alle fünf Sekunden abrufen; der bestehende API-
Grenzwert und IP-Sperren gelten auch hier. Keine offene Streaming-Verbindung.

```json
{"cursor":"0123456789abcdef:42","resync":false,"more":false,
 "events":[{"id":"0123456789abcdef:42","event":"packet","data":{"id":123}}],
 "status":{"healthy":true}}
```

Das Beispiel kürzt Paket und Status. `status` ist immer der aktuelle
Empfängerstatus. `events` enthält maximal 50 Ereignisse in aufsteigender Folge:
`packet`, `nodes` (nur `{}`, Knoten neu laden) oder `route_preferences`.
Den zurückgegebenen Cursor beim nächsten Abruf mitgeben. Bei `more:true`
folgen weitere Seiten; den Abfragetakt und das Rate-Limit weiterhin einhalten.

Der RAM-Puffer hält maximal 256 Ereignisse und 1 MiB Nutzdaten. Ohne Cursor,
nach einem Dienstneustart oder bei einer Pufferlücke kommt `resync:true`:
Zustand und Historie neu laden und mit dem neuen Cursor fortfahren.
Unzulässige Cursor ergeben HTTP 400. Der Puffer ersetzt kein Archiv.

Alle vier Webseiten versuchen zuerst SSE. Bei Verbindungsfehlern oder nach
20 Sekunden ohne Ereignis wechseln sie für diesen Seitenaufruf auf `/live`.
Ein Neuladen versucht SSE erneut. Hintergrund-Tabs fragen höchstens alle
15 Sekunden ab; bei Fehlern verlängert sich das Intervall bis 60 Sekunden,
`Retry-After` wird zusätzlich berücksichtigt. Blockiert das Büronetz auch
normale API-Aufrufe, kann dieser Rückfall die Sperre nicht beheben.

### Anzeige-Vermutungen ändern

Gemeinsame Änderungen benötigen zusätzlich ein Bearbeiter-Passwort. Lesen und
lokale Vorschauen bleiben öffentlich. Ein Captcha allein berechtigt nicht zum Speichern.

1. Paketdetail laden und einen Hop mit `editable=true` auswählen.
2. `GET /hop-captcha`: liefert `id`, `image`, `expires_seconds` (180) und setzt
   `meshcore-edit-session`. `image` ist relativ zur Webboard-Basis, nicht zur API-Basis.
3. Bild mit demselben Cookie laden und Captcha manuell beantworten.
4. `POST /hop-preferences`, Content-Type `application/json`, Header
   `X-MeshCore-Edit: 1`, `X-MeshCore-Editor-Key: <Bearbeiter-Passwort>`, dasselbe Cookie.
   Nur über HTTPS oder einen lokalen SSH-Tunnel senden. JSON-Felder: `packet_id` (Integer),
   `hop_index` (nullbasierter Integer), `node_id` (64-stellige Großbuchstaben-Hex-ID
   aus `nearby_candidates` oder `null` für Automatik), `revision` aus
   `preference_revision`, `captcha_id`, `captcha_answer` (Zeichenfolge).

Erfolg: `saved`, neue `revision`, `scope`. Bei `409` Detail und Revision neu laden;
bei falschem/verbrauchtem/abgelaufenem Captcha (`403`) ein neues Captcha holen.
Der Cookie-Pfad ist auf `/meshcore/` ausgelegt. Eine Änderung betrifft nur die
Anzeige-Vermutung für dieses Kürzel beim Bezugsknoten, nicht das Funkarchiv.

## Captcha-Sperren und Protokollierung

Fünf falsche Bearbeiter-Passwörter oder Antworten auf gültige Captchas innerhalb von fünf Minuten sperren
die tatsächliche Client-IP eine Stunde lang für das Webboard. HTTP `403` mit
`error=ip_temporarily_blocked`, `blocked_until` (Unix-Sekunden) und `Retry-After`
zeigt diese Sperre an. Auch neue SSE-Verbindungen werden abgewiesen; bereits
offene Streams werden beendet. Abgelaufene Captchas zählen nicht als falsche
Antwort. Die Sperre übersteht Dienstneustarts und wird nicht durch weitere
Anfragen verlängert.

Änderungen und abgewiesene Speicherversuche werden serverseitig mit Client-IP
protokolliert. Das Protokoll ist nicht öffentlich abrufbar. Einzelheiten und
Administrationsbefehle: [ADMIN.md](ADMIN.md).

## Fehler

`400` ungültige Eingabe, `403` Captcha/Änderungsanforderung abgelehnt,
`404` Paket/Captcha fehlt, `409` veraltete Revision, `413` JSON größer als 1 KiB,
`429` API-, Captcha- oder SSE-Limit, `503` Bearbeiter-Zugang nicht eingerichtet oder Auswertung ausgelastet.
Aufwendige Leseabfragen teilen sich zusätzlich zwei Arbeitsplätze und maximal
vier Warteplätze. Nach zwei Sekunden Wartezeit oder 30 Sekunden Bearbeitung
folgt `503` mit `Retry-After: 5`. Das betrifft State, Activity, Groups, Packets,
Stats und Paketdetails. Browserabbrüche geben laufende Leseaufträge frei.

SSE ist auf vier Verbindungen je IP und insgesamt 50 begrenzt. Chat-Auswertungen
werden für 15 Sekunden geteilt zwischengespeichert (maximal 4 MiB).
Nur das allgemeine API-Limit garantiert den oben beschriebenen JSON-Fehler und
`Retry-After`; andere Fehlermeldungen können Klartext sein. HTTP-Status prüfen,
bevor eine Fehlerantwort als JSON gelesen wird.

## Prüfung

```sh
.venv/bin/python -m unittest discover -s tests -q
node tests/api_client_browser.cjs
```

Der Browsertest benötigt Playwright mit Chromium. Er prüft die Wartezeit nach
`429`, zusammengefasste parallele Lesezugriffe, POST-Wiederholungen und das
Captcha-Bild. Netzwerkfehler lösen keine automatische POST-Wiederholung aus.
Die Python-Tests prüfen Zeitfenster, parallele Zugriffe und Proxy-Adressen.

### Funkstatistik: `GET /api/stats?period=day`

Zeiträume: `hour`, `day` (Standard), `week`; andere Werte liefern HTTP 400.
`counts` und `types` zählen archivierte RX-/TX-Ereignisse im gewählten Zeitraum,
inklusive erneut empfangener Funkkopien. TX umfasst Weiterleitungen und eigene
Aussendungen. `series` enthält bis zu 336 Zeitfenster mit Paketzahlen,
`rx_percent`, `tx_percent`, `noise` (dBm-Mittel), `noise_min`, `noise_max` und
`measured_seconds`. Stunden-/Tages-/Wochenansichten verwenden 60/300/1800 Sekunden.
Funkzeitanteile werden nach zeitlicher Überlappung der Messintervalle gewichtet;
sie gelten nur für `measured_seconds`, nicht automatisch das ganze Zeitfenster.

`null` bedeutet keine Messung, niemals gemessene Null. `packet_history_since`
und `radio_history_since` benennen den ältesten verfügbaren Datensatz.
Das Paketarchiv kann durch die Mengenbegrenzung kürzer als der Zeitraum sein.
Messhistorie wird ab Einführung der Stats-Seite sieben Tage lang gespeichert;
ältere Funkzeit-/Rauschwerte werden nicht geschätzt. `status` enthält zusätzlich
den aktuellen Collector- und Radiozustand. Die Aggregation wird 30 Sekunden
zwischengespeichert, die HTTP-Antwort ist `no-store`. Es gelten die vorhandenen
API-Limits. Die Seite `/stats` verwendet kurze HTTP-Abrufe ohne SSE-Abhängigkeit.

`type_history` liefert unabhängig von `period` die vier häufigsten erkannten
Pakettypen als Zeitverlauf: letzte 168 volle Stunden plus laufende Stunde.
`types` enthält `kind`, `label` und `total`; `series` enthält für jede Stunde
`time` und Zähler `type_<kind>`. RX und TX werden addiert. Gleichstände werden
nach Typnummer aufgelöst; unbekannte/nicht dekodierbare Pakete gehören nicht
zu dieser Top-4-Auswahl. `history_since` markiert den Beginn der verfügbaren
Stundensummen. Die erste erfasste und laufende Stunde können unvollständig sein.
Die Summen bleiben in `packet_hourly` unabhängig vom Rohpaketlimit erhalten.


### Routingregionen

Paketobjekte in Liste, Detailansicht und Live-Ereignissen enthalten `region`:
`status` (`known`, `unscoped`, `unknown`, `ambiguous`, `unavailable`), `names`
(Liste passender öffentlicher Regionsnamen ohne `#`) und `code` (vier Hexzeichen
oder null). Die Zuordnung bezieht sich auf den ersten Transportcode; sie ist
kein Nachweis für Senderstandort oder Chatkanal. Unbekannte private Regionen
werden nicht aufgelöst. Die bekannte öffentliche Namensliste steht in regions.py.

`GET api/stats?period=hour|day|week` enthält zusätzlich `regions`: `items` mit
`label`, `rx`, `tx`, `total`, absteigend nach Gesamtanzahl; außerdem `total`,
`history_since`, `backfill_complete`, `generated_at`. Fehlende oder unbekannte
Regionen zählen separat. Jeder RX-/TX-Vorgang zählt einmal über seine Paket-ID,
Funkwiederholungen zählen mit. Die Regionshistorie bleibt sieben Tage erhalten.
Solange `backfill_complete` false ist, wird das Rohpaketarchiv noch nachgetragen.
