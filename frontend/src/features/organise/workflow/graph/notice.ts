import { useEffect, useState } from 'react';

export const NOTICE_MS = 5_000;

/** `count` separates one drop from the next, so the same refusal starts its time again. */
export type Notice = { box: string; port: string; reason: string; count: number };

/**
 * Why the last wire was refused, said at the port's box until it is read or
 * `about`, what it was refused by, changes. While a wire is dragged, a
 * refusing port still says so on its mark.
 */
export function useNotice(about?: unknown): {
  notice: Notice | null;
  show: (notice: Omit<Notice, 'count'>) => void;
  clear: () => void;
} {
  const [last, setLast] = useState<{ notice: Notice; about: unknown } | null>(null);
  const show = (next: Omit<Notice, 'count'>) =>
    setLast((before) => ({
      notice: { ...next, count: (before?.notice.count ?? 0) + 1 },
      about,
    }));
  useEffect(() => {
    if (last === null) return;
    const clear = () => setLast(null);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') clear();
    };
    const timer = window.setTimeout(clear, NOTICE_MS);
    // Capture, so a press that something else stops still counts.
    document.addEventListener('pointerdown', clear, true);
    document.addEventListener('keydown', onKey, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('pointerdown', clear, true);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [last]);
  return {
    notice: last?.about === about ? (last?.notice ?? null) : null,
    show,
    clear: () => setLast(null),
  };
}
