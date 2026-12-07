type Payload = {code?: string; message?: string; snapshot?: unknown};
type DesktopReply = {status: number; data: Payload};
type DesktopHandler = {postMessage(message: object): Promise<DesktopReply>};

declare global {
  interface Window {
    webkit?: {messageHandlers?: {workagent?: DesktopHandler}};
  }
}

const desktop = window.webkit?.messageHandlers?.workagent;

function checked(response: DesktopReply): Payload {
  if (response.status >= 400 || (response.data.code && response.data.code !== "ok")) {
    throw new Error(response.data.message || "请求失败");
  }
  return response.data;
}

export async function api<T>(path: string, body: object): Promise<T> {
  if (desktop) {
    return checked(await desktop.postMessage({kind: "request", path, body})) as T;
  }
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  });
  return checked({status: response.status, data: await response.json()}) as T;
}

let subscriptions = 0;

export function watch<T>(path: string, receive: (snapshot: T) => void, connection: (ready: boolean) => void) {
  if (desktop) {
    const subscription = String(++subscriptions);
    let closed = false;
    const handleSnapshot: EventListener = (event) => {
      const {detail} = event as CustomEvent<{subscription: string; data: T}>;
      if (detail.subscription === subscription) receive(detail.data);
    };
    const handleStop = () => connection(false);
    window.addEventListener("workagent:snapshot", handleSnapshot);
    window.addEventListener("workagent:stopped", handleStop);
    void desktop.postMessage({kind: "subscribe", path, subscription}).then((reply) => {
      if (closed) return;
      const value = checked(reply);
      receive(value.snapshot as T);
      connection(true);
    }).catch(() => { if (!closed) connection(false); });
    return () => {
      closed = true;
      window.removeEventListener("workagent:snapshot", handleSnapshot);
      window.removeEventListener("workagent:stopped", handleStop);
      void desktop.postMessage({kind: "unsubscribe", subscription}).catch(() => {});
    };
  }

  const stream = new EventSource(path);
  stream.onopen = () => connection(true);
  stream.onerror = () => connection(false);
  stream.onmessage = (event) => receive(JSON.parse(event.data) as T);
  return () => stream.close();
}

export function sessionId(id?: string | null): string | null {
  try {
    if (id === null) localStorage.removeItem("workagent.session");
    else if (id !== undefined) localStorage.setItem("workagent.session", id);
    return localStorage.getItem("workagent.session") ?? sessionStorage.getItem("workagent.session");
  } catch {
    return null;
  }
}

export async function saveCsv(filename: string, csv: string) {
  if (desktop) {
    checked(await desktop.postMessage({kind: "saveCsv", filename, csv}));
    return;
  }
  const url = URL.createObjectURL(new Blob([csv], {type: "text/csv;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
