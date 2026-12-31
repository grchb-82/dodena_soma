# DODENA SOMA v0.1.2 — Multi-user profiles

## Fixes

- Distinguish loading, unavailable and conflicting data sources.
- Revalidate delivery routing immediately before dispatch.
- Avoid blocking the profile coordinator while starting an external scale script.

## Features

- Add Home Assistant user-linked profiles with administrator-managed ownership, profile switching and separate personal model settings.
- Migrate MariaDB to profile-scoped keys for settings, archives, samples and delivery jobs.
- Isolate source assignments, provider accounts, Tanita webhooks, uploads, exports and legacy cleanup per profile.
- Support Garmin account-specific uploads on the compatible 3.0.x series starting with 3.0.3.
- Require explicit profile selection for native measurement ingestion in multi-profile installations.
- Protect health data by enforcing profile authorization server-side and disabling public derived SOMA sensor values.

## Upgrade

Back up MariaDB and Home Assistant before updating. Restart Home Assistant to migrate the database to schema 2. Assign the existing profile to its intended owner, then configure each additional profile's own sources and targets. Update Tanita automations to use the correct profile-specific webhook or explicit profile ID. Review provider compatibility before enabling delivery; YAZIO multi-account uploads remain blocked pending verification. Downgrade requires restoration of the schema-1 backup.
