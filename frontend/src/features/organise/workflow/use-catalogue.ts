import { useMemo } from 'react';
import { useIsFetching, useQueries, type UseQueryResult } from '@tanstack/react-query';
import { $api } from '@/api/query';
import type { Primitive, WorkflowBox } from '@/api/schema';
import type { BoxDecl, Catalogue } from './catalogue';
import type { Workflow } from './model';
import { byRef } from './primitives';
import { formatUse, parseUse, type UseRef } from './queries';

/**
 * A version as a box. Given a task's repeated inputs, each output also says
 * whether it is given once for every run of that task.
 */
export function boxOptions(use: UseRef, repeated?: readonly string[]) {
  return $api.queryOptions(
    'get',
    '/api/v1/workflows/{owner}/{name}/versions/{version}/box',
    {
      params: {
        path: use,
        ...(repeated === undefined ? {} : { query: { repeated: [...repeated] } }),
      },
    },
    // A version never changes once made, so its box is read once.
    { staleTime: Infinity },
  );
}

function declOf(box: WorkflowBox): BoxDecl {
  return {
    newer: box.newer_version,
    description: box.description,
    inputs: box.inputs.map((input) => ({
      name: input.name,
      type: input.type,
      optional: input.optional,
      options: input.options,
      accepts: input.accepts,
    })),
    outputs: box.outputs.map((output) => ({
      name: output.name,
      type: output.type,
      outcomes: output.outcomes,
    })),
  };
}

/** Null for one not read. */
function boxesOf(reads: UseQueryResult<WorkflowBox, unknown>[]): (BoxDecl | null)[] {
  return reads.map(({ data }) => (data === undefined ? null : declOf(data)));
}

function useBoxes(refs: readonly UseRef[]): Map<string, BoxDecl> {
  const boxes = useQueries({
    queries: refs.map((use) => ({ ...boxOptions(use), retry: false })),
    combine: boxesOf,
  });
  return useMemo(
    () =>
      new Map(
        refs.flatMap((use, at) => {
          const box = boxes[at];
          return box === null || box === undefined ? [] : [[formatUse(use), box]];
        }),
      ),
    [refs, boxes],
  );
}

/**
 * The primitives, and the box of each workflow a step uses and of each in
 * `offered`, which must keep its identity.
 */
export function useCatalogue(
  workflow: Workflow | null,
  primitives: readonly Primitive[],
  offered: readonly UseRef[] = NONE,
): Catalogue {
  const known = useMemo(() => byRef(primitives), [primitives]);
  const refs = useMemo(() => {
    const found = new Map(offered.map((use) => [formatUse(use), use]));
    for (const step of workflow?.steps ?? []) {
      const use = known.has(step.use) ? null : parseUse(step.use);
      if (use !== null) found.set(formatUse(use), use);
    }
    return [...found.values()];
  }, [workflow, known, offered]);
  const boxes = useBoxes(refs);
  return useMemo(() => ({ primitives: known, boxes }), [known, boxes]);
}

const NONE: readonly UseRef[] = [];

/**
 * Whether any workflow's box is being read for the first time: one read
 * again in the background, as on the window's focus, already has its answer.
 */
export function useReadingBoxes(): boolean {
  return (
    useIsFetching({
      queryKey: ['get', '/api/v1/workflows/{owner}/{name}/versions/{version}/box'],
      predicate: (query) => query.state.data === undefined,
    }) > 0
  );
}
