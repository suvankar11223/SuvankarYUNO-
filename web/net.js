/* HTTP calls and the event socket. */

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status; // 0: no answer, so the request may or may not have been applied
  }
}

export async function api(path, { method = "GET", body } = {}) {
  let response;
  let data;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(15_000),
    });
    data = await response.json();
  } catch {
    if (!response || response.ok) throw new ApiError("Couldn't reach YUNO.");
  }
  if (response.ok) return data;
  const detail = data?.detail;
  const text = Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : detail;
  throw new ApiError(text || `The server answered with an error (${response.status}).`, response.status);
}

/** crypto.randomUUID exists only on https and localhost. */
export const newId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

const requestIds = new Map();

/** POST a control. Repeating it after a lost answer reuses the request id, so it applies once. */
export async function control(path, change) {
  const key = JSON.stringify([path, change]);
  const request_id = requestIds.get(key) || newId();
  requestIds.set(key, request_id);
  try {
    const answer = await api(path, { method: "POST", body: { ...change, request_id } });
    requestIds.delete(key);
    return answer;
  } catch (error) {
    if (error.status >= 400 && error.status < 500) requestIds.delete(key);
    throw error;
  }
}

const MAX_WAIT_MS = 20_000;
const PING_MS = 25_000;

/** Keeps one socket open. Calls onEvent(event) and onStatus(isOpen). */
export class EventSocket {
  constructor({ onEvent, onStatus }) {
    this.onEvent = onEvent;
    this.onStatus = onStatus;
    this.failures = 0;
    setInterval(() => this.#checkAlive(), PING_MS);
    addEventListener("online", () => this.reconnect());
    addEventListener("offline", () => this.socket?.close());
  }

  disconnect() {
    clearTimeout(this.timer);
    const old = this.socket;
    this.socket = null;
    old?.close();
  }

  reconnect() {
    clearTimeout(this.timer);
    const old = this.socket;
    const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    this.unanswered = false;
    this.socket = socket; // from here on the old socket's callbacks are ignored
    old?.close();
    socket.onmessage = ({ data }) => {
      if (this.socket !== socket) return;
      this.unanswered = false;
      const event = JSON.parse(data);
      if (event.type === "session.snapshot") {
        this.failures = 0;
        this.onStatus(true);
      }
      this.onEvent(event);
    };
    socket.onclose = () => {
      if (this.socket !== socket) return;
      this.onStatus(false);
      const wait = Math.min(500 * 2 ** this.failures, MAX_WAIT_MS) * (0.5 + Math.random() / 2);
      this.failures += 1;
      this.timer = setTimeout(() => this.reconnect(), wait);
    };
  }

  #checkAlive() {
    if (this.socket?.readyState !== WebSocket.OPEN) return;
    if (this.unanswered) return this.reconnect(); // nothing since the last ping
    this.unanswered = true;
    this.socket.send('{"type": "ping"}');
  }
}
