import { apiClient } from '@/api/client';
import { copyOf } from '../forms/values';

/** The workflow a new task should run, empty until one is chosen. */
export type Kind = { workflow: string };

export const FIRST_KIND: Kind = { workflow: '' };

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';

/** A task just made, set to run `workflow` by a first save naming it. */
export async function startOn(
  where: { org: string; contest: string; task: string },
  workflow: string,
): Promise<void> {
  const { data: read } = await apiClient.GET(`${TASK}/request`, {
    params: { path: where },
  });
  if (read === undefined) throw new Error('The new task’s request could not be read.');
  const values = copyOf(read.request);
  values['workflow'] = workflow;
  await apiClient.POST(`${TASK}/save`, {
    params: { path: where },
    body: {
      changes: [],
      request: { request: values, token: read.token },
      confirm: false,
      keep_as_draft: false,
    },
  });
}
