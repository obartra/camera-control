import "@awesome.me/webawesome/dist/styles/themes/default.css";
import "@awesome.me/webawesome/dist/components/button/button.js";
import "@awesome.me/webawesome/dist/components/button-group/button-group.js";
import "@awesome.me/webawesome/dist/components/dialog/dialog.js";
// The only system icon used by these components is the dialog close control.
// Serve it from this origin so the library does not fetch a data URL under CSP.
import { registerIconLibrary } from "@awesome.me/webawesome/dist/components/icon/library.js";
registerIconLibrary("system", {
  resolver: (name) => (name === "xmark" ? "/assets/close.svg" : ""),
});
