import { createContext, useContext } from 'react';
import type { MenuEntry } from '@/ui/ActionMenu';
import type { Side } from './view';

/**
 * What a box and its parts do when clicked. The same for as long as the graph
 * is drawn, so a part is not drawn again when only a handler changed.
 */
export type Actions = {
  readOnly: boolean;
  select: (key: string) => void;
  entries: (box: string, port: string, side: Side) => MenuEntry[];
  /** Opens the inside of the step at `index`. */
  openBox: (index: number) => void;
};

export const ActionsContext = createContext<Actions | null>(null);

export function useActions(): Actions {
  const found = useContext(ActionsContext);
  if (found === null) throw new Error('A graph node renders inside Graph.');
  return found;
}
