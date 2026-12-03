import {
  createElement,
  Play,
  Pause,
  SkipBack,
  SkipForward,
  RotateCcw,
  RotateCw,
  Columns2,
  Rows2,
  PictureInPicture2,
  Maximize,
  ChevronLeft,
  ChevronRight,
  ArrowRight,
  RefreshCw,
  LogOut,
  Activity,
  PanelsTopLeft,
  Download,
  Camera,
  Radio,
  Grid2X2,
  BookmarkPlus,
  Trash2,
  PanelLeft,
  ListVideo,
  X,
  List,
  Volume2,
  HardDrive,
} from "lucide";
const icons = {
  Play,
  Pause,
  SkipBack,
  SkipForward,
  RotateCcw,
  RotateCw,
  Columns2,
  Rows2,
  PictureInPicture2,
  Maximize,
  ChevronLeft,
  ChevronRight,
  ArrowRight,
  RefreshCw,
  LogOut,
  Activity,
  PanelsTopLeft,
  Download,
  Camera,
  Radio,
  Grid2X2,
  BookmarkPlus,
  Trash2,
  PanelLeft,
  ListVideo,
  X,
  List,
  Volume2,
};
export function setIcon(element, name, label, badge = "") {
  if (element.dataset.iconState === `${name}:${label}`) return;
  element.dataset.iconState = `${name}:${label}`;
  element.classList.add("icon-button");
  element.title = label;
  element.setAttribute("aria-label", label);
  const svg = createElement(icons[name], {
    width: 16,
    height: 16,
    "aria-hidden": "true",
    focusable: "false",
    "stroke-width": 1.8,
  });
  const text = document.createElement("span");
  text.className = "sr-only";
  text.textContent = label;
  element.replaceChildren(svg, text);
  if (badge) {
    const number = document.createElement("span");
    number.className = "icon-badge";
    number.setAttribute("aria-hidden", "true");
    number.textContent = badge;
    element.append(number);
  }
}
export function initializeIcons() {
  document.querySelector(".storage-icon").replaceChildren(
    createElement(HardDrive, { width: 13, height: 13, "aria-hidden": "true" }),
  );
  const controls = {
    "select-all": ["PanelsTopLeft", "Select all cameras (up to 12)"],
    "volume-button": ["Volume2", "Shared volume"],
    "rail-toggle": ["PanelLeft", "Toggle camera rail"],
    "views-button": ["BookmarkPlus", "Saved views"],
    "dismiss-notice": ["X", "Dismiss message"],
    "expand-lanes": ["List", "Show individual camera lanes"],
    previous: ["SkipBack", "Previous recording"],
    back: ["RotateCcw", "Back ten seconds", "10"],
    play: ["Play", "Play all cameras"],
    forward: ["RotateCw", "Forward ten seconds", "10"],
    next: ["SkipForward", "Next recording"],
    "day-back": ["ChevronLeft", "Previous day"],
    "day-next": ["ChevronRight", "Next day"],
    "go-time": ["ArrowRight", "Go to time"],
    fullscreen: ["Maximize", "Fullscreen viewer"],
    logout: ["LogOut", "Sign out"],
    refresh: ["RefreshCw", "Refresh recordings"],
    download: ["Download", "Download current clip (original file)"],
    "pan-back": ["ChevronLeft", "Earlier on timeline"],
    "pan-next": ["ChevronRight", "Later on timeline"],
    "save-preset": ["BookmarkPlus", "Save view in this browser"],
    "delete-preset": ["Trash2", "Remove selected saved view"],
    "health-button": ["Activity", "Archive health"],
  };
  for (const [id, args] of Object.entries(controls))
    setIcon(document.getElementById(id), ...args);
  for (const [layout, icon, label] of [
    ["auto", "Grid2X2", "Automatic camera grid"],
    ["side", "Columns2", "Side-by-side cameras"],
    ["stack", "Rows2", "Stack cameras vertically"],
    ["focus", "PictureInPicture2", "Focus on the selected camera"],
  ])
    setIcon(document.querySelector(`[data-layout="${layout}"]`), icon, label);
  for (const element of document.querySelectorAll(".brand-mark"))
    element.replaceChildren(
      createElement(Camera, { width: 22, height: 22, "aria-hidden": "true" }),
    );
}
