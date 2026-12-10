import { useMemo } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { $api, queryView, type QueryView } from '@/api/query';
import { toApiError } from '@/api/problem';
import type {
  ShowHidden,
  ShowHiddenRequest,
  ShowPreview as Preview,
  ShowPreviewRequest,
} from '@/api/types';
import { useSettled } from '@/lib/use-settled';
import { taskPath } from './build-data';
import type { TaskPlace } from '../files/place';
import { showLists, type Moment, type Show } from './scoring-model';

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';

type TaskPath = ReturnType<typeof taskPath>;

/** How long the grid stays still before the preview is asked for again. */
const SETTLE_MS = 400;

/**
 * The server's answer to `route` for the grid's `body`, asked again once the
 * grid stays still and after each save. Settled as text, which stays the
 * same from render to render while the grid does.
 */
function useSettledAsk<Body, Answer>(
  place: TaskPlace,
  name: string,
  body: Body,
  ask: (path: TaskPath, body: Body) => Promise<{ data?: Answer }>,
) {
  const path = taskPath(place);
  const task = $api.useQuery('get', TASK, { params: { path } });
  const asked = useSettled(JSON.stringify(body), SETTLE_MS);
  const sent = useMemo(() => JSON.parse(asked) as Body, [asked]);
  const answer = useQuery({
    queryKey: [name, path, task.data?.head, sent],
    queryFn: async (): Promise<Answer> => {
      const { data } = await ask(path, sent);
      if (data === undefined) throw new Error('The server gave no answer.');
      return data;
    },
    enabled: task.data !== undefined,
    placeholderData: keepPreviousData,
    retry: false,
  });
  return { task, answer };
}

/**
 * A made-up graded submission of the saved draft, with the grid's show, as
 * an entrant would read it at a moment.
 */
export function useShowPreview(
  place: TaskPlace,
  show: Show,
  moment: Moment,
): QueryView<Preview> {
  const body: ShowPreviewRequest = { show: showLists(show) ?? {}, moment };
  const { task, answer } = useSettledAsk(place, 'show-preview', body, (path, sent) =>
    apiClient.POST(`${TASK}/show-preview`, { params: { path }, body: sent }),
  );
  if (task.isError) {
    return {
      state: 'error',
      error: toApiError(task.error),
      retry: () => void task.refetch(),
    };
  }
  return queryView(answer);
}

/**
 * What the grid's show would hide of what entrants are shown now, the
 * question the save asks; none until the server answers, or while the
 * draft does not read.
 */
export function useShowHidden(place: TaskPlace, show: Show): ShowHidden | undefined {
  const body: ShowHiddenRequest = { show: showLists(show) ?? {} };
  const { answer } = useSettledAsk(place, 'show-hidden', body, (path, sent) =>
    apiClient.POST(`${TASK}/show-hidden`, { params: { path }, body: sent }),
  );
  return answer.isError ? undefined : answer.data;
}
