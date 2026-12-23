import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import type { ApiError } from '@/api/problem';
import { $api, queryView, type QueryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { ListCard } from '@/ui/ListCard';
import { PageLink } from '@/ui/PageLink';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { taskPath } from '@/lib/organiser-paths';
import { DefinitionErrors } from '../../shared/DefinitionErrors';
import { definitionErrorsOf } from '../../shared/refusals';
import { usePlaceMay } from '../../shared/may';
import { contestPlaceOf } from '../../shared/opened-field';
import { viewFilePath } from '../../shared/contest-places';
import { STANDINGS } from '../../shared/task-titles';
import { NewTask, TASKS, UnstartedNote, type Unstarted } from './NewTask';
import { TaskList } from './TaskList';
import { UnlistedTasks } from './UnlistedTasks';
import classes from '../contest.module.css';
import shared from '../../shared/organise.module.css';

function UnreadableSettings({
  org,
  contest,
  error,
}: {
  org: string;
  contest: string;
  error: ApiError;
}) {
  const problems = definitionErrorsOf(error);
  return (
    <div className={classes.panel} role="alert">
      <BodyText>The contest&apos;s settings cannot be read</BodyText>
      <BodyText tone="secondary">
        Each task&apos;s timeline comes from the contest&apos;s settings, which have
        problems. Fix each problem where it is listed, or fix them as text in{' '}
        <PageLink to={viewFilePath(org, contest)}>the stored settings</PageLink>.
      </BodyText>
      {problems.length > 0 ? (
        <DefinitionErrors errors={problems} placeOf={contestPlaceOf(org, contest)} />
      ) : (
        error.detail !== undefined && (
          <BodyText tone="secondary">{error.detail}</BodyText>
        )
      )}
    </div>
  );
}

/**
 * The card until the tasks are read. While the settings cannot be, it lists
 * the tasks by name alone, so the way to each still works while they are fixed.
 */
function UnreadTasks({
  org,
  contest,
  view,
  notice,
  action,
}: {
  org: string;
  contest: string;
  view: Exclude<QueryView<unknown>, { state: 'ready' }>;
  notice: ReactNode;
  action: ReactNode;
}) {
  const unreadable = view.state === 'error' && view.error.code === 'invalid_definition';
  const names = queryView(
    $api.useQuery(
      'get',
      TASKS,
      { params: { path: { org, contest } } },
      { enabled: unreadable },
    ),
  );
  const tasks = names.state === 'ready' ? names.data : [];
  const loading = view.state === 'loading' || (unreadable && names.state === 'loading');
  return (
    <ListCard
      title="Tasks"
      rows={tasks.map(({ name }) => ({
        key: name,
        to: taskPath(org, contest, name),
        name,
        text: name,
      }))}
      empty="No tasks yet."
      notice={
        notice ??
        (view.state === 'loading' ? undefined : unreadable ? (
          <UnreadableSettings org={org} contest={contest} error={view.error} />
        ) : (
          <ErrorBlock error={view.error} onRetry={view.retry} />
        ))
      }
      body={
        loading ? <PageSkeleton rows={3} /> : tasks.length === 0 ? <></> : undefined
      }
      action={unreadable ? action : undefined}
    />
  );
}

/** A contest's tasks as a list card, scrolled to when a link asks for it. */
export function ContestTasks({ org, contest }: { org: string; contest: string }) {
  const path = { org, contest };
  const manages = usePlaceMay({ kind: 'contest', ...path }).manage;
  const view = queryView(
    $api.useQuery(
      'get',
      STANDINGS,
      { params: { path } },
      // A save on the task's own page moves its state; read it again on the way back.
      { staleTime: 0 },
    ),
  );
  const [unstarted, setUnstarted] = useState<Unstarted | null>(null);
  const [search] = useSearchParams();
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (search.get('part') === 'tasks')
      card.current?.scrollIntoView({ block: 'start' });
  }, [search]);

  const beside = {
    ...path,
    action: manages ? <NewTask path={path} onUnstarted={setUnstarted} /> : undefined,
    notice:
      unstarted === null ? undefined : (
        <UnstartedNote path={path} unstarted={unstarted} />
      ),
  };
  return (
    <div ref={card} className={shared.stack}>
      {view.state === 'ready' ? (
        <>
          <TaskList {...beside} standings={view.data} />
          {manages && <UnlistedTasks {...path} />}
        </>
      ) : (
        <UnreadTasks {...beside} view={view} />
      )}
    </div>
  );
}
