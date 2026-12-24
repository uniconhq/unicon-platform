import { useMemo, useReducer, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { $api } from '@/api/query';
import type { WorkflowDraft } from '@/api/schema';
import type { SaveChange } from '@/api/types';
import type { WorkflowPlace } from '../../shared/place';
import { useSave } from '../../shared/use-save';
import { same, type Values } from '../../shared/values';
import { readWorkflow } from '../model';
import { draftQuery } from './draft-query';
import { fileSources, stagedPaths, treesKey, useSavedPaths } from './files';
import type { LostUpload, Staging } from './staged-upload';

type History = { past: Values[]; present: Values; future: Values[] };
type Action =
  { kind: 'edited'; values: Values } | { kind: 'undone' } | { kind: 'redone' };

function history(state: History, action: Action): History {
  const { past, present, future } = state;
  switch (action.kind) {
    case 'edited':
      return same(action.values, present)
        ? state
        : { past: [...past, present], present: action.values, future: [] };
    case 'undone': {
      const last = past.at(-1);
      return last === undefined
        ? state
        : { past: past.slice(0, -1), present: last, future: [present, ...future] };
    }
    case 'redone': {
      const [next, ...rest] = future;
      return next === undefined
        ? state
        : { past: [...past, present], present: next, future: rest };
    }
  }
}

/** The draft and the files changed with it, over the draft read at `token`. */
type DraftBody = { request: Values; token: string | null; changes: SaveChange[] };

export type Draft = ReturnType<typeof useWorkflowDraft>;

/**
 * A workflow's draft as the editor has it: the request, each edit of it kept
 * for undo and redo; the files waiting to be saved with it; and its save.
 */
export function useWorkflowDraft(owner: string, name: string, read: WorkflowDraft) {
  const [{ past, present: values, future }, dispatch] = useReducer(
    history,
    read.request,
    (present): History => ({ past: [], present, future: [] }),
  );
  const [saved, setSaved] = useState(read);
  const [changes, setChanges] = useState<SaveChange[]>([]);
  const [uploading, setUploading] = useState(false);
  const [lost, setLost] = useState<LostUpload | null>(null);
  /** The version just made of it, until the next change. */
  const [published, setPublished] = useState<string | null>(null);

  const place: WorkflowPlace = { kind: 'workflow', owner, name };
  const savedPaths = useSavedPaths(place);
  const paths = useMemo(
    () => stagedPaths(savedPaths.data ?? [], changes),
    [savedPaths.data, changes],
  );
  const workflow = useMemo(() => readWorkflow(values), [values]);
  const changed = useMemo(() => !same(values, saved.request), [values, saved.request]);

  const queryClient = useQueryClient();
  const write = $api.useMutation('put', '/api/v1/workflows/{owner}/{name}/draft');
  const save = useSave({
    write: ({ changes: files, ...body }: DraftBody) =>
      write.mutateAsync({
        params: { path: { owner, name } },
        body: { ...body, ...(files.length === 0 ? {} : { changes: files }) },
      }),
    after: async (written, sent) => {
      setSaved({ ...written, request: sent.request });
      setChanges([]);
      queryClient.setQueryData(draftQuery(owner, name).queryKey, written);
      await queryClient.invalidateQueries({ queryKey: treesKey(place) });
    },
  });

  /**
   * `of` is the draft `version` was made of. Making one may write the draft's
   * file again, the same draft under a new token, which the next save needs. A
   * draft somebody else saved since is not taken, so the next save meets it.
   */
  const onPublished = async (version: string, of: WorkflowDraft) => {
    const now = await queryClient
      .query({ ...draftQuery(owner, name), staleTime: 0 })
      .catch(() => null);
    if (now !== null && same(now.request, of.request)) setSaved(now);
    setPublished(version);
  };

  const staging: Staging = {
    place,
    changes,
    onChange: (update) => {
      setChanges(update);
      setPublished(null);
    },
    onBusy: (busy) => {
      setUploading(busy);
      if (busy) setLost(null);
    },
    onLost: setLost,
    disabled: uploading || save.busy,
  };

  return {
    values,
    workflow,
    /** Applies one edit, and gives what the request becomes. */
    edit: (apply: (values: Values) => Values): Values => {
      const next = apply(values);
      setPublished(null);
      dispatch({ kind: 'edited', values: next });
      return next;
    },
    undo: past.length === 0 ? null : () => dispatch({ kind: 'undone' }),
    redo: future.length === 0 ? null : () => dispatch({ kind: 'redone' }),
    saved,
    savedPaths,
    /** Every path a step could read, once the saved ones are read. */
    paths: savedPaths.data === undefined ? undefined : paths,
    files: useMemo(() => fileSources(paths), [paths]),
    staging,
    uploading,
    /** The last upload, when it failed with its drawer closed. */
    lost,
    dirty: changed || changes.length > 0 || uploading,
    save,
    write: () => save.send({ request: values, token: saved.token, changes }),
    published,
    onPublished,
  };
}
