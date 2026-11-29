/** SSE 事件连接。 */

export interface SseEvent {
  event: string;
  data: string;
  id: string | null;
  retry: number | null;
}

export interface SseEventConnectionOptions {
  url: string;
  headers?: HeadersInit;
  signal?: AbortSignal;
  onOpen?: () => void;
  onEvent: (event: SseEvent) => void;
  onError?: (error: Error) => void;
  onClose?: () => void;
}

export interface SseEventConnection {
  close: () => void;
  readonly closed: () => boolean;
}

function parseEvent(
  event: string,
  data: string[],
  id: string | null,
  retry: number | null,
): SseEvent | null {
  if (data.length === 0) return null;
  return {
    event: event || "message",
    data: data.join("\n"),
    id,
    retry,
  };
}

/** 创建并启动 SSE 事件连接。 */
export function createSseEventConnection(
  options: SseEventConnectionOptions,
): SseEventConnection {
  const controller = new AbortController();
  let closed = false;
  let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;

  const finish = () => {
    if (closed) return;
    closed = true;
    options.onClose?.();
  };

  const close = () => {
    if (closed) return;
    controller.abort();
    void reader?.cancel().catch(() => undefined);
    finish();
  };

  const abortFromOutside = () => close();
  if (options.signal?.aborted) {
    close();
    return {close, closed: () => closed};
  }
  options.signal?.addEventListener("abort", abortFromOutside, {once: true});

  void (async () => {
    try {
      const headers = new Headers(options.headers);
      headers.set("Accept", "text/event-stream");
      headers.set("Cache-Control", "no-cache");

      const response = await fetch(options.url, {
        method: "GET",
        headers,
        signal: controller.signal,
      });

      if (!response.ok) {
        throw new Error(`SSE connection failed: ${response.status} ${response.statusText}`);
      }
      if (!response.body) {
        throw new Error("SSE connection failed: response body is empty");
      }

      options.onOpen?.();
      reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let eventName = "";
      let dataLines: string[] = [];
      let eventId: string | null = null;
      let retry: number | null = null;

      const dispatch = () => {
        const event = parseEvent(eventName, dataLines, eventId, retry);
        eventName = "";
        dataLines = [];
        if (event) options.onEvent(event);
      };

      const processLine = (line: string) => {
        if (line === "") {
          dispatch();
          return;
        }
        if (line.startsWith(":")) return;

        const separator = line.indexOf(":");
        const field = separator === -1 ? line : line.slice(0, separator);
        let value = separator === -1 ? "" : line.slice(separator + 1);
        if (value.startsWith(" ")) value = value.slice(1);

        switch (field) {
          case "event":
            eventName = value;
            break;
          case "data":
            dataLines.push(value);
            break;
          case "id":
            eventId = value;
            break;
          case "retry": {
            const parsed = Number.parseInt(value, 10);
            retry = Number.isNaN(parsed) ? null : parsed;
            break;
          }
          default:
            break;
        }
      };

      while (!closed) {
        const {done, value} = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, {stream: true});
        let lineEnd = buffer.indexOf("\n");
        while (lineEnd !== -1) {
          const line = buffer.slice(0, lineEnd).replace(/\r$/, "");
          buffer = buffer.slice(lineEnd + 1);
          processLine(line);
          lineEnd = buffer.indexOf("\n");
        }
      }

      if (buffer.length > 0) {
        processLine(buffer.replace(/\r$/, ""));
      }
      dispatch();
      finish();
    } catch (reason) {
      if (closed) return;
      closed = true;
      if (controller.signal.aborted) {
        options.onClose?.();
        return;
      }
      options.onError?.(reason instanceof Error ? reason : new Error(String(reason)));
      options.onClose?.();
    } finally {
      options.signal?.removeEventListener("abort", abortFromOutside);
    }
  })();

  return {close, closed: () => closed};
}
