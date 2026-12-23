import { useState } from 'react';

/**
 * Names being typed: what reads one by its name follows only once the new
 * name is done, so each is kept as it was when the typing started.
 */
export function useRenaming() {
  const [names, setNames] = useState<Readonly<Record<string, string>>>({});
  return {
    start: (key: string, name: string) =>
      setNames((before) => (key in before ? before : { ...before, [key]: name })),
    from: (key: string): string | undefined => names[key],
    end: (key: string) =>
      setNames((before) =>
        Object.fromEntries(Object.entries(before).filter(([each]) => each !== key)),
      ),
  };
}
