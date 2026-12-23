import { useSyncExternalStore } from 'react';

/** What a form with changes not saved would lose; `search` as `LeaveGuard` takes it. */
type Unsaved = { what: string; search: boolean };

/** Every form open with changes not saved, by its id. */
let forms: ReadonlyMap<string, Unsaved> = new Map();
const listeners = new Set<() => void>();

/** `null` once the form has nothing to lose, or goes. */
export function setUnsaved(form: string, unsaved: Unsaved | null): void {
  const next = new Map(forms);
  if (unsaved === null) next.delete(form);
  else next.set(form, unsaved);
  forms = next;
  for (const listener of listeners) listener();
}

/** Once the session has ended nothing can be saved, so there is nothing to ask about. */
export function forgetUnsaved(): void {
  forms = new Map();
  for (const listener of listeners) listener();
}

export function unsavedForms(): ReadonlyMap<string, Unsaved> {
  return forms;
}

export function useUnsavedForms(): ReadonlyMap<string, Unsaved> {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, unsavedForms);
}
