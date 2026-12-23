import { useRef } from 'react';

// `randomUUID` needs a secure origin; a hall's own network may serve plain http.
function newKey(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

/**
 * The idempotency key to send something with: the same while `content` is, so
 * what is sent again after its answer was lost is made once. `forget` it once
 * it was made, so the same words can be sent anew.
 */
export function useSendKey<T>() {
  const last = useRef<{ content: T; key: string } | null>(null);
  return {
    keyFor: (content: T): string => {
      if (last.current?.content !== content) {
        last.current = { content, key: newKey() };
      }
      return last.current.key;
    },
    forget: () => {
      last.current = null;
    },
  };
}
