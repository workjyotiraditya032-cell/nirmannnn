import { useEffect, useRef, useState } from "react";
import type { SimulationEventDTO } from "@aftershock/contracts";
import { api } from "../api/client";

export type StreamMode = "idle" | "websocket" | "polling" | "closed";

export function useRunStream(
  runId: string | null,
  onEvents: (events: SimulationEventDTO[]) => void
): StreamMode {
  const [mode, setMode] = useState<StreamMode>("idle");
  const lastSeqRef = useRef<number>(0);
  const onEventsRef = useRef(onEvents);
  onEventsRef.current = onEvents;

  useEffect(() => {
    if (!runId) {
      setMode("idle");
      lastSeqRef.current = 0;
      return;
    }

    lastSeqRef.current = 0;
    let cancelled = false;
    let pollTimer: number | null = null;
    let ws: WebSocket | null = null;

    const recoverFromRest = async (fromSeq: number, toSeq?: number) => {
      try {
        const missing = await api.getRunEvents(runId, fromSeq, toSeq);
        if (!cancelled && missing.length > 0) {
          onEventsRef.current(missing);
          lastSeqRef.current = missing[missing.length - 1].sequence;
        }
      } catch {
        // Ignore transient poll errors
      }
    };

    const startPollingFallback = () => {
      if (cancelled) return;
      setMode("polling");
      if (pollTimer !== null) return;
      pollTimer = window.setInterval(async () => {
        if (cancelled) return;
        await recoverFromRest(lastSeqRef.current + 1);
      }, 600);
    };

    try {
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${protocol}://${window.location.host}/api/v1/ws/runs/${encodeURIComponent(runId)}`);

      ws.onopen = () => {
        if (!cancelled) setMode("websocket");
      };

      ws.onmessage = async (msg) => {
        if (cancelled) return;
        const ev = JSON.parse(msg.data) as SimulationEventDTO;
        if (ev.sequence > lastSeqRef.current + 1) {
          await recoverFromRest(lastSeqRef.current + 1, ev.sequence - 1);
        }
        if (ev.sequence > lastSeqRef.current) {
          onEventsRef.current([ev]);
          lastSeqRef.current = ev.sequence;
        }
        if (ev.event_type === "simulation_completed") {
          setMode("closed");
        }
      };

      ws.onerror = () => {
        startPollingFallback();
      };

      ws.onclose = () => {
        if (!cancelled) {
          void recoverFromRest(lastSeqRef.current + 1);
        }
      };
    } catch {
      startPollingFallback();
    }

    return () => {
      cancelled = true;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.close();
      }
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
      }
    };
  }, [runId]);

  return mode;
}
