# DODENA SOMA

Personal Health & Fitness Assistant for Home Assistant. Alpha **0.1.2**, database schema 2. Independent native sidebar application, inspired by DODENA Home Inventory. Garmin Connect, YAZIO and Tanita RD-545 can provide data; the existing fitness integration is not modified.

## Installation (DE)

1. MariaDB und HA-Konfiguration sichern. In der MariaDB-App **zusätzlich** zu den vorhandenen Datenbanken eine Datenbank `dodena_soma`, einen eigenen Benutzer (z. B. `dodena_soma`) und die entsprechenden Rechte ausschließlich auf dieser Datenbank anlegen. Den Recorder und Home Inventory nicht umkonfigurieren. Wie bei HI wird ein vorhandener MySQLdb- oder PyMySQL-Treiber sowie SQLAlchemy aus der HA-Umgebung verwendet. MariaDB wird vorausgesetzt.
2. HACS: benutzerdefiniertes Repository `https://github.com/grchb-82/dodena_soma`, Kategorie Integration, nach Veröffentlichung hinzufügen. Alternativ `custom_components/dodena_soma` nach `/config/custom_components/` kopieren. Vorgesehene Mindestversion: Home Assistant 2026.11.
3. HA neu starten. Einstellungen → Geräte & Dienste → Integration hinzufügen → DODENA SOMA. Standardhost `core-mariadb`, Port 3306, Benutzer und Passwort eintragen. Das Config-Flow-Probe verändert keine Daten. Das Schema wird anschließend in der eigenen Datenbank initialisiert.
4. Seitenleisteneintrag **SOMA** als Administrator öffnen. Unter Einstellungen → Benutzerprofile zuerst das Bestandsprofil einem HA-Benutzer zuordnen und ggf. weitere Profile anlegen. Anschließend Datenquellen pro Profil prüfen und ggf. Entitäten umstellen. Garmin-/YAZIO-Integrationen sind separat installiert und werden nicht automatisch eingerichtet. Bei mehreren Garmin-Konten für jedes Profil das zugehörige Aktivitätskonto explizit wählen und die skalaren Sensorquellen prüfen.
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

Nicht als vollständigen Ersatz der App-Konfiguration einfügen. Wie HI akzeptiert SOMA nur dedizierte, direkt auf die eigene Datenbank begrenzte Rechte; globale Rechte, fremde Tabellen, Trigger und unerwartete Schemata werden abgelehnt. Nach unterbrochener Initialisierung keine fremden oder unvollständigen Tabellen automatisch löschen. Backup prüfen. Das Datenbankpasswort ist in der HA-Konfiguration gespeichert; die profilbezogenen Webhook-Token stehen in MariaDB. Beide Backups entsprechend schützen.

## Features

- Übersicht, Körperanalyse, Fitness, Sport, Schlaf, Food, Einstellungen; responsive Custom-Panel-Oberfläche mit HA-Themes.
- Modellvorlagen aus Fitness-Package V5.6: Recovery V3, Garmin-Kalibrierung V4, Körpermodell V5.2, persönliche Body Battery 5–100, Tagesextrema, Kurz-/Langzeitreferenzen und statistische Zusammenhänge.
- Schlafziel, Gewichte, Referenzfenster, Feedback und persönliche Profildaten sind konfigurierbar. Das historische 6-h-Ziel und 8-h-Vergleichsziel sind Modellparameter, keine medizinischen Empfehlungen. Das unabhängige Sleep-Score-Modell wird erst nach bestandener Validierung eingesetzt. Der Mindestwert der Body Battery bleibt 5.
- Referenzwerte der vorhandenen männlichen RD-545-Konfiguration und Lee-Schätzung nur nach expliziter Wahl dieses Referenzmodells. Kein erfundenes Geburtsdatum oder Ersatzalter. Weitere Referenzgruppen müssen ergänzt und fachlich geprüft werden.
- Garmin-Aktivitätsdetails für Gehen, Laufen, Yoga, Kraftsport und geplante Trainings (soweit die Quellen sie bereitstellen). YAZIO-Fortschritt und native Verlaufsdiagramme.
- Eigene MariaDB-Ablage: Schlaf-/Tagesarchive, Tanita-Eingänge, Tagesmodellstände, Zeitreihen, Einstellungen und Uploadstatus. Keine automatische Löschung. Lernfenster bleiben begrenzt. Modellhistorie ist der letzte Stand je Tag; Zeitreihen werden alle fünf Minuten auf Änderungen geprüft; unveränderte Werte werden nicht erneut gespeichert. Tageszähler und YAZIO erhalten zusätzlich Tagesstützpunkte. Die Diagramme verwenden Zeitstempel, Stufenverläufe und Datenlücken; lange Fenster werden auf Tageswerte reduziert. Fehlende Werte werden als Lücken dargestellt. Änderungen zwischen zwei Abfragen können unbemerkt bleiben.
- Profilbezogene, authentifizierte WebSocket-API und Sidebar mit getrennten Einstellungen, Quellen, Modellzuständen, Archiven, Exporten und Upload-Aufträgen. Öffentliche native SOMA-Sensoren bleiben zum Schutz persönlicher Daten nicht verfügbar.

