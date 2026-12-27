/* Wall-clock times in the timezone the user chose in settings, which can differ from the browser's. */

const parts = (ms, timeZone) => {
  const format = new Intl.DateTimeFormat("en-GB", {
    timeZone, hourCycle: "h23",
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  return Object.fromEntries(format.formatToParts(ms).map((p) => [p.type, p.value]));
};

/** Milliseconds to the value of a datetime-local input. */
export function toInput(ms, timeZone) {
  const p = parts(ms, timeZone);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}

/** The value of a datetime-local input to milliseconds, or null when the clock skips that time. */
export function fromInput(value, timeZone) {
  const wall = Date.parse(`${value.slice(0, 16)}:00Z`);
  if (Number.isNaN(wall)) return null;
  const offset = (ms) => {
    const p = parts(ms, timeZone);
    return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(ms / 1000) * 1000;
  };
  // The offset a day earlier and a day later covers both sides of a clock change.
  for (const near of [wall - 86_400_000, wall + 86_400_000]) {
    const ms = wall - offset(near);
    if (toInput(ms, timeZone) === value.slice(0, 16)) return ms;
  }
  return null;
}

const dayNumber = (ms, timeZone) => Date.parse(`${toInput(ms, timeZone).slice(0, 10)}T00:00Z`) / 86_400_000;

/** "Tomorrow, 5:00 pm", or the date when it is further away. */
export function formatWhen(ms, timeZone, now = Date.now()) {
  const time = new Intl.DateTimeFormat(undefined, { timeZone, hour: "numeric", minute: "2-digit" }).format(ms);
  const away = dayNumber(ms, timeZone) - dayNumber(now, timeZone);
  const named = { "-1": "Yesterday", 0: "Today", 1: "Tomorrow" }[away];
  if (named) return `${named}, ${time}`;
  const sameYear = parts(ms, timeZone).year === parts(now, timeZone).year;
  const date = new Intl.DateTimeFormat(undefined, {
    timeZone, weekday: "short", day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }),
  }).format(ms);
  return `${date}, ${time}`;
}

export function formatDuration(ms) {
  if (ms === null || ms === undefined) return "not recorded";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** formatWhen for the middle of a sentence: "tomorrow, 5:00 pm". */
export const formatWhenInline = (ms, timeZone) =>
  formatWhen(ms, timeZone).replace(/^(Yesterday|Today|Tomorrow)/, (day) => day.toLowerCase());
