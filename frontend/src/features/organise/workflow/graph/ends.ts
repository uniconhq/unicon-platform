import type { PortTarget, Target } from '../draft/wiring';
import type { Ref, Workflow } from '../model';
import type { Box } from './layout';

/** What a wire's two ends on the boxes stand for in the workflow. */

/** Where a wire was put down, and the box and port to say a refusal at. */
export type Drop = { target: Target; box: string; port: string };

/** The port of the row for an output not made yet. */
export const NEW_OUTPUT = '+';

export function sourceAt(box: Box, port: string, workflow: Workflow): Ref | null {
  if (box.kind === 'input') return { kind: 'inputs', name: port };
  if (box.kind === 'file') return { kind: 'workflow', name: port };
  const step = box.step === null ? undefined : workflow.steps[box.step];
  return step === undefined ? null : { kind: 'steps', name: step.id, output: port };
}

export function targetAt(box: Box, port: string): PortTarget | null {
  if (box.step !== null) return { kind: 'port', step: box.step, port };
  if (box.kind === 'outputs')
    return { kind: 'outputs', entry: port === NEW_OUTPUT ? null : port };
  return null;
}

/** A drop on the box itself, not on a port. */
export function targetOf(box: Box): Target | null {
  return box.step === null
    ? targetAt(box, NEW_OUTPUT)
    : { kind: 'step', step: box.step };
}

/** The handle a link is dragged from, at a step's foot. */
export const LINK_OUT = 'link:out';
/** Where a link meets a step's top. */
export const LINK_IN = 'link:in';

/**
 * The port a handle stands for, `in:<port>` or `out:<port>`: a closed box's
 * pin, `out:*`, stands for its one output, and `in:*` for the box.
 */
export function handlePort(box: Box, handle: string): string | null {
  const port = handle.slice(handle.indexOf(':') + 1);
  if (port !== '*') return port;
  return handle.startsWith('out:') && box.right.length === 1
    ? (box.right[0] ?? null)
    : null;
}
