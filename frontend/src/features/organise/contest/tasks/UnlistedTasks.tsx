import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import type { UnlistedTask } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { PageLink } from '@/ui/PageLink';
import { SectionTitle } from '@/ui/SectionTitle';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { counted } from '@/lib/counted';
import { viewFilePath } from '../../shared/contest-places';
import { unlistedTasksQuery } from '../../shared/place';
import shared from '../../shared/organise.module.css';

const TITLE = 'Tasks not in the settings';

type Contest = { org: string; contest: string };

function Unlisted({
  path,
  task: { task, submissions },
  onRemove,
}: {
  path: Contest;
  task: UnlistedTask;
  onRemove: () => void;
}) {
  return (
    <li>
      <BodyText>{task.name}</BodyText>
      {submissions === 0 ? (
        <Button
          size="xs"
          variant="danger"
          label={`Remove ${task.name}`}
          onClick={onRemove}
        >
          Remove
        </Button>
      ) : (
        <BodyText tone="secondary">
          It has {counted(submissions, 'submission')}, so it cannot be removed. To list
          it again, add <code>- id: {task.name}</code> under <code>tasks</code> in{' '}
          <PageLink to={viewFilePath(path.org, path.contest)}>
            the stored settings
          </PageLink>
          .
        </BodyText>
      )}
    </li>
  );
}

/** Shown to a manager, who alone may remove one, and only when there are any. */
export function UnlistedTasks({ org, contest }: Contest) {
  const path = { org, contest };
  const queryClient = useQueryClient();
  const unlisted = unlistedTasksQuery({ kind: 'contest', ...path });
  const view = queryView(useQuery(unlisted));
  const [asked, setAsked] = useState<string | null>(null);
  const remove = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/take-out',
    {
      onSuccess: () => setAsked(null),
      // A refusal can mean that the list is no longer as it was read.
      onSettled: () => queryClient.invalidateQueries({ queryKey: unlisted.queryKey }),
    },
  );

  const tasks = view.state === 'ready' ? view.data : [];
  if (view.state !== 'error' && tasks.length === 0) return null;
  return (
    <Card>
      <section className={shared.stack} aria-label={TITLE}>
        <SectionTitle>{TITLE}</SectionTitle>
        {view.state === 'error' ? (
          <ErrorBlock error={view.error} compact onRetry={view.retry} />
        ) : (
          <BodyText tone="secondary">
            Taking each of these out stopped halfway, or its entry was deleted from the
            contest’s settings.
          </BodyText>
        )}
        {tasks.length > 0 && (
          <ul className={shared.list}>
            {tasks.map((task) => (
              <Unlisted
                key={task.task.name}
                path={path}
                task={task}
                onRemove={() => {
                  remove.reset();
                  setAsked(task.task.name);
                }}
              />
            ))}
          </ul>
        )}
      </section>
      {asked !== null && (
        <ConfirmDialog
          opened
          onClose={() => setAsked(null)}
          title={`Remove ${asked}?`}
          confirm="Remove it"
          variant="danger"
          loading={remove.isPending}
          error={remove.error}
          refused="Couldn’t remove it"
          onConfirm={() =>
            remove.mutate({
              params: { path: { ...path, task: asked } },
              body: { confirmed: 'remove' },
            })
          }
        >
          <BodyText>
            This deletes the task and its files for good. It cannot be undone.
          </BodyText>
        </ConfirmDialog>
      )}
    </Card>
  );
}
