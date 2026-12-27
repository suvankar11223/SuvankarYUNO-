/* How a running reply is described, in words the whole interface shares. */

import { h, icon } from "./dom.js";
import { formatDuration } from "./time.js";

const STEPS = {
  thinking: "Thinking",
  memory: "Retrieving memory",
  model: "Waiting for the model",
  streaming: "Writing the reply",
  checking: "Validating the answer",
  saving: "Saving changes",
  again: "Trying again",
  completed: "Completed",
  failed: "Failed",
  stopped: "Stopped by you",
};

/** One line for the running reply. */
export function currentStep(active) {
  if (active.notice && !active.phase) return `${active.notice} Trying again.`;
  if (active.phase === "checking" || active.phase === "saving") return STEPS[active.phase];
  if (active.text) return STEPS.streaming;
  if (active.phase === "model" || active.route)
    return active.route?.provider === "cloud" ? "Waiting for the cloud model" : "Waiting for the model on this device";
  return STEPS[active.phase] || STEPS.thinking;
}

const SLOW_MS = 10_000;

/** How long the running reply has taken, and why that may be. Empty while unknown: a page that joined
    in the middle did not see the start, so it has nothing to measure from. */
export function waitedFor(active, run, now = Date.now()) {
  const first = run?.generation_id === active?.generation_id && run?.steps[0];
  if (!active || !first || first.name !== "thinking" || now - first.at < 3000) return "";
  const waited = `${Math.floor((now - first.at) / 1000)} s`;
  const slow = !active.text && now - first.at > SLOW_MS && active.route?.provider !== "cloud";
  return slow ? `${waited}. A model on this device can need a while, most of all when it has to load first.` : waited;
}

/** The reported steps in order, each with the time until the next one. */
export function stepList(run) {
  const { steps, done } = run;
  return h("ol", { class: "steps" }, steps.map((step, n) => {
    const next = steps[n + 1];
    const last = !next;
    const state = !last || step.name === "completed" ? "past" : step.name === "failed" ? "bad" : done ? "ended" : "now";
    return h("li", { class: `step step-${state}`, "aria-current": state === "now" ? "step" : null },
      h("span", { class: "step-mark" }, state === "past" && icon("check"), state === "bad" && icon("close"),
        state === "ended" && icon("stop"), state === "now" && h("span", { class: "dot dot-live" })),
      h("span", { class: "step-name" }, STEPS[step.name],
        step.name === "model" && step.detail && h("span", { class: "small" }, step.detail === "cloud" ? " in the cloud" : " on this device"),
        ["failed", "again"].includes(step.name) && step.detail && h("span", { class: "small" }, ` ${step.detail}`)),
      next && h("span", { class: "small num" }, formatDuration(next.at - step.at)));
  }));
}
