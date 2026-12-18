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
