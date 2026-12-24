import { useQuery, useQueryClient } from '@tanstack/react-query';
import { $api } from '@/api/query';
import type { SaveChange } from '@/api/types';
import { treeQuery, type WorkflowPlace } from '../../shared/place';
import type { Ref } from '../model';

/** Every folder of the workflow's files, for a save to read again. */
export function treesKey({ owner, name }: Pick<WorkflowPlace, 'owner' | 'name'>) {
  return $api.queryOptions('get', '/api/v1/workflows/{owner}/{name}/tree', {
    params: { path: { owner, name } },
  }).queryKey;
}

/** The path of every file saved with the draft a step may read, folder by folder. */
export function useSavedPaths(place: WorkflowPlace) {
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: [...treesKey(place), 'every-path'],
    queryFn: async () => {
      const paths: string[] = [];
      const folders = [''];
      for (const folder of folders) {
        const entries = await queryClient.query({
          ...treeQuery(place, folder),
          staleTime: Infinity,
        });
        for (const entry of entries) {
          // No step reads a file Unicon writes.
          if (entry.unicon) continue;
          if (entry.kind === 'directory') folders.push(entry.path);
          else paths.push(entry.path);
        }
      }
      return paths;
    },
  });
}

/** The paths there are once the changes waiting are saved. */
export function stagedPaths(
  saved: readonly string[],
  changes: readonly SaveChange[],
): string[] {
  const paths = new Set(saved);
  for (const change of changes) {
    if (change.remove) paths.delete(change.path);
    else paths.add(change.path);
  }
  return [...paths].sort();
}

/** What a step can read of the workflow's files: each, and every folder that holds one. */
export function fileSources(paths: readonly string[]): Ref[] {
  const sources = new Set<string>();
  for (const path of paths) {
    sources.add(path);
    const parts = path.split('/');
    for (let at = 1; at < parts.length; at += 1)
      sources.add(`${parts.slice(0, at).join('/')}/`);
  }
  return [...sources]
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
    .map((name) => ({ kind: 'workflow', name }));
}
