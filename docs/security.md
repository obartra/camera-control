# Security model

The app holds sensitive home footage metadata and must be private even if this source repository is public.

- No anonymous metadata, streaming or download endpoints. Static login assets alone are public.
- Passwords use Werkzeug scrypt. The CLI prompts privately and invalidates prior sessions for the changed account.
- Session tokens contain 256 bits of randomness; only SHA-256 token hashes are stored in SQLite. Cookies are HttpOnly, SameSite=Strict, and Secure for HTTPS origins. Sessions expire after 24 hours by default. No password-reset email or default production account exists.
- Login has a persistent 10-attempt/address and 100-attempt/global 15-minute limit. Failed logins do not reveal whether a username exists. Behind a proxy the shared origin address is intentionally rate limited until a trusted-proxy configuration is reviewed.
- Every mutating request, including login, requires the configured Origin; Host must match. No wildcard CORS. Deployment must preserve Host.
- The frontend uses textContent for camera names and server messages. Content Security Policy limits scripts/assets/connection/media to this origin and disallows framing. No external analytics, CDN assets, fonts or trackers.
- B2 SDK exception strings and secret URLs are not returned or logged. Store access supports list/head/read only. B2 credentials must also be restricted at the provider, giving defense beyond code-level prefix validation.
- Bucket names must use the camera namespace. Camera IDs map to exact `camera/<id>/` prefixes; unknown prefixes, traversal and local symlink escape are rejected.
- Public certificate inspection requires only a readable certificate copy; the app never needs its private key, root SSH key, SFTPGo management credentials or photo backup keys.
- Backend streaming checks revocation while reading; bytes already delivered or buffered in the browser cannot be revoked. HTTP responses are no-store, but downloads are intentionally saved by the user.
- Deployment templates run as an unprivileged account, restrict filesystem writes, and cap memory/CPU. These controls need verification on the target host before public exposure.

The notification URL can itself be a bearer secret. Keep it in the private environment; do not share it in logs, screenshots or this repository. Web notification success means service acceptance only. Topics and actual subscriber authentication should be reviewed before enabling.

Supply-chain dependencies are pinned in requirements.lock. CI installs these pins and runs checks against Python 3.12 and 3.13. Review updates deliberately; a lockfile is not proof that dependencies are vulnerability-free.

## Google sign-in

Google mode is an explicit server environment setting. It rejects password authentication and password-issued sessions. The callback validates a single-use browser-bound state, PKCE, a nonce, Google's token signature/issuer/audience/times, a verified email and the exact server allowlist. Allowed email membership is rechecked on every authenticated request. Provider tokens are discarded after verification. OAuth transactions expire after ten minutes and are capped at 100 pending entries. The database and environment file remain private. See [setup](install-and-sign-in.md).

Only generic public UI assets use revalidated HTTP caching; APIs and media remain no-store. The service worker caches one generic offline document and never intercepts API or OAuth callback requests.
