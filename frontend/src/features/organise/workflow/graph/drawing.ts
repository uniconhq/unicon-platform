import { useMemo } from 'react';
import type { Catalogue } from '../catalogue';
import { NO_PINS, warnings, type Pinned, type Warning } from '../draft/pins';
import type { Workflow } from '../model';
import { layoutWorkflow, type Drawn, type Layout } from './layout';

/** A workflow with everything its graph shows of it. */
export type Drawing = {
  workflow: Workflow;
  catalogue: Catalogue;
  pins: Pinned;
  /** The line under each box's head, by the box's key. */
  warned: ReadonlyMap<string, Warning>;
  layout: Layout;
};

/** `open` is the key of the one box drawn open, unless all are. A version has no problems to pin. */
export function useDrawing(
  workflow: Workflow,
  catalogue: Catalogue,
  {
    open = null,
    allOpen = false,
    inputs,
    pins = NO_PINS,
  }: {
    open?: string | null;
    allOpen?: boolean;
    inputs?: Drawn['inputs'];
    pins?: Pinned;
  },
): Drawing {
  return useMemo(() => {
    const warned = warnings(
      pins,
      workflow,
      (use) => catalogue.boxes.get(use)?.newer ?? null,
    );
    const layout = layoutWorkflow(workflow, catalogue, {
      open: allOpen ? 'all' : new Set(open === null ? [] : [open]),
      warned,
      inputs,
    });
    return { workflow, catalogue, pins, warned, layout };
  }, [workflow, catalogue, pins, open, allOpen, inputs]);
}
