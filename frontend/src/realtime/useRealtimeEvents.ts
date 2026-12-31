import { useEffect, useRef, useState } from 'react';
import type { WsEventEnvelope, WsEventName } from '../api/types';
import { wsClient, type WsConnectionStatus } from './wsClient';

export function useRealtimeStatus(): WsConnectionStatus {
  const [status, setStatus] = useState<WsConnectionStatus>(() => wsClient.getStatus());

  useEffect(() => {
    return wsClient.subscribeStatus(setStatus);
  }, []);

  return status;
}

export function useRealtimeEvents(
  eventNames: readonly WsEventName[] | null,
  onEvent: (event: WsEventEnvelope) => void,
): void {
  const callbackRef = useRef(onEvent);
  callbackRef.current = onEvent;

  const filterKey = eventNames ? eventNames.join(',') : '*';

  useEffect(() => {
    const allowedSet =
      filterKey === '*'
        ? null
        : new Set<WsEventName>(filterKey.split(',') as WsEventName[]);

    return wsClient.subscribe((event) => {
      if (!allowedSet || allowedSet.has(event.event)) {
        callbackRef.current(event);
      }
    });
  }, [filterKey]);
}
