import { useRef } from 'react';
import { QueryObserver, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { isTransient, toApiError } from '@/api/problem';
import type { DefinitionError, Draft, Preparation, Published } from '@/api/schema';
import type { SaveChange, SaveResult } from '@/api/types';
import { partUploadsQuery } from '@/api/upload/parts';
import { lastPart } from '@/lib/last-part';
import {
  fileQuery,
  taskParams,
  taskRequestQuery,
  useReadAfterWrite,
  type TaskPlace,
} from '../shared/place';
import { useSave, type Answer, type Save, type Sending } from '../shared/use-save';
import { sendToTask, tokenNow } from '../shared/use-task-upload';
import { same, type Values } from '../shared/values';
import type { TaskValues } from './task-values';
import { preparationQuery } from './preparation';
import { fileChanges, type PlannedChange, type Source } from './files/planned';

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';

/** The task's request changed, over what it said when it was `read` at `token`. */
export type RequestChange = { request: Values; read: Values; token: string };

/**
 * One save of the task: its request as a form changed it, read at a token,
 * when it changed, and every file written or taken out, in one save, so one
 * publication and, while the contest runs, one confirmation.
 */
export type Attempt = {
  request?: RequestChange | null;
  planned: PlannedChange[];
  /** What the cards held when they made it, for them to go on from once it is through. */
  cards?: TaskValues;
};

/** What the task's save sends: an attempt, or the task as it was at a version. */
type Sent = Attempt | { restore: string };

/** A save written as a draft and not published, and why its packages did not get that far. */
export type Unprepared =
  | { unprepared: 'refused'; reason: string | null; errors: DefinitionError[] }
  | { unprepared: 'replaced' }
  | { unprepared: 'unread'; reason: string };

type Saved = Published | Draft | Unprepared;

/** What a save published once its packages were ready, or why it published nothing. */
function prepared(
  queryClient: QueryClient,
  place: TaskPlace,
  id: string,
  signal: AbortSignal,
): Promise<Published | Unprepared> {
  signal.throwIfAborted();
  return new Promise((done, left) => {
    const watched = new QueryObserver(queryClient, preparationQuery(place));
    const stop = watched.subscribe(({ data, error, fetchStatus }) => {
      if (fetchStatus !== 'idle') return;
      const ended = endOf(id, data, error);
      if (ended === null) return;
      stop();
      done(ended);
    });
    signal.addEventListener('abort', () => {
      stop();
      left(new Error('No longer waited for.'));
    });
  });
}

/** How the preparation `id` ended, as last read, or null while it goes on. */
function endOf(
  id: string,
  data: Preparation | null | undefined,
  error: unknown,
): Published | Unprepared | null {
  if (error !== null)
    return isTransient(error)
      ? null
      : { unprepared: 'unread', reason: toApiError(error).message };
  if (data === undefined) return null;
  if (data?.id !== id) return { unprepared: 'replaced' };
  const { status, reason, errors, result } = data;
  if (status === 'refused') return { unprepared: 'refused', reason, errors };
  return status === 'ready' ? result : null;
}

/**
 * The one save of a task, whatever changes it: the cards, the statement and
 * its pictures, an upload, the title, or a version restored. Larger files go
 * through the upload door first, once: a save sent again reuses them.
 * `onSaved` hears what each save the server wrote had sent, once what it
 * changed is read again. A save that prepares packages is written first and
 * published later, so it is heard of before it is published.
 */
export function useTaskSave(
  place: TaskPlace,
  onSaved: (attempt: Attempt) => void = () => undefined,
) {
  const queryClient = useQueryClient();
  const readAgain = useReadAfterWrite(place);
  const uploads = useRef(new Map<string, { source: Source; id: string }>());

  /** Each file as the save takes it, the larger ones sent first. */
  const changesOf = async (
    planned: PlannedChange[],
    report: Sending['report'],
  ): Promise<SaveChange[]> => {
    const of = planned.filter(
      (change) => 'source' in change && !('remove' in change),
    ).length;
    let sent = 0;
    if (of > 0) report({ stage: 'sending', sent, of });
    const changes = await fileChanges(planned, async (path, source) => {
      let upload = uploads.current.get(path);
      if (upload?.source !== source) {
        const blob = await source.read();
        const file = blob instanceof File ? blob : new File([blob], lastPart(path));
        upload = { source, id: await sendToTask(place, file, path) };
        uploads.current.set(path, upload);
      }
      sent += 1;
      report({ stage: 'sending', sent, of });
      return upload.id;
    });
    report({ stage: 'saving' });
    return changes;
  };

  const post = async (
    sent: Sent,
    answer: Answer,
    report: Sending['report'],
  ): Promise<SaveResult> => {
    const params = { path: taskParams(place) };
    const flags = { confirm: false, keep_as_draft: false, ...answer };
    const { data } =
      'restore' in sent
        ? await apiClient.POST(`${TASK}/restore`, {
            params,
            body: { version: sent.restore, ...flags },
          })
        : await apiClient.POST(`${TASK}/save`, {
            params,
            body: {
              changes: await changesOf(sent.planned, report),
              ...(sent.request
                ? {
                    request: {
                      request: sent.request.request,
                      token: sent.request.token,
                    },
                  }
                : {}),
              ...flags,
            },
          });
    if (data === undefined) throw new Error('The save got no answer. Try again.');
    uploads.current.clear();
    return data;
  };

  /** The request's token now, or null when what it says has changed too. */
  const requestTokenNow = async ({ read }: RequestChange): Promise<string | null> => {
    const now = await queryClient.query({ ...taskRequestQuery(place), staleTime: 0 });
    return same(read, now.request) ? now.token : null;
  };

  /**
   * Sent again when the request's token alone has moved: an earlier save
   * publishes on its own once its packages are ready, which writes the task's
   * files again with nobody having changed what the request says.
   */
  const postOver: typeof post = async (sent, answer, report) => {
    try {
      return await post(sent, answer, report);
    } catch (caught) {
      if (toApiError(caught).code !== 'conflict' || 'restore' in sent || !sent.request)
        throw caught;
      const { request } = sent;
      const token = await requestTokenNow(request).catch(() => null);
      if (token === null || token === request.token) throw caught;
      return await post({ ...sent, request: { ...request, token } }, answer, report);
    }
  };

  const heard = useRef<Sent>(null);
  const goOn = async (sent: Sent) => {
    const attempt = 'restore' in sent ? { planned: [] } : sent;
    await readAgain([
      // A stored upload the save wrote is no longer open.
      partUploadsQuery(place).queryKey,
      preparationQuery(place).queryKey,
      ...attempt.planned.map((change) => fileQuery(place, change.path).queryKey),
    ]);
    if (heard.current === sent) return;
    heard.current = sent;
    onSaved(attempt);
  };

  const save = useSave<Sent, Saved>({
    write: async (sent, { answer, report, written, signal }) => {
      const result = await postOver(sent, answer, report);
      if (!('preparation' in result)) return result;
      await written(() => goOn(sent));
      return await prepared(queryClient, place, result.preparation, signal);
    },
    after: (_, sent) => goOn(sent),
    movedOf: async (sent) => {
      if ('restore' in sent) return [];
      if (sent.request && (await requestTokenNow(sent.request)) === null) return [];
      const files = await Promise.all(
        sent.planned.map(async ({ path, token }) => {
          const now = await tokenNow(place, path);
          return now === token ? [] : [{ path, now }];
        }),
      );
      return files.flat();
    },
  });

  return {
    ...save,
    place,
    /** The task as it was at `version`, saved again as a new save. */
    restore: (version: string) => void save.send({ restore: version }),
  };
}

export type TaskSave = Save<Sent, Saved> & {
  place: TaskPlace;
  restore: (version: string) => void;
};

/** What the last save sent once the server has written it, published or not yet, or null. */
export function writtenBy(state: TaskSave['state']): Attempt | null {
  if (state.stage !== 'saved' && state.stage !== 'preparing') return null;
  return 'restore' in state.body ? null : state.body;
}
