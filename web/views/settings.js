/* Settings: one row per choice, its explanation beside it. A result is shown under the control that was used. */

import { announce, h, keyed } from "../dom.js";
import { api } from "../net.js";
import { button, field, pageHead, section, segments, toast } from "../ui.js";

const SHORTCUTS = [
  ["Search", "Ctrl", "K"], ["Show or hide the sidebar", "Ctrl", "\\"], ["New conversation", "Ctrl", "Shift", "O"],
  ["Stop the reply", "Esc"],
];
const PHRASE = "delete everything";

export function settingsView({ state, dispatch, refresh, onDeleted, theme, exportData, sideWidth, setSideWidth }) {
  const saved = h("p", { class: "small setting-saved" });
  async function save(change, message, control) {
    saved.textContent = "";
    control.after(saved);
    try {
      const settings = await api("/api/settings", { method: "POST", body: change });
      dispatch({ type: "workspace.updated", settings });
      saved.classList.remove("error");
      saved.textContent = message;
      announce(message);
    } catch (error) {
      saved.classList.add("error");
      saved.textContent = `Not saved. ${error.message}`;
      announce(saved.textContent);
      dispatch({ type: "redraw" });
    }
  }

  const look = segments("Theme", { light: "Light", dark: "Dark", system: "System" }, (id) => { theme.set(id); look.set(id); });

  const WIDTHS = { 208: "Narrow", 248: "Standard", 320: "Wide" };
  const width = segments("Sidebar width", WIDTHS, (px) => { setSideWidth(px); width.set(px); });
  const custom = h("span", { class: "small num" });
  const download = button("Export your data", async () => {
    download.disabled = true;
    await exportData();
    download.disabled = false;
    download.focus();
  }, { icon: "download" });

  const models = h("ul", { class: "rows" });
  const check = button("Check again", async () => {
    check.disabled = true;
    await refresh();
    check.disabled = false;
    toast("Model status checked.");
  }, { kind: "quiet" });

  const cloud = h("button", {
    type: "button", class: "switch", role: "switch", id: "cloud-switch",
    "aria-label": "Allow cloud models", "aria-labelledby": "cloud-label", "aria-describedby": "cloud-note",
    onclick: () => {
      const on = !state().settings.cloud_enabled;
      save({ cloud_enabled: on }, on ? "Cloud models allowed." : "Cloud models switched off.", cloudRow);
    },
  }, h("span", {}));
  const cloudRow = h("div", { class: "setting" }, h("span", { id: "cloud-label", class: "row-title" }, "Allow cloud models"), cloud);
  const privacyMode = h("p", { class: "setting-text", id: "privacy-mode" });

  const timezone = h("select", { onchange: () => save({ timezone: timezone.value }, "Timezone saved.", zoneField) },
    [...new Set(["UTC", ...Intl.supportedValuesOf("timeZone")])].map((z) => h("option", { value: z }, z.replaceAll("_", " "))));
  const zoneField = field("Used for reminders and all times shown", timezone);

  const confirm = h("input", { type: "text", autocomplete: "off", autocapitalize: "none", spellcheck: "false",
    oninput: () => { remove.disabled = confirm.value.trim().toLowerCase() !== PHRASE; } });
  const problem = h("p", { class: "error", role: "alert" });
  const remove = button("Delete everything", null, { type: "submit", kind: "danger", disabled: true });
  const erase = h("form", {
    class: "editor",
    onsubmit: async (event) => {
      event.preventDefault();
      if (remove.disabled) return;
      remove.disabled = true;
      problem.textContent = "";
      try {
        await api("/api/account/delete", { method: "POST", body: { confirm: PHRASE } });
        confirm.value = ""; // the next workspace must be confirmed again
        await onDeleted();
      } catch (error) {
        problem.textContent = error.message;
        remove.disabled = confirm.value.trim().toLowerCase() !== PHRASE;
      }
    },
  }, field(`Type "${PHRASE}" to confirm`, confirm), problem, h("div", { class: "actions" }, remove));

  const node = h("div", { class: "page settings" },
    pageHead("Settings"),
    section("Appearance", {}, h("div", { class: "setting" }, h("span", { class: "row-title" }, "Theme"), look.node),
      h("div", { class: "setting only-wide-row" }, h("span", { class: "row-title" }, "Sidebar width"), h("span", { class: "model-state" }, custom, width.node))).node,
    section("Models", { action: check }, models, privacyMode, cloudRow,
      h("p", { class: "setting-text", id: "cloud-note" }, "Off by default. When on, YUNO may send a request to a cloud model when it is complex or very long, or when the local model is slow or unavailable."),
      h("p", { class: "setting-text" }, "Private messages, and anything derived from them, never go to the cloud. YUNO also treats messages with obvious identifiers such as phone numbers and passwords as private, but it cannot recognise everything. If something must stay here, turn on Private before you send it.")).node,
    section("Timezone", {}, zoneField).node,
    section("Keyboard shortcuts", {}, h("ul", { class: "rows" }, SHORTCUTS.map(([what, ...keys]) =>
      h("li", { class: "setting" }, what, h("span", { class: "keys-of" }, keys.map((k) => h("kbd", {}, k))))))).node,
    section("Your data", {}, h("div", { class: "setting" },
      h("p", { class: "setting-text" }, "Download your conversations, reminders and saved memory as JSON."),
      download)).node,
    section("Delete your data", {},
      h("p", { class: "setting-text" }, "Removes all your conversations, reminders and saved facts from this YUNO server. This cannot be undone."),
      erase).node);

  function draw() {
    const { settings, models: found } = state();
    look.set(theme.get());
    width.set(String(sideWidth()));
    custom.textContent = Object.hasOwn(WIDTHS, sideWidth()) ? "" : `${sideWidth()} pixels`;
    cloud.setAttribute("aria-checked", String(settings.cloud_enabled));
    privacyMode.textContent = !settings.cloud_enabled
      ? "Every message is answered on this device."
      : found.cloud.ok
        ? "Messages are answered on this device first. The cloud may be used as described below."
        : "Every message is answered on this device, because the server has no working cloud key.";
    if (timezone.value !== settings.timezone) {
      if (![...timezone.options].some((o) => o.value === settings.timezone))
        timezone.append(h("option", { value: settings.timezone }, settings.timezone.replaceAll("_", " ")));
      timezone.value = settings.timezone;
    }
    keyed(models, ["local", "cloud"].map((name) => {
      const { ok, detail } = found[name];
      const unused = !ok && name === "cloud" && !settings.cloud_enabled; // nothing is wrong with a model you don't use
      return {
        key: name,
        sig: JSON.stringify([ok, detail, unused]),
        build: () => h("li", { class: "setting model" },
          h("span", { class: "row-title" }, name === "local" ? "On this device" : "Cloud"),
          h("span", { class: "model-state" }, h("span", { class: `dot ${ok ? "dot-good" : unused ? "" : "dot-bad"}` }), detail)),
      };
    }));
  }

  return { node, draw };
}
