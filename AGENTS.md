# Camera Control working agreements

- This repository is public. Keep credentials, private object inventories, footage, databases, notification topics and deployment identities out of Git.
- Preserve the independent FTPS ingestion service. Repository work does not authorize production deployment or changes to cameras, routers, DNS, certificates, retention, credentials or subscriptions.
- This app is read-only against object storage. Do not add deletion/overwrite APIs as incidental refactoring. The existing shared-capacity cleanup owns retention.
- Keep demo footage visibly labeled at every screen width. Never use home footage as fixtures.
- Prefer bounded memory, streamed reads, explicit gaps and honest health states. An accepted notification does not prove phone delivery. Upload silence does not prove a hardware outage.
- Run `pytest -q` and `node --check camera_control/static/app.js` after relevant changes. Browser-check playback and synchronization when changing the player. Record any untested production/device assumptions.
- Inspect current approved deployment context before routing changes. The current integration uses a TLS reverse proxy to a loopback viewer; FTPS ingestion remains independent. Historical viewer/routing notes may be stale.
