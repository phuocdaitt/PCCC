// Realtime client: giữ một kết nối SSE (qua fetch để gửi được header Authorization)
// tới /api/realtime/stream, tự kết nối lại khi rớt mạng hoặc token được gia hạn,
// và phát sự kiện "pccc:realtime" trên window cho các hook đang lắng nghe.

import { apiUrl, CLIENT_ID, getToken, refreshAccessToken, shouldRefreshToken } from "./api";

export { CLIENT_ID };

export type RealtimeTopic = "documents" | "users" | "sessions" | "resync";

export interface RealtimeEvent {
  topic: RealtimeTopic;
  sessionId?: string;
  action?: "create" | "update" | "delete";
  actorId?: string | null;
  clientId?: string;
  ts?: number;
}

export const REALTIME_EVENT = "pccc:realtime";
export const REALTIME_STATUS_EVENT = "pccc:realtime-status";

let controller: AbortController | null = null;
let running = false;
let connected = false;
let hadConnection = false;
let lastEventId = "";

function setStatus(value: boolean) {
  if (connected === value) return;
  connected = value;
  window.dispatchEvent(new CustomEvent(REALTIME_STATUS_EVENT, { detail: { connected: value } }));
}

export function isRealtimeConnected(): boolean {
  return connected;
}

function emit(evt: RealtimeEvent) {
  window.dispatchEvent(new CustomEvent<RealtimeEvent>(REALTIME_EVENT, { detail: evt }));
}

async function connectOnce(signal: AbortSignal): Promise<"retry" | "stop" | "again"> {
  let token = getToken();
  if (!token) return "stop";
  if (shouldRefreshToken(token)) {
    token = (await refreshAccessToken(token)) || token;
  }

  const qs = lastEventId ? `?since=${encodeURIComponent(lastEventId)}` : "";
  const res = await fetch(apiUrl(`/api/realtime/stream${qs}`), {
    headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream", "Cache-Control": "no-cache" },
    signal,
  });
  if (res.status === 401) {
    const refreshed = await refreshAccessToken(token);
    return refreshed ? "retry" : "stop";
  }
  if (!res.ok || !res.body) return "retry";

  setStatus(true);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let eventName = "message";
      const dataLines: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith("id:")) lastEventId = line.slice(3).trim();
        else if (line.startsWith("event:")) eventName = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (eventName === "ready") {
        // Sau khi kết nối lại, đồng bộ toàn bộ để bù các thay đổi bị lỡ.
        // Có lastEventId thì máy chủ tự gửi bù các sự kiện bị lỡ; chỉ resync khi mất mốc.
        if (hadConnection && !lastEventId) emit({ topic: "resync" });
        hadConnection = true;
      } else if (eventName === "change" && dataLines.length) {
        try {
          const evt = JSON.parse(dataLines.join("\n")) as RealtimeEvent;
          if (evt.clientId && evt.clientId === CLIENT_ID) continue;
          emit(evt);
        } catch {
          // bỏ qua gói tin lỗi
        }
      } else if (eventName === "reconnect") {
        // Máy chủ chủ động đóng (giới hạn thời gian serverless / token sắp hết hạn).
        await reader.cancel().catch(() => undefined);
        return "again";
      }
    }
  }
  return "retry";
}

/** Bắt đầu kênh realtime (idempotent). */
export function startRealtime(): void {
  if (running || typeof window === "undefined") return;
  running = true;
  controller = new AbortController();
  const signal = controller.signal;

  (async () => {
    let attempt = 0;
    while (running && !signal.aborted) {
      let outcome: "retry" | "stop" | "again" = "retry";
      try {
        outcome = await connectOnce(signal);
        if (connected) attempt = 0;
      } catch {
        outcome = "retry";
      }
      setStatus(false);
      if (outcome === "stop" || signal.aborted) break;
      if (outcome === "again") {
        attempt = 0;
        continue;
      }
      attempt += 1;
      const delay = Math.min(30_000, 1_000 * 2 ** Math.min(attempt, 5));
      await new Promise((r) => setTimeout(r, delay));
    }
    running = false;
  })();
}

export function stopRealtime(): void {
  running = false;
  controller?.abort();
  controller = null;
  setStatus(false);
}

/** Đăng ký nhận sự kiện realtime; trả về hàm huỷ đăng ký. */
export function onRealtime(handler: (evt: RealtimeEvent) => void): () => void {
  const listener = (e: Event) => handler((e as CustomEvent<RealtimeEvent>).detail);
  window.addEventListener(REALTIME_EVENT, listener);
  return () => window.removeEventListener(REALTIME_EVENT, listener);
}
