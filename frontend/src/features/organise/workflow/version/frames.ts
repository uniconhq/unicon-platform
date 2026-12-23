import { apiClient } from '@/api/client';
import type { Catalogue } from '../catalogue';
import { readWorkflow, type Workflow } from '../model';
import { parseUse, type UseRef } from '../queries';

/**
 * Where Open has gone: a workflow, the step that opened it, the steps of a
 * problem's path still inside it, and the box to show selected there, by
 * its key, when Inside goes back up to it.
 */
export type Frame = { use: UseRef; title: string; rest: string[]; mark: string | null };

/** The inside a step opens to, or null when it runs a primitive or nothing readable. */
export function frameOf(
  step: { id: string; use: string } | undefined,
  { primitives }: Catalogue,
): Frame | null {
  if (step === undefined || primitives.has(step.use)) return null;
  const use = parseUse(step.use);
  return use === null ? null : { use, title: step.id, rest: [], mark: null };
}

/**
 * The boxes a problem's step path opens, outermost first. The last frame's
 * `rest` is the step to mark. Empty when the path is not inside a box.
 */
export async function framesFor(
  path: string,
  workflow: Workflow,
  catalogue: Catalogue,
): Promise<Frame[]> {
  const parts = path.split('/').filter((part) => part !== '');
  const frames: Frame[] = [];
  let current = workflow;
  for (const [at, id] of parts.slice(0, -1).entries()) {
    const frame = frameOf(
      current.steps.find((step) => step.id === id),
      catalogue,
    );
    if (frame === null) break;
    frames.push({ ...frame, rest: parts.slice(at + 1) });
    if (at === parts.length - 2) break;
    const { data } = await apiClient.GET(
      '/api/v1/workflows/{owner}/{name}/versions/{version}',
      { params: { path: frame.use } },
    );
    if (data === undefined) break;
    current = readWorkflow(data.request);
  }
  return frames;
}
