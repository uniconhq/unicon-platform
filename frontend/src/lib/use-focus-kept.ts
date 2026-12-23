import { useLayoutEffect, useRef, type FocusEvent } from 'react';

/**
 * Locking a field takes the focus from it at once. Once unlocked, the last of
 * them to have the focus has it again, unless something else has it now. The
 * answer goes on what holds the fields, as its `onFocus`.
 */
export function useFocusKept(locked: boolean): (event: FocusEvent) => void {
  const last = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (!locked && document.activeElement === document.body) last.current?.focus();
  }, [locked]);
  return (event) => {
    last.current = event.target as HTMLElement;
  };
}
