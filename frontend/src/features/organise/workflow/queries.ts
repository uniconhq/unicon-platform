import { useQuery } from '@tanstack/react-query';
import { $api } from '@/api/query';

/** A version of a workflow, as a task or a step names it: `owner/name@version`. */
export type UseRef = { owner: string; name: string; version: string };

export function formatUse(use: UseRef): string {
  return `${use.owner}/${use.name}@${use.version}`;
}

export function parseUse(ref: string): UseRef | null {
  const found = /^([^/@\s]+)\/([^/@\s]+)@([^/@\s]+)$/.exec(ref.trim());
  if (found === null) return null;
  const [, owner = '', name = '', version = ''] = found;
  return { owner, name, version };
}

/** A version never changes once made, so its request is read once. */
export function versionOptions(use: UseRef) {
  return $api.queryOptions(
    'get',
    '/api/v1/workflows/{owner}/{name}/versions/{version}',
    { params: { path: use } },
    { staleTime: Infinity },
  );
}

/** Reads nothing while `use` is null. */
export function useWorkflowVersion(use: UseRef | null) {
  return useQuery({
    ...versionOptions(use ?? { owner: '', name: '', version: '' }),
    enabled: use !== null,
  });
}

export function useWorkflowList() {
  return $api.useQuery('get', '/api/v1/workflows', {}, { staleTime: 60_000 });
}

export function usePrimitives() {
  return $api.useQuery('get', '/api/v1/primitives', {}, { staleTime: 5 * 60_000 });
}
