# Änderungen

## 20.12.2026

- Livekarte: SF8 und CR 4/8 unter Empfängermodell und Frequenz ergänzt.
  SF bezeichnet den Spreading Factor, CR die Coding Rate. Die Beschriftung
  ist statisch in `static/index.html`; bei anderen Funkparametern anpassen.

Prüfung: öffentlich ausgelieferte Livekarte HTTP 200 mit ergänzter Beschriftung.

## 19.12.2026

- Vollständige Debian-Installation mit Paketliste, Apache-Modulen, systemd,
  Dienstbenutzer, Credentials, Gerätesperre, HTTPS-Proxy und Logpfaden.
- Einheitliche Prüfung der HTTPS-Herkunft; begrenzte parallele API-Auswertungen
  mit Warteschlange, Laufzeitgrenze und Abbruch bei getrennten Clients.
- Streng geprüfte Geräteframes und Eingangsrate; nftables-Regeln beschränken den
  Webdienst am RAK auf den Telemetrie-Port. Der TCP-Stream bleibt unverschlüsselt.
- Stationsfilter über den gesamten Pfad, per Namen oder 1-/2-/3-Byte-ID.
- Einklappbare Legende mit getrennten Symbolen für Blitze, Standorte und Pfade.
- Automatischer Wechsel von SSE auf kurze HTTPS-Abrufe bei störenden Proxys.
- Beschleunigte Wochenauswertung mit begrenzten Pfad-/Präfixcaches.

Prüfung: 158 Python-Tests; Stationsfilter und Legende auf Desktop/Mobil;
Live-Fallback bei blockiertem, gepuffertem, langsamem und unterbrochenem SSE.
Apache-Beispiele mit den dokumentierten Modulen syntaktisch geprüft.

## Bisher

Livekarte, Heatmap, SNR-Berichte, Gruppenchat und Funkstatistik mit siebentägigem
Pakettypen-Verlauf; Collector-/Geräte-Watchdogs, Bearbeiter-Zugang, Captcha-Audit
und API-Limits. Frühere Änderungen sind über die Git-Historie nachvollziehbar.
