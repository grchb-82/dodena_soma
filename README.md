# DODENA SOMA

Personal Health & Fitness Assistant for Home Assistant. Initial alpha **0.1.0**, database schema 1. Independent native sidebar application, inspired by DODENA Home Inventory. Garmin Connect, YAZIO and Tanita RD-545 can provide data; the existing fitness integration is not modified.

## Installation (DE)

1. MariaDB und HA-Konfiguration sichern. In der MariaDB-App **zusätzlich** zu den vorhandenen Datenbanken eine Datenbank `dodena_soma`, einen eigenen Benutzer (z. B. `dodena_soma`) und die entsprechenden Rechte ausschließlich auf dieser Datenbank anlegen. Den Recorder und Home Inventory nicht umkonfigurieren. Wie bei HI wird ein vorhandener MySQLdb- oder PyMySQL-Treiber sowie SQLAlchemy aus der HA-Umgebung verwendet. MariaDB wird vorausgesetzt.
2. HACS: benutzerdefiniertes Repository `https://github.com/grchb-82/dodena_soma`, Kategorie Integration, nach Veröffentlichung hinzufügen. Alternativ `custom_components/dodena_soma` nach `/config/custom_components/` kopieren. Vorgesehene Mindestversion: Home Assistant 2026.11.
3. HA neu starten. Einstellungen → Geräte & Dienste → Integration hinzufügen → DODENA SOMA. Standardhost `core-mariadb`, Port 3306, Benutzer und Passwort eintragen. Das Config-Flow-Probe verändert keine Daten. Das Schema wird anschließend in der eigenen Datenbank initialisiert.
4. Seitenleisteneintrag **SOMA** als Administrator öffnen. Unter Einstellungen Datenquellen prüfen und ggf. Entitäten umstellen. Garmin-/YAZIO-Integrationen sind separat installiert und werden nicht automatisch eingerichtet. Bei mehreren Garmin-Konten das Aktivitätskonto explizit wählen und die skalaren Sensorquellen prüfen.
5. Falls Fitness V5.6 noch aktiv ist: unter Einstellungen → Fitness V5.6 übernehmen. Vorhandene Schlaf- und Tagesarchive sowie Helfer-Einstellungen werden übernommen; vorhandene SOMA-Archivzeilen bleiben erhalten. Geburtsdatum, Größe und Referenzmodell prüfen. Erst nach Vergleich der Ergebnisse alte Fitness-Packages deaktivieren. Externe Tanita-Helfer und Waagen-Skript können weiter als Quellen dienen. Historische Recorder-Daten außerhalb der importierten Archive werden noch nicht rückwirkend importiert.

### MariaDB-App (Beispiel, bestehende Einträge ergänzen)

```yaml
databases:
  - dodena_soma
logins:
  - username: dodena_soma
    password: <eigenes-sicheres-passwort>
rights:
  - username: dodena_soma
    database: dodena_soma
```

Nicht als vollständigen Ersatz der App-Konfiguration einfügen. Wie HI akzeptiert SOMA nur dedizierte, direkt auf die eigene Datenbank begrenzte Rechte; globale Rechte, fremde Tabellen, Trigger und unerwartete Schemata werden abgelehnt. Nach unterbrochener Initialisierung keine fremden oder unvollständigen Tabellen automatisch löschen. Backup prüfen. Passwort und Webhook-Token werden in der HA-Konfiguration gespeichert; Backups entsprechend schützen.

## Features

