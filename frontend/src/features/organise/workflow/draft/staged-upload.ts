import { useEffect, useRef, useState } from 'react';
import { toApiError, type ApiError } from '@/api/problem';
import type { TreeEntry } from '@/api/schema';
import type { SaveChange } from '@/api/types';
import type { WorkflowPlace } from '../../shared/place';
import { sendToTask, tokenNow, type UploadState } from '../../shared/use-task-upload';

export type LostUpload = { path: string; error: ApiError };

/** `onChange` sees the list as it is then, so two uploads never overwrite each other. */
export type Staging = {
  place: WorkflowPlace;
  changes: SaveChange[];
  onChange: (update: (current: SaveChange[]) => SaveChange[]) => void;
  onBusy: (busy: boolean) => void;
  /** An upload failed once what it was started from had gone. */
  onLost: (lost: LostUpload) => void;
  disabled: boolean;
};

/** Replaces one at the same path and keeps its token. */
export function staged(current: SaveChange[], change: SaveChange): SaveChange[] {
  const at = current.findIndex((found) => found.path === change.path);
  if (at < 0) return [...current, change];
  return current.map((found, place) =>
    place === at ? { ...change, token: found.token } : found,
  );
}

/** Returns null when a file failed or uploads are locked. */
export function useStagedUpload({
  place,
  changes,
  onChange,
  onBusy,
  onLost,
  disabled,
}: Staging) {
  const [state, setState] = useState<UploadState>({ stage: 'idle' });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const shown = useRef(true);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);

  const upload = async (
    files: File[],
    pathOf: (file: File) => string,
    replacing?: TreeEntry,
    expectedDigest?: string,
  ): Promise<string[] | null> => {
    if (disabled || busy || files.length === 0) return null;
    setBusy(true);
    onBusy(true);
    setError(null);
    const paths: string[] = [];
    let path = '';
    try {
      for (const file of files) {
        path = pathOf(file);
        const at = path;
        const before = changes.find((change) => change.path === at);
        const token =
          before !== undefined
            ? before.token
            : replacing !== undefined
              ? replacing.token
              : await tokenNow(place, path);
        const id = await sendToTask(place, file, path, setState, expectedDigest);
        const change: SaveChange = {
          path,
          token,
          upload: id,
          encoding: 'utf-8',
          remove: false,
        };
        paths.push(path);
        // A later failed file keeps the earlier uploads ready to save.
        onChange((current) => staged(current, change));
      }
      setState({ stage: 'idle' });
      return paths;
    } catch (caught) {
      const failed = toApiError(caught);
      setError(failed);
      if (!shown.current) onLost({ path, error: failed });
      return null;
    } finally {
      setBusy(false);
      onBusy(false);
    }
  };
  return { upload, state, error, busy };
}

export type StagedUpload = ReturnType<typeof useStagedUpload>;
