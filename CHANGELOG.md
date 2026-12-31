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

---

# DODENA SOMA v0.1.1 — Reliable setup, sparse history and Tanita synchronization

## Fixes

- Bundle model formulas with the JSON resources and validate required assets before setup.
- Move model loading and runtime imports off the Home Assistant event loop.
- Store changed metric values instead of repeating identical polling snapshots; retain daily counter observations and represent unavailable states as gaps.
- Render sparse history with timestamp-based charts, state transitions and time-weighted daily averages.

## Features

- Add preview and explicit confirmation for bounded cleanup of redundant legacy polling records.
- Add independent, opt-in automatic Tanita delivery to Garmin Connect and YAZIO, preserving original measurement timestamps.
- Persist delivery jobs, account identity and upload status in MariaDB.
- Retry known pre-dispatch failures with bounded backoff; require manual reconciliation of uncertain deliveries.

## Upgrade

Back up MariaDB and Home Assistant before updating. Restart Home Assistant, then review the cleanup preview and synchronization settings. Verify the destination services and an actual measurement before retiring any existing upload script. Automatic delivery must be enabled separately for each destination.

---

# DODENA SOMA v0.1.0 — Initial alpha

- Introduce an independent Home Assistant sidebar application with a responsive DODENA interface.
- Add dedicated MariaDB storage with scoped database credentials and schema protection.
- Integrate the existing Fitness V5.6 recovery, sleep calibration, body composition and personal Body Battery models.
- Provide personal profiles, configurable targets, source mappings, learning references, feedback, and sleep/day archive import.
- Add Garmin activity summaries, scheduled training display, and YAZIO calorie, macronutrient and hydration progress.
- Add native Tanita ingestion with timestamp-based duplicate protection and explicit Garmin/YAZIO synchronization.
- Provide optional Home Assistant sensors, archive export and native ingestion action.