## Tanita

Als Administrator unter Einstellungen → Tanita steht der profilbezogene lokale, geheimnisgeschützte POST-Endpunkt `/api/webhook/<token>`. Ersetzt den ungeschützten separaten Python-Webserver; kein Garmin-Passwort nötig. Client auf die neue URL umstellen, HTTPS verwenden, Token vertraulich behandeln. Beispiel mit fiktiven Daten:

```json
{"Date":"2026-01-01T08:00:00+01:00","Weight":75.0,"BodyFat":20.0,"BodyWater":56.0,"BoneMass":3.0,"MuscleMass":57.0,"BMI":23.1,"VisceralFat":7,"MetabolicAge":35,"PhysiqueRating":5,"BasalMetabolism":1700}
```

Gewicht und Datum mit Zeitzone sind Pflicht. Identische Eingänge werden nicht doppelt gespeichert, widersprüchliche Messungen mit demselben Zeitstempel abgewiesen. Alternativ native HA-Aktion `dodena_soma.ingest_tanita` mit `measurement`-Objekt. Bei mehreren Profilen ist zusätzlich die in den Profileinstellungen angezeigte `profile_id` zwingend erforderlich; eine nicht zugeordnete Messung wird abgewiesen. Garmin- und YAZIO-Übertragung können je Ziel nach Wahl des Kontos separat automatisiert oder manuell ausgelöst werden. Ein eingebauter Upload-Auftrag bleibt über Neustarts erhalten. Zugeordnete Tanita-Helfer werden als Live-Quelle genutzt, solange noch keine neue lokale Messung vorliegt. Die tatsächliche `script.waage_sync`-Implementierung liegt außerhalb von SOMA.

### Automatische Synchronisierung

1. Unter Einstellungen → Tanita die Zielentitäten/Konten auswählen und speichern. Garmin benötigt die Gewichts-Entität des vorgesehenen Kontos. Mehrkontenversand ist nur mit erkannter kompatibler stabiler Garmin-Connect-Integration 3.0.x ab 3.0.3 freigegeben; Zielrouting vor dem Einsatz überprüfen. Bei unbekannter Version oder anderer Versionsreihe bleiben Mehrkonten-Uploads gesperrt. YAZIO benötigt eine konkrete Konto-Auswahl; Mehrkonten-Uploads sind bis zur Überprüfung der Anbieterschnittstelle gesperrt.
2. Unter Synchronisierung die gewünschten Ziele separat aktivieren. Neue Profile haben beide Automatiken zunächst ausgeschaltet. Nur neu eingehende Tanita-Originalmessungen (Webhook, native HA-Aktion oder manuelle Eingabe) erzeugen automatische Aufträge; bestehende Historie wird nicht nachträglich gesendet. Ein ausgeschaltetes Ziel pausiert seine vorhandenen automatischen Aufträge.
3. Der Versand erfolgt beim periodischen Lauf (alle fünf Minuten) über die vorhandenen Home-Assistant-Aktionen, mit dem ursprünglichen Messzeitpunkt. Garmin erhält die unterstützten Körperwerte, YAZIO das Gewicht. Die Aktionen der installierten Anbieter müssen kompatibel sein.
4. Fehlende Zielverfügbarkeit oder eine fehlende Aktion vor dem Versand führen zu begrenzten Wiederholungen mit Wartezeiten von 5 bis 60 Minuten. Unklare Ausgänge nach einem Versandversuch und durch Neustart unterbrochene Aufträge werden nicht automatisch erneut gesendet. „HA-Aktion abgeschlossen“ bedeutet, dass die HA-Aktion zurückgekehrt ist, nicht garantiert, dass der Cloud-Datensatz vorhanden ist.
5. In der Auftragsliste unklare Übertragungen nach Prüfung des Zielsystems bestätigen, ausdrücklich erneut versuchen oder abbrechen. Ein Kontowechsel darf keinen bestehenden Auftrag automatisch an ein anderes Konto leiten.

