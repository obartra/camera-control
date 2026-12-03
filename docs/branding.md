# Camera Control identity

The approved identity is the mint aperture and home lens. Full name: **Camera
Control**. Short installed-app label: **Cameras**. Tagline: **Your home, in view.**
The opaque graphite master has no pre-rounded corners; the operating system applies
its own icon mask. The symbol fits within the web maskable icon's central 80% circle.

The deployed set includes 16/32/48px favicons, a multi-resolution ICO, Apple touch
icons at 120/152/167/180px, 192/512px install icons, a separate 512px maskable icon,
Windows tile assets and a 1200×630 sharing image. Root favicon and Apple-touch
fallback paths work for clients that do not parse the page's explicit links.

Page title, app manifest, application-name, Apple title, Open Graph and Twitter
metadata use the same identity. Canonical and sharing URLs derive from APP_ORIGIN;
no deployment domain belongs in source control. Preview images are generic branding
and contain no recordings. Robots directives request no indexing; authentication,
not robots directives, protects the archive. Public previews depend on each client's
crawler and caching policy, so a sharing image is not guaranteed in every app.

Regenerate deterministic size/format exports with ImageMagick 7:

```sh
python3 scripts/export-branding.py
python3 scripts/export-branding.py /absolute/path/to/brand-kit
```

The optional kit also contains an iPhone/iPad AppIcon asset catalog, Android legacy
launcher densities and store icon, a Windows ICO, and a macOS iconset (plus ICNS when
Apple's iconutil is available). These are assets for future native wrappers, not
native apps or app-store submissions. The live product remains an installable web
app. Source masters and built-in image-generation prompts are in `ui/branding/`.

Installed icons are cached by browsers/operating systems. Refresh the site; an older
home-screen installation may need removal and re-addition to pick up a new icon.
Physical iPhone/Android installation is not verified by desktop browser emulation.

References: [manifest icons](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Manifest/Reference/icons),
[maskable safe area](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/How_to/Define_app_icons).
