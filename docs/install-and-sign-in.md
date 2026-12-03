# Phone installation and Google sign-in

After this app is deployed on its intended HTTPS origin, open it in Safari on iPhone/iPad and choose Share → Add to Home Screen (Open as Web App if offered). Android/desktop browsers can offer Install app. The in-app Install action opens the browser prompt when available and otherwise shows these instructions. Launch uses a standalone window, a dedicated icon, and safe-area spacing.

Installation does not create offline video playback, background playback or push subscriptions. A service worker stores only a generic offline notice; navigations to the app use the network, falling back to that notice on failure. API responses, Google callbacks, tokens, metadata and media are never put in the service-worker cache. Public UI assets can use the normal HTTP cache with mandatory revalidation. Authenticated responses remain `no-store`.

## Google setup

Create a dedicated Google Cloud project in the owner's personal account, then configure Google Auth Platform branding/audience and a **Web application** OAuth client. This app requests only `openid email`; it does not request Gmail, Drive or camera access from Google.

Register exactly `APP_ORIGIN` + `/auth/google/callback` as the authorized redirect URI. For example, `https://cameras.example.com/auth/google/callback`. Do not add a wildcard or a different service's callback. A separate development client may use the loopback origin for development; keep production and development clients separate. No JavaScript origin is needed for this server-side flow.

Store these in `/etc/camera-control/app.env`, owned by root with mode 0600, outside the checkout:

```dotenv
AUTH_MODE=google
GOOGLE_CLIENT_ID=your-web-client.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-client-secret
GOOGLE_ALLOWED_EMAILS=owner@example.com,second@example.com
APP_ORIGIN=https://cameras.example.com
```

The systemd unit reads that file and supplies process environment variables. Never embed the actual allowlist, client ID or secret in public source, frontend bundles, reports, command arguments or screenshots. Activate only during the approved application deployment; adding environment values alone does not deploy this website or move the existing HTTPS service.

The server requires an exact, case-insensitive verified-email allowlist match. Google mode disables password login and rejects old password sessions. Removing an email from the environment and restarting the app revokes access on subsequent requests. All app routes still use revocable, hashed, expiring server sessions with HttpOnly/SameSite cookies; provider tokens are not stored. Short-lived OAuth state/nonce/PKCE transactions are kept in the private SQLite database, consumed once and bound to the initiating browser. Signature, audience, issuer and token times are validated by Google's maintained Python library. Network calls have timeouts and failures deny sign-in.

Do not treat Google's test-user list as the authorization boundary: basic identity scopes may be exempt. The application's allowlist is enforced independently on callback and every authenticated request. Avoid logging callback query strings in any reverse proxy or access log. The supplied Gunicorn unit has no access log enabled.

## Validation boundary

Automated tests cover signed-token verification, state expiry/replay/browser binding, wrong account/unverified email/nonce/authorized party, callback failures, password-session rejection and allowlist removal. A live deployment has completed the Google login flow successfully. Installing and returning from Google sign-in on a physical iPhone remain untested.

References: [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect), [Google app states](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview), [MDN installability](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable).
