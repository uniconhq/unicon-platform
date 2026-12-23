import { useEffect, useRef, useState } from 'react';
import type { QueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { byPlace } from '@/api/place';
import type { TreeEntry } from '@/api/schema';
import { ApiError, toApiError } from '@/api/problem';
import { hashOf } from '@/api/upload/door';
import { abortPartUpload, uploadInParts } from '@/api/upload/parts';
import { folderOf, treeQuery, type Place, type WorkflowPlace } from './place';

type TaskPlace = Extract<Place, { kind: 'task' }> | WorkflowPlace;

/**
 * Where an organiser's upload is: not started, reading the file to work out
 * its SHA-256, sending it, being stored, arrived and waiting for the save that
 * puts it into the task, or refused. Shares run from 0 to 1.
 */
export type UploadState =
  | { stage: 'idle' }
  | { stage: 'hashing'; share: number }
  | { stage: 'sending'; share: number }
  | { stage: 'storing' }
  | { stage: 'arrived'; upload: string; path: string; token: string | null }
  | { stage: 'refused'; error: ApiError };

/** What a save writing that path presents; null when there is no file there yet. */
export async function tokenNow(place: TaskPlace, path: string): Promise<string | null> {
  try {
    // Read past the query cache, so a file open in the editor keeps the text
    // and the token it was read with.
    return await byPlace(place, {
      workflow: async (at) =>
        (
          await apiClient.GET('/api/v1/workflows/{owner}/{name}/files/{path}', {
            params: { path: { ...at, path } },
          })
        ).data?.token ?? null,
      task: async (at) =>
        (
          await apiClient.GET(
            '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/files/{path}',
            { params: { path: { ...at, path } } },
          )
        ).data?.token ?? null,
    });
  } catch (error) {
    if (toApiError(error).code === 'not_found') return null;
    throw error;
  }
}

/**
 * The token `path` has in its folder as this page last listed it, so a save
 * over a file changed since is refused; as it is now where the page has not.
 */
export async function tokenListed(
  queryClient: QueryClient,
  place: TaskPlace,
  path: string,
): Promise<string | null> {
  const listed = queryClient.getQueryState<TreeEntry[]>(
    treeQuery(place, folderOf(path)).queryKey,
  );
  if (listed?.data === undefined || listed.isInvalidated) return tokenNow(place, path);
  const entry = listed.data.find((found) => found.path === path);
  return entry === undefined ? null : (entry.token ?? tokenNow(place, path));
}

/**
 * Hashes an organiser's file, resumes server-listed parts and waits for
 * verified storage; aborting `signal` stops it and keeps the parts sent.
 */
export async function sendToTask(
  place: TaskPlace,
  file: File,
  path: string,
  onState: (state: UploadState) => void = () => undefined,
  expectedDigest?: string,
  signal?: AbortSignal,
): Promise<string> {
  onState({ stage: 'hashing', share: 0 });
  const sha256 = await hashOf(file, (share) => onState({ stage: 'hashing', share }));
  if (expectedDigest !== undefined && sha256 !== expectedDigest)
    throw new ApiError({
      code: 'invalid_inputs',
      status: 422,
      title: 'Choose the same file to resume this upload',
      detail:
        'This is not the file the upload started with. Choose that file to resume it.',
    });
  onState({ stage: 'sending', share: 0 });
  return uploadInParts(
    place,
    file,
    path,
    sha256,
    (share) => onState({ stage: 'sending', share }),
    () => onState({ stage: 'storing' }),
    signal,
  );
}

/**
 * `start` answers the upload once it has arrived, for the caller to save at
 * once, or null when it did not.
 */
export function useTaskUpload(place: TaskPlace) {
  const [state, setState] = useState<UploadState>({ stage: 'idle' });
  const busy = useRef(false);
  const sending = useRef<AbortController | null>(null);
  // Leaving the page stops sending and waiting; the parts sent stay to resume.
  useEffect(() => () => sending.current?.abort(), []);

  const start = async (
    file: File,
    path: string,
    token?: string | null,
    expectedDigest?: string,
  ): Promise<{ upload: string; path: string; token: string | null } | null> => {
    if (busy.current) return null;
    busy.current = true;
    const controller = new AbortController();
    sending.current = controller;
    try {
      // The token is the one the caller read the file with, or the file's as
      // the upload starts, so a change made meanwhile is a conflict at the save.
      const current = token === undefined ? await tokenNow(place, path) : token;
      const upload = await sendToTask(
        place,
        file,
        path,
        setState,
        expectedDigest,
        controller.signal,
      );
      const arrived = { upload, path, token: current };
      setState({ stage: 'arrived', ...arrived });
      return arrived;
    } catch (error) {
      setState({ stage: 'refused', error: toApiError(error) });
      return null;
    } finally {
      busy.current = false;
    }
  };

  return {
    state,
    start,
    cancel: async (id: string): Promise<boolean> => {
      try {
        await abortPartUpload(place, id);
        return true;
      } catch (error) {
        setState({ stage: 'refused', error: toApiError(error) });
        return false;
      }
    },
    /** Forgets the upload, which is in the task only once saved. */
    reset: () => setState({ stage: 'idle' }),
  };
}
