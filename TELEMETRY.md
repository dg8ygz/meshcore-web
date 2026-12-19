# Telemetriestream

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


Der Collector übernimmt nur bekannte Felder. Grenzen und Gerätezugriff:
[ADMIN.md](ADMIN.md#eingabegrenzen-und-protokolle).
