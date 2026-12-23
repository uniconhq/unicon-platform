import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { $api, queryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { PageLink } from '@/ui/PageLink';
import { Loaded } from '@/ui/feedback/Loaded';
import { taskCardPath } from '@/lib/sections';
import { CreateButton } from '../../shared/Create';
import { settingsQuery } from '../../shared/place';
import { STANDINGS } from '../../shared/task-titles';
import { WorkflowPicker } from '../../task/cards/WorkflowPicker';
import { useWorkflowList } from '../../workflow/queries';
import classes from '../contest.module.css';

export const TASKS = '/api/v1/orgs/{org}/contests/{contest}/tasks';
const TASK = `${TASKS}/{task}` as const;

type Contest = { org: string; contest: string };

/** A task made, whose workflow could not be set to the one chosen. */
export type Unstarted = { task: string; workflow: string };

/** The task's first save, naming the workflow it runs. */
async function setWorkflow(
  path: Contest & { task: string },
  workflow: string,
): Promise<void> {
  const { data: read } = await apiClient.GET(`${TASK}/request`, { params: { path } });
  if (read === undefined) throw new Error('The new task’s request could not be read.');
  await apiClient.POST(`${TASK}/save`, {
    params: { path },
    body: {
      changes: [],
      request: { request: { ...read.request, workflow }, token: read.token },
      confirm: false,
      keep_as_draft: false,
    },
  });
}

/**
 * The task is created naming no workflow, then its first save names the one
 * chosen here. One it could not be set to is told to `onUnstarted`, to be
 * said beside the list, as the task is made all the same.
 */
export function NewTask({
  path,
  onUnstarted,
}: {
  path: Contest;
  onUnstarted: (unstarted: Unstarted | null) => void;
}) {
  const queryClient = useQueryClient();
  const workflows = queryView(useWorkflowList());
  const [workflow, setChosen] = useState('');
  const [starting, setStarting] = useState(false);
  const create = $api.useMutation('post', TASKS, {
    onSuccess: () =>
      Promise.all(
        [
          $api.queryOptions('get', STANDINGS, { params: { path } }),
          $api.queryOptions('get', TASKS, { params: { path } }),
          // The status card reads there what keeps the contest from opening.
          settingsQuery({ kind: 'contest', ...path }),
        ].map(({ queryKey }) => queryClient.invalidateQueries({ queryKey })),
      ),
  });

  return (
    <CreateButton
      openLabel="New task"
      second={{
        label: 'Title',
        description: 'Shown on the task’s pages. Left empty, its name is shown.',
      }}
      submitLabel="Create task"
      pending={create.isPending || starting}
      error={create.error}
      onOpen={() => {
        create.reset();
        setChosen('');
        onUnstarted(null);
      }}
      onSubmit={async (name, title) => {
        await create.mutateAsync({
          params: { path },
          body: { name, title: title === '' ? null : title },
        });
        if (workflow === '') return;
        setStarting(true);
        try {
          await setWorkflow({ ...path, task: name }, workflow);
        } catch {
          onUnstarted({ task: name, workflow });
        } finally {
          setStarting(false);
        }
      }}
    >
      <Loaded view={workflows} rows={3}>
        {(items) => (
          <WorkflowPicker value={workflow} items={items} onChange={setChosen} />
        )}
      </Loaded>
    </CreateButton>
  );
}

export function UnstartedNote({
  path: { org, contest },
  unstarted: { task, workflow },
}: {
  path: Contest;
  unstarted: Unstarted;
}) {
  return (
    <div className={classes.panel} role="alert">
      <BodyText>
        {task} was created, but its workflow could not be set to {workflow}. Choose its
        workflow on{' '}
        <PageLink to={taskCardPath(org, contest, task, 'workflow')}>its page</PageLink>.
      </BodyText>
    </div>
  );
}
