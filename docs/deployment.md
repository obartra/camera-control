# Deployment, preview and rollback

## Verified integration constraints

The existing host exposes HTTPS directly from SFTPGo (container 8443 → host 443), FTPS (2121 → 21) and passive ports 50000–50009. SFTPGo management is bound to host **127.0.0.1:8080**. There is no verified existing Caddy/Nginx terminator to edit. Use **127.0.0.1:8091** for the new application.

The existing certificate covers the viewer domain and IP and has a short lifetime, renewed by its existing timer/hook. Neither its renewal path nor the FTPS container should be altered for a preview. Existing cleanup and monitoring also stay active. The paused conversational/hourly monitoring automation remains paused.

This repository contains no deploy-on-push action, automatic provisioning, SSH key, production account, domain configuration or live credentials. The following changes require the owner's production approval.

## Phase 1: loopback-only preview

1. Record the running image digest, container port mappings, service names, cert renewal configuration, current resource usage and upload freshness. Back up configuration privately. Confirm new uploads are arriving.
2. Create a dedicated `camera-control` system user, `/opt/camera-control` checkout/venv, `/etc/camera-control/app.env` and `cameras.json`, and `/var/lib/camera-control`. Protect config with 0600 and the data directory with 0700. Build/install the pinned dependencies without disturbing the FTP stack. The systemd units use `StateDirectory` and a restrictive umask.
3. Create or supply a **read-only** B2 key limited to the camera bucket and `camera/` prefix. Use `B2_ACCESS_KEY_ID` and `B2_SECRET_ACCESS_KEY` only in the private runtime environment. Do not reuse a broad photo key or the camera's FTP password. Production camera registry should include only real configured cameras and a verified timezone. Do not blindly copy the example `entry` camera.
4. For a private SSH preview, set `APP_ORIGIN=http://127.0.0.1:8091`. Bind web to loopback. Use the `camera-control user viewer` command with the environment loaded privately to set a strong separate viewer password. It prompts; never put the password on a command line or in shell history. Do not use the demo generator for production.
5. If health integration is desired, arrange an atomic **read-only copy** of the existing retention report and public certificate under `/run/camera-control/`, readable by this user. The original report is root-only; granting directory-wide access to `/etc/camera-archive` would expose secrets and is inappropriate. Give the app no certificate private key. Missing copies are visible as unconnected checks, not false healthy status. Prefer a tightly scoped copy service/timer after its source paths have been verified.
6. Install the supplied web and worker units. Start them independently; neither unit depends on, restarts, or recreates the upload container. Start the worker **without `--notify`** until alert migration is approved. A local tunnel `ssh -L 8091:127.0.0.1:8091 <existing-approved-server>` provides private access. If local 8091 is occupied choose a different local port and match APP_ORIGIN for that preview.
7. Verify real filename/timezone interpretation and sampled MP4 metadata. Viewing or downloading actual home footage is a separate explicit owner choice. Verify playback/seek in desktop browsers and actual iPhone Safari, resource headroom, and uninterrupted new FTP arrivals. Observe representative indexing load. Do not claim zero impact merely because the app is read-only: network and CPU use still compete.

Use either systemd or the optional Docker Compose alternative, not both. The Docker example binds only loopback and shares only its own data plus read-only copies/config. For Docker, override DATA_DIR to `/data` in the private environment. There is no dependency on the FTP Compose project.

## Phase 2: tested alerts

Configure the phone notification subscription and independent heartbeat destination after approval. The test alert is successful only when the notification service accepts it **and the owner confirms receiving it**. Enable `worker --notify` only when ready to avoid duplicate alerts from two monitors. Plan the existing monitor handoff separately; retain the legacy retention and certificate timers. A healthy heartbeat alone does not verify an external monitor's alert route—test missed check-ins and recovery explicitly without disrupting the camera service.

## Phase 3: public website proposal

Do not attempt to place an HTTP reverse proxy on existing port 443: SFTPGo already owns it. Two approaches need an explicit reviewed cutover:

- Keep the private preview until a dedicated HTTPS endpoint/IP is approved; this may introduce new cost.
- Plan a maintenance-window HTTPS routing change on the existing IP. Capture SFTPGo configuration, preserve FTPS/TLS/passive ports and certificate renewal, move only its HTTPS endpoint to a loopback alternate port, then put a verified reverse proxy on 443. Recreating a container can briefly interrupt FTP even if only one port mapping changes. Do not call this zero downtime. Prefer an authenticated fallback hostname over assuming SFTPGo works under an arbitrary path prefix.

Before execution, prepare exact configuration based on current SFTPGo documentation, backups and rollback commands; verify that the same certificate can be safely reloaded by both services. Set the app's `APP_ORIGIN` to the public HTTPS origin so secure session cookies and strict origin checks are enabled. Forward the original Host header. The app deliberately does not trust arbitrary forwarded headers. Account for shared proxy IP in login rate limits; add a verified trusted-proxy setup only if needed. Do not expose the management interface.

## Rollback

For phase 1, stop only the new application units, close the preview tunnel and leave the upload container and existing cleanup untouched. Archive its own SQLite database/config privately for troubleshooting. No B2 objects have been changed by this app.

For public cutover, restore the captured listener/port configuration and certificate hooks in the agreed maintenance window. The precise rollback commands depend on the confirmed running deployment, so this repository does not invent a 30-second guarantee. Reconfirm trusted FTPS and actual completed uploads after any routing/container change.

There is **no retention handoff** in v1. The shared 100 GB pool remains under the tested legacy cleanup. Archival compression is disabled. Optional low-bandwidth playback derivatives are local and disposable; see the compression evaluation. Install FFmpeg and benchmark both modes before public cutover.

## Private connection parameters

The server address is an operator-supplied static IP, not a value committed to source. Use `deploy/connection.env.example` as a template outside Git and `scripts/preview-tunnel.sh` for a verified-key SSH tunnel. SSH uses an existing key, strict known-host checking, no agent forwarding and no password on the command line. The app authenticates the viewer separately with a salted password hash and revocable secure cookies over HTTPS. Camera FTP credentials are never application login parameters.

If the public hostname already resolves to the same static IP, switching the website requires changing HTTPS routing, not repointing DNS. Verify the existing DNS result before proposing a DNS edit. Binding a new server to port 80 would interfere with the existing standalone certificate renewal; the cutover must preserve or deliberately migrate that challenge path, then verify renewal and rollback.