- Übersicht, Körperanalyse, Fitness, Sport, Schlaf, Food, Einstellungen; responsive Custom-Panel-Oberfläche mit HA-Themes.
- Modellvorlagen aus Fitness-Package V5.6: Recovery V3, Garmin-Kalibrierung V4, Körpermodell V5.2, persönliche Body Battery 5–100, Tagesextrema, Kurz-/Langzeitreferenzen und statistische Zusammenhänge.
- Schlafziel, Gewichte, Referenzfenster, Feedback und persönliche Profildaten sind konfigurierbar. Das historische 6-h-Ziel und 8-h-Vergleichsziel sind Modellparameter, keine medizinischen Empfehlungen. Das unabhängige Sleep-Score-Modell wird erst nach bestandener Validierung eingesetzt. Der Mindestwert der Body Battery bleibt 5.
- Referenzwerte der vorhandenen männlichen RD-545-Konfiguration und Lee-Schätzung nur nach expliziter Wahl dieses Referenzmodells. Kein erfundenes Geburtsdatum oder Ersatzalter. Weitere Referenzgruppen müssen ergänzt und fachlich geprüft werden.
- Garmin-Aktivitätsdetails für Gehen, Laufen, Yoga, Kraftsport und geplante Trainings (soweit die Quellen sie bereitstellen). YAZIO-Fortschritt und native Verlaufsdiagramme.
- Eigene MariaDB-Ablage: Schlaf-/Tagesarchive, Tanita-Eingänge, Tagesmodellstände, Zeitreihen, Einstellungen und Uploadstatus. Keine automatische Löschung. Lernfenster bleiben begrenzt. Modellhistorie ist der letzte Stand je Tag; Zeitreihen werden in Fünf-Minuten-Intervallen gespeichert. Diagramme für lange Fenster werden auf Tageswerte reduziert. Fehlende Daten werden nicht als Null gespeichert.
- Admin-geschützte WebSocket-API und Sidebar. Native abgeleitete HA-Sensoren sind standardmäßig deaktiviert; in SOMA die Veröffentlichung erlauben und die gewünschten Entitäten im HA-Entitätsregister aktivieren. Dann gelten die HA-Entitätsberechtigungen und Recorder-Aufbewahrung, nicht die SOMA-Admin-Grenze.

## Tanita

Unter Einstellungen → Tanita steht der lokale, geheimnisgeschützte POST-Endpunkt `/api/webhook/<token>`. Ersetzt den ungeschützten separaten Python-Webserver; kein Garmin-Passwort nötig. Client auf die neue URL umstellen, HTTPS verwenden, Token vertraulich behandeln. Beispiel mit fiktiven Daten:

```json
{"Date":"2026-01-01T08:00:00+01:00","Weight":75.0,"BodyFat":20.0,"BodyWater":56.0,"BoneMass":3.0,"MuscleMass":57.0,"BMI":23.1,"VisceralFat":7,"MetabolicAge":35,"PhysiqueRating":5,"BasalMetabolism":1700}
```

Gewicht und Datum mit Zeitzone sind Pflicht. Identische Eingänge werden nicht doppelt gespeichert, widersprüchliche Messungen mit demselben Zeitstempel abgewiesen. Alternativ native HA-Aktion `dodena_soma.ingest_tanita` mit `measurement`-Objekt. Garmin- und YAZIO-Übertragung sind ausschließlich nach Wahl des Zielkontos und manueller Bestätigung verfügbar. Fehlgeschlagene oder unklare Übertragungen werden nicht automatisch wiederholt; Zielsystem prüfen. Alte Tanita-Helfer werden als Live-Quelle genutzt, solange noch keine neue lokale Messung vorliegt. Die tatsächliche `script.waage_sync`-Implementierung liegt außerhalb von SOMA.

## Storage / backups

Schema 1: `soma_schema`, `soma_settings`, `soma_records`, `soma_samples`. Datums-/Zeitstempel-Schlüssel, parametrisierte Abfragen, InnoDB. Die Archiv-Exporte in der UI enthalten maximal die letzten 1.000 Einträge je Typ. Für vollständige Sicherung und Wiederherstellung MariaDB-Dump und HA-Backup verwenden. Ein späterer Schemawechsel benötigt eine eigene Migration. Keine automatischen Lösch- oder Downgradeoperationen.

## Alpha scope

German panel; German/English config-flow translations. The bundled original Jinja model expressions are executed by a restricted local state adapter, rather than a full Python formula rewrite. No arbitrary user templates. The panel is not Lovelace and does not require ApexCharts/Mushroom. It presents the reference dashboard features, but chart styling and Markdown formatting are not pixel-identical. Dedicated long-term history migration from Recorder, additional profile reference groups, automated retry/reconciliation of external uploads, full activity history and advanced training planning are future work. The current model is a wellness estimate, not medical diagnosis. Source integrations and their API availability can change.

## Sources

- [DODENA Home Inventory](https://github.com/grchb-82/dodena_home_inventory) — design, database and native-panel architecture reference.
- [Garmin Connect integration](https://github.com/cyberjunky/home-assistant-garmin_connect) — input entities and body-composition action.
- [HA-YAZIO](https://github.com/Pare51984/ha-yazio) — input entities and weight action.
- User-provided Fitness V5.6 package and dashboard — existing models and display contract.
- [Lee et al. (2000)](https://pubmed.ncbi.nlm.nih.gov/10966902/) — original skeletal-muscle estimation reference.

License: MIT for the application source. Third-party projects retain their own licenses. Product names and trademarks are not licensed by this repository.