Nach der Umstellung des Waagen-Clients eine echte Messung in SOMA und in den gewünschten Zielsystemen verifizieren. Den bisherigen Python-Server erst danach außer Betrieb nehmen; keine parallelen Upload-Wege für dieselbe Messung betreiben.

## Mehrbenutzerbetrieb

- Administratoren öffnen SOMA → Einstellungen → Benutzerprofile. Das Bestandsprofil kann umbenannt und einem tatsächlichen HA-Benutzer zugeordnet werden. Vor der ersten Zuordnung prüfen, ob alle darin enthaltenen historischen Daten der ausgewählten Person gehören.
- Weitere Profile anlegen und je Profil einen aktiven HA-Benutzer auswählen. Jeder Nicht-Administrator kann genau sein zugeordnetes Profil öffnen, seine persönlichen Modellparameter pflegen, eigene Messungen eingeben, exportieren und freigegebene Zielübertragungen auslösen. Administratoren können alle Profile auswählen und verwalten. Nicht zugeordnete Benutzer erhalten keine SOMA-Daten.
- Pro Profil werden die Datenquellen und Zielkonten vom Administrator ausdrücklich eingerichtet. Neue Profile übernehmen keine Sensorzuordnung oder Kontoeinstellung des Bestandsprofils. Eine Datenquelle bzw. ein erkennbares Garmin-, YAZIO- oder Withings-Anbieterkonto kann nur einem Profil zugeordnet werden. Pro Anbieter wird ein Konto je Profil verwendet. Leere Zuordnungen sind zulässig; widersprüchliche Zuordnungen blockieren neue Sammlung und Versand, bis sie berichtigt worden sind. Bei indirekten Template-Sensoren oder Scripts ist der Administrator für die korrekte Zuordnung verantwortlich.
- Die Tanita-Webhook-URL ist für jedes Profil separat; der Absender muss die passende URL benutzen. Bei einer Benutzerablösung oder einem Zugriffs­entzug wird das bestehende Token rotiert. Der erste Benutzer des Bestandsprofils kann dessen bisherige URL weiterverwenden. Bei mehreren Profilen müssen Automationen mit `dodena_soma.ingest_tanita` eine explizite `profile_id` übergeben. So werden nicht zugeordnete Messungen nicht geraten oder nach Gewicht einer Person zugeschlagen.
- Der Entzug einer HA-Benutzerzuordnung sperrt den Zugriff dieses Benutzers, löscht aber keine Daten. Das Profil bleibt für Administratoren verfügbar; bei Bedarf Automatiken deaktivieren und Quellen entfernen. Zuordnen eines anderen Benutzers gibt diesem Zugriff auf die gesamte Historie.
- Das Fitness-V5.6-Altdatenarchiv wird ausschließlich ins Bestandsprofil importiert. Die Datenbankbereinigung ist ebenfalls für das Bestandsprofil vorgesehen.
- Der SOMA-Zugriffsschutz gilt nur innerhalb der Integration. Home-Assistant-Administratoren, MariaDB-Zugänge und externe Quellintegrationen haben eigene Berechtigungen. Quellsensoren, bisherige Recorder-Daten oder selbst angelegte Automationen können Informationen außerhalb von SOMA sichtbar machen. Frühere öffentliche SOMA-Sensoren werden nicht mehr mit Gesundheitsdaten aktualisiert.

## Upgrade von 0.1.1

