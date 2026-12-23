import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { $api, queryView } from '@/api/query';
import { isApiError } from '@/api/problem';
import type { Results } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group } from '@/ui/layout';
import { formatDateTime } from '@/lib/time';
import classes from '../shared/organise.module.css';

type Path = { org: string; contest: string; task: string };

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';
const RELEASE = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/results/release';
const HIDE = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/results/hide';

/**
 * Whether a run task's results are released, who released or took them
 * back, and the buttons that ask first. A release or a take-back reads the
 * task again, so what is shown is always the task's own.
 */
export function ResultsControls({ path, manager }: { path: Path; manager: boolean }) {
  const queryClient = useQueryClient();
  const view = queryView($api.useQuery('get', TASK, { params: { path } }));
  if (view.state === 'loading' || view.state === 'error') return null;
  const shown = view.data.results;
  const done = () => {
    void queryClient.invalidateQueries({
      queryKey: $api.queryOptions('get', TASK, { params: { path } }).queryKey,
    });
  };
  return (
    <div className={classes.stack}>
      <BodyText>
        {shown.released ? 'Results are released.' : 'Results are not released.'}
      </BodyText>
      <History history={shown.history} />
      {manager && <Ask path={path} released={shown.released} onDone={done} />}
    </div>
  );
}

function History({ history }: { history: Results['history'] }) {
  if (history.length === 0) return null;
  return (
    <ul aria-label="Results history">
      {history.map((item) => (
        <li key={`${item.action}:${item.at}`}>
          {item.action === 'released' ? 'Released' : 'Taken back'}
          {item.by_name !== null ? ` by ${item.by_name}` : ''} {formatDateTime(item.at)}
        </li>
      ))}
    </ul>
  );
}

function Ask({
  path,
  released,
  onDone,
}: {
  path: Path;
  released: boolean;
  onDone: () => void;
}) {
  const release = $api.useMutation('post', RELEASE);
  const hide = $api.useMutation('post', HIDE);
  // The question keeps what it asked, whatever someone else does meanwhile.
  const [asking, setAsking] = useState<{ takeBack: boolean; words: string } | null>(
    null,
  );
  const [failed, setFailed] = useState<unknown>(null);
  const pending = release.isPending || hide.isPending;
  const run = (takeBack: boolean, confirm: boolean) => {
    setFailed(null);
    (takeBack ? hide : release).mutate(
      { params: { path }, body: { confirm } },
      {
        onSuccess: () => {
          setAsking(null);
          onDone();
        },
        onError: (error) => {
          if (!confirm && isApiError(error) && error.code === 'confirmation_required') {
            setAsking({ takeBack, words: error.detail });
            return;
          }
          setFailed(error);
        },
      },
    );
  };
  const action = nameOf(asking?.takeBack ?? released);
  return (
    <>
      <Group gap="xs">
        <Button
          variant="secondary"
          loading={pending}
          onClick={() => run(released, false)}
        >
          {nameOf(released)}
        </Button>
      </Group>
      {failed !== null && asking === null && (
        <ErrorBlock error={failed} heading={FAILED} />
      )}
      <ConfirmDialog
        opened={asking !== null}
        onClose={() => {
          setAsking(null);
          setFailed(null);
        }}
        title={action}
        confirm={action}
        loading={pending}
        error={failed}
        refused={FAILED}
        onConfirm={() => asking !== null && run(asking.takeBack, true)}
      >
        <BodyText>{asking?.words}</BodyText>
      </ConfirmDialog>
    </>
  );
}

const FAILED = 'Couldn’t change the release';

function nameOf(takeBack: boolean): string {
  return takeBack ? 'Take back' : 'Release results';
}
