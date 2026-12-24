import { useEffect } from 'react';
import { useUpdateNodeInternals } from '@xyflow/react';

/**
 * Has React Flow measure the pins of the box `id` again when `pins`, what
 * they are drawn from, changes. By itself it does so only for a new size.
 */
export function usePinsMeasured(id: string, pins: unknown) {
  const measure = useUpdateNodeInternals();
  useEffect(() => measure(id), [measure, id, pins]);
}