1. Vollständigen MariaDB-Dump und HA-Backup erstellen. Die Migration ändert die zusammengesetzten Primärschlüssel in drei bestehenden SOMA-Tabellen und ergänzt `soma_profiles`. Sie benötigt die üblichen dedizierten ALTER-/CREATE-/INDEX-Rechte und kann bei großen Tabellen dauern.
2. Patch auf den Stand 0.1.1 anwenden, veröffentlichen, aktualisieren und Home Assistant neu starten. Alle bestehenden Daten erhalten automatisch die Profil-ID `legacy`; die alte Profilzuordnung bleibt zunächst ausschließlich Administratoren zugänglich. Die bisherige Tanita-Webhook-URL wird übernommen. Eine begonnene v1→v2-Migration kann beim nächsten Start fortgesetzt werden; bei unerwarteten Tabellen oder Schlüsseln wird der Start verweigert. Bei einem Fehler keine Tabellen manuell löschen, sondern Backup und HA-Log prüfen.
3. Das Bestandsprofil dem korrekten Besitzer zuweisen und Quellen/Zielkonten prüfen. Weitere HA-Benutzer nur mit separaten Profilen und eigenen Datenquellen ausstatten.
4. Bestehende Automationen mit der nativen SOMA-Ingest-Aktion bei mehreren Profilen auf explizite Profil-IDs umstellen. Öffentliche native SOMA-Sensoren sind aus Datenschutzgründen nicht mehr verfügbar.
5. Ein Rückwechsel auf 0.1.1 erfordert die Wiederherstellung des Schema-1-Backups. Kein automatischer Downgrade.

## Hinweise zur Datenbankbereinigung

- Unter Einstellungen → Datenbankbereinigung eine Vorschau für alte Polling-Datensätze berechnen. Erst nach geprüfter Sicherung bestätigen. Pro Durchlauf werden höchstens 5.000 redundante Punkte bereinigt, ggf. erneut Vorschau und Bereinigung ausführen. Die Bereinigung beschränkt sich auf vor dem Upgrade erfasste, gleichwertige Fünf-Minuten-Punkte mit identischen Nachbarn innerhalb eines Kalendertags. Randpunkte, Tagesgrenzen, Änderungen und gespeicherte Originalmessungen bleiben erhalten. Bei alten gleichwertigen Helferwerten ohne Originalmessung ist nicht rückwirkend erkennbar, ob tatsächlich erneut gemessen wurde.
- Es findet keine automatische Löschung statt. Der belegte Speicherplatz der MariaDB-Dateien muss durch Löschungen nicht sofort kleiner werden.
- Zielkonten prüfen und die gewünschte Synchronisierung ausdrücklich aktivieren. Die Anzeige älterer Verlaufsdaten wird als beobachteter Zustandsverlauf interpretiert; frühere, nicht erfasste Lücken lassen sich nicht rekonstruieren.

## Storage / backups

Schema 2: `soma_schema`, `soma_profiles`, `soma_settings`, `soma_records`, `soma_samples`. Alle persönlichen Einstellungen, Archiv- und Zeitreihenschlüssel enthalten die Profil-ID; parametrisierte Abfragen, InnoDB. Die Archiv-Exporte in der UI enthalten maximal die letzten 1.000 Einträge je Typ. Für vollständige Sicherung und Wiederherstellung MariaDB-Dump und HA-Backup verwenden. Ein späterer Schemawechsel benötigt eine eigene Migration. Keine automatischen Lösch- oder Downgradeoperationen.

## Alpha scope

German panel; German/English config-flow translations. The bundled original Jinja model expressions are executed by a restricted local state adapter, rather than a full Python formula rewrite. No arbitrary user templates. The panel is not Lovelace and does not require ApexCharts/Mushroom. It presents the reference dashboard features, but chart styling and Markdown formatting are not pixel-identical. Direct historical Garmin, Tanita, YAZIO and Withings retrieval (CSV only where direct retrieval is unavailable), long-term history migration, additional profile reference groups, remote delivery verification, full activity history and advanced training planning are future work. The current model is a wellness estimate, not medical diagnosis. Source integrations and their API availability can change.

## Sources

- [DODENA Home Inventory](https://github.com/grchb-82/dodena_home_inventory) — design, database and native-panel architecture reference.
- [Garmin Connect integration](https://github.com/cyberjunky/home-assistant-garmin_connect) — input entities and body-composition action.
- [HA-YAZIO](https://github.com/Pare51984/ha-yazio) — input entities and weight action.
- User-provided Fitness V5.6 package and dashboard — existing models and display contract.
- [Lee et al. (2000)](https://pubmed.ncbi.nlm.nih.gov/10966902/) — original skeletal-muscle estimation reference.

License: MIT for the application source. Third-party projects retain their own licenses. Product names and trademarks are not licensed by this repository.
