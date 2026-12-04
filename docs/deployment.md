# Deploy Camera Control

Camera Control is designed to join an existing encrypted camera-upload service. Inventory the host before changing ports, certificates or routing; preserve camera ingestion independently of the viewer.

## Services and access

- **Upload service:** a separate non-root FTPS container, camera-specific identities and directory permissions. Keep management bound to loopback.
- **Viewer:** a non-login `camera-control` user, Gunicorn on loopback, and an HTTPS reverse proxy. Google sign-in admits only the configured email allowlist.
- **Worker:** the same app identity, indexing and health checks with bounded resources.
- **Maintenance:** a separate identity/key owns rolling cleanup. The app receives a read-only copy of its report and public TLS certificate, never the maintenance credentials or private certificate key.
- **Motion receiver:** a separate non-login user with only its own SMTP secret, TLS credentials and a small metadata spool. The worker can read that spool.

Use the systemd units under `deploy/`, or the optional Compose alternative. Python, FFmpeg and their shared libraries are required; a scratch image is not the runtime. Enforce memory/CPU/process limits, a read-only system filesystem, restricted writable data directories, no extra capabilities and regular OS updates. Use dedicated SSH keys and strict host-key checking for maintenance.

## Configure privately

1. Install pinned runtime dependencies into an isolated environment under `/opt/camera-control`.
2. Put `.env.example` values in a root-owned private environment file, outside Git. Set `APP_ORIGIN` to your HTTPS origin and load it into the web/worker units.
3. Create a camera-only B2 read key and set its endpoint, bucket and credentials. Configure each real camera's prefix and timezone in a private registry. Do not deploy the example second camera as if it existed.
4. Configure the Google web client's exact callback as `APP_ORIGIN + /auth/google/callback`. Store its secret and email allowlist only on the server.
5. Keep the web listener on `127.0.0.1:8091`; proxy the original Host header over HTTPS. Public IP access should redirect to the authenticated domain rather than expose an alternative viewer.
6. Preserve FTPS, passive ports, and the existing certificate-renewal path. Validate renewal hooks for each certificate consumer.
7. Start the viewer and worker. Verify authentication, anonymous rejection, file metadata, bounded playback, and a newly completed real camera upload. Do not confuse a running process with successful ingestion.
8. Enable [storage and notifications](operations.md) with an explicit notification handoff; avoid two senders reporting the same failure.

Never run the demo generator against production. All server addresses, accounts, credentials and notification destinations are operator-supplied values, not repository defaults.

## Updating and rollback

Back up changed application/configuration files privately and record the working service settings. Install the candidate package, restart only the affected app services, and verify health, authentication and subsequent uploads. Restore the prior files/package if validation fails. Keep FTP collection, existing recording objects and the camera/router configuration independent from an app release.

Database migrations must be additive or come with a tested reverse plan. Don't replace a data directory to resolve a deployment problem. The website can be rolled back without deleting cloud footage.

## Verification boundaries

The supplied tests use generated footage. Deployment-specific checks should confirm cold startup, seek/transition latency, CPU/memory, mobile Safari/PWA behavior, notification receipt, and certificate renewal. Twelve-camera support is not a promise that twelve original-resolution feeds fit every VPS or phone.

GitHub verification does not deploy the application automatically. The independent monitor runs separately from deployment and uses only its restricted liveness credential.
