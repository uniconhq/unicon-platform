import { useState } from 'react';
import { replaceEqualDeep } from '@tanstack/react-query';

/**
 * `items`, worked out afresh on every draw, each one equal to one given last
 * time, by its id, given as that one, with each part that did not change, so
 * `memo` and React Flow draw again only what changed; the list itself kept
 * when nothing in it changed. What was given is held as state, set while
 * drawing only when it changed, as React allows.
 */
export function useKept<T extends { id: string }>(items: T[]): T[] {
  const [last, setLast] = useState(items);
  const before = new Map(last.map((item) => [item.id, item]));
  const kept = items.map((item) => replaceEqualDeep(before.get(item.id), item));
  const same =
    kept.length === last.length && kept.every((item, at) => item === last[at]);
  if (!same) setLast(kept);
  return same ? last : kept;
}
