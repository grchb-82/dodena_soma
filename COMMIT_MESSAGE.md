# Commit title

fix: harden SOMA setup, storage and Tanita synchronization

## Commit note

- Bundle and validate model resources outside the event loop.
- Record changed values, preserve daily observations and render sparse history.
- Provide preview-based cleanup of redundant legacy polling records.
- Add independent Garmin and YAZIO delivery queues with original timestamps.
- Persist delivery state, bound pre-dispatch retries and support manual reconciliation.
