import { useMemo } from 'react';
import { $api } from '@/api/query';
import type { Primitive, WorkflowItem } from '@/api/schema';
import type { Workflow } from '../model';
import { formatUse, type UseRef } from '../queries';
import { useCatalogue, useReadingBoxes } from '../use-catalogue';

/**
 * What the draft's steps run, and the workflows the tray offers to add: each
 * one's latest version still for use, one box read each. An older one is
 * found through "Find a workflow".
 */
export function usePalette(
  page: WorkflowItem,
  workflow: Workflow,
  primitives: Primitive[],
) {
  const readable = $api.useQuery('get', '/api/v1/workflows', {}, { retry: false });
  const offered = useMemo(
    () =>
      (readable.data ?? []).flatMap((item): UseRef[] => {
        if (item.owner === page.owner && item.name === page.name) return [];
        const version = item.versions.findLast((each) => !item.yanked[each]);
        if (version === undefined) return [];
        const use = { owner: item.owner, name: item.name, version };
        return primitives.some((primitive) => primitive.ref === formatUse(use))
          ? []
          : [use];
      }),
    [readable.data, primitives, page.owner, page.name],
  );
  const catalogue = useCatalogue(workflow, primitives, offered);
  const reading = useReadingBoxes();
  return {
    catalogue,
    /** Whether a workflow a step uses is still being read. */
    reading,
    offered: offered.flatMap((use) => {
      const box = catalogue.boxes.get(formatUse(use));
      return box === undefined ? [] : [{ ...use, box }];
    }),
    finding: readable.isLoadingError
      ? ('failed' as const)
      : readable.isPending || reading
        ? ('reading' as const)
        : ('done' as const),
  };
}
