import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { isApiError } from '@/api/problem';
import type { FreezeState } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { formatDateTime, serverNow } from '@/lib/time';
import { readWhile } from '@/lib/unfinished';
import { usePlaceMay } from '../shared/may';
import classes from '../shared/organise.module.css';

type Path = { org: string; contest: string };

const FREEZE = '/api/v1/orgs/{org}/contests/{contest}/freeze';
const END = '/api/v1/orgs/{org}/contests/{contest}/freeze/end';
const FAILED = 'Couldn’t change the freeze';

export function FreezeLine({ path }: { path: Path }) {
  const view = queryView(
    $api.useQuery(
      'get',
      FREEZE,
      { params: { path } },
      { refetchInterval: ({ state }) => readWhile(isToChange(state.data)) },
    ),
  );
  const manager = usePlaceMay({ kind: 'contest', ...path }).manage;
  if (view.state === 'loading') return null;
  if (view.state === 'error')
    return <ErrorBlock error={view.error} onRetry={view.retry} compact />;
  const freeze = view.data;
  if (freeze.from === null) return <BodyText>No freeze.</BodyText>;
  return (
    <div className={classes.stack}>
      <BodyText>{freezeWords({ ...freeze, from: freeze.from }, serverNow())}</BodyText>
      {manager && freeze.active && <EndFreeze path={path} />}
    </div>
  );
}

/** A freeze begins, and may end, by the clock alone, which no live update tells of. */
function isToChange(freeze: FreezeState | undefined): boolean {
  if (freeze === undefined || freeze.from === null || freeze.ended_at !== null)
    return false;
  return !isOver(freeze, serverNow());
}

/** Past the time it was set to end, not ended early by a manager. */
function isOver({ active, until }: FreezeState, now: Date): boolean {
  return !active && until !== null && until !== 'organisers' && new Date(until) <= now;
}

function freezeWords(freeze: FreezeState & { from: string }, now: Date): string {
  const passed = (time: string) => new Date(time) <= now;
  const { from, until, ended_at: early, ended_by_name: by } = freeze;
  if (early !== null)
    return `The freeze ended ${formatDateTime(early)}${by === null ? '' : `, by ${by}`}.`;
  const timed = until !== null && until !== 'organisers';
  if (timed && isOver(freeze, now)) return `The freeze ended ${formatDateTime(until)}.`;
  const begun = freeze.active || passed(from);
  return `${begun ? 'Frozen since' : 'Will freeze on'} ${formatDateTime(from)}, until ${timed ? formatDateTime(until) : 'a manager ends it'}.`;
}

function EndFreeze({ path }: { path: Path }) {
  const queryClient = useQueryClient();
  const end = $api.useMutation('post', END);
  const [asking, setAsking] = useState<string | null>(null);
  const [failed, setFailed] = useState<unknown>(null);
  const run = (confirm: boolean) => {
    setFailed(null);
    end.mutate(
      { params: { path }, body: { confirm } },
      {
        onSuccess: () => {
          setAsking(null);
          void queryClient.invalidateQueries({
            queryKey: $api.queryOptions('get', FREEZE, { params: { path } }).queryKey,
          });
        },
        onError: (error) => {
          if (!confirm && isApiError(error) && error.code === 'confirmation_required') {
            setAsking(error.detail);
            return;
          }
          setFailed(error);
        },
      },
    );
  };
  return (
    <>
      <Button variant="secondary" loading={end.isPending} onClick={() => run(false)}>
        End the freeze now
      </Button>
      {failed !== null && asking === null && (
        <ErrorBlock error={failed} compact heading={FAILED} />
      )}
      <ConfirmDialog
        opened={asking !== null}
        onClose={() => {
          setAsking(null);
          setFailed(null);
        }}
        title="End the freeze now"
        confirm="End the freeze now"
        loading={end.isPending}
        error={failed}
        refused={FAILED}
        onConfirm={() => run(true)}
      >
        <BodyText>{asking}</BodyText>
      </ConfirmDialog>
    </>
  );
}
