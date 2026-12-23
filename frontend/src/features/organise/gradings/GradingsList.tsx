import { useState, type ReactNode } from 'react';
import { queryView } from '@/api/query';
import type { FeedEntry, Rejudged } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { FeedTable, type RowActions } from './FeedTable';
import { AskingDialog, AttemptActions, RejudgeOutcome } from './FeedActions';
import { titleOf } from './feed';
import type { Gradings } from './pages';
import { counted } from '@/lib/counted';
import { useGradingActions, type Asking } from './use-grading-actions';

type ContestPath = { org: string; contest: string };

/**
 * Where a Rejudge is offered: for one task, with the button's own words when
 * not its title; or, on the contest's gradings, for whichever of `tasks` the
 * manager chooses in its confirmation, `task` chosen to begin with. Each
 * task is one the server says the caller manages.
 */
export type RejudgeOffer =
  { task: string; button?: string } | { tasks: string[]; task: string | null };

/**
 * Gradings as the contest's feed and a task's page both show them. A manager
 * of a row's task gets its latest attempt's actions and Rejudge; an observer
 * reads the table alone.
 */
export function GradingsList({
  path,
  gradings,
  total,
  showTask,
  rejudge,
  empty,
  footer,
}: {
  path: ContestPath;
  gradings: Gradings;
  /** How many there are in all, where that is known. */
  total?: number;
  /** False where every row is of one task. */
  showTask: boolean;
  rejudge: RejudgeOffer | null;
  empty: string;
  footer?: (entries: FeedEntry[]) => ReactNode;
}) {
  const view = queryView(gradings);
  const actions = useGradingActions(path);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [rejudged, setRejudged] = useState<{
    title: string;
    rejudged: Rejudged;
  } | null>(null);

  const entries = view.state === 'ready' ? view.data : [];
  const titleFor = (task: string) =>
    titleOf(task, entries.find((entry) => entry.task === task)?.label ?? null);

  const ask = (next: Asking | null) => {
    actions.dismiss();
    setAsking(next);
  };

  const confirm = async () => {
    if (asking === null) return;
    const done = await actions.run(asking);
    if (!done.ok) return;
    if (done.value !== null && asking.kind === 'rejudge')
      setRejudged({ title: asking.title, rejudged: done.value });
    setAsking(null);
  };

  const rowActions: RowActions | null = entries.some((entry) => entry.may_manage)
    ? (entry, name) =>
        entry.may_manage && entry.task !== null ? (
          <AttemptActions task={entry.task} entry={entry} name={name} onAsk={ask} />
        ) : null
    : null;

  /** The Rejudge button's words and what it asks, or null where none is offered. */
  const offer = ((): { words: string; asking: Asking } | null => {
    if (rejudge === null) return null;
    if ('tasks' in rejudge) {
      const choose = rejudge.tasks.map((task) => ({
        value: task,
        label: titleFor(task),
      }));
      if (choose.length === 0) return null;
      const first =
        rejudge.task !== null && choose.some((task) => task.value === rejudge.task)
          ? rejudge.task
          : '';
      return {
        words: 'Rejudge a task',
        asking: {
          kind: 'rejudge',
          task: first,
          title: first === '' ? '' : titleFor(first),
          choose,
        },
      };
    }
    return {
      words: rejudge.button ?? `Rejudge ${titleFor(rejudge.task)}`,
      asking: { kind: 'rejudge', task: rejudge.task, title: titleFor(rejudge.task) },
    };
  })();

  return (
    <>
      {offer !== null && (
        <Group gap={6} align="stretch">
          <Button
            size="xs"
            variant="secondary"
            onClick={() => {
              setRejudged(null);
              ask(offer.asking);
            }}
          >
            {offer.words}
          </Button>
        </Group>
      )}
      {rejudged !== null && (
        <RejudgeOutcome
          path={path}
          title={rejudged.title}
          rejudged={rejudged.rejudged}
        />
      )}
      <Loaded view={view} rows={4}>
        {(entries) =>
          entries.length === 0 ? (
            <BodyText>{empty}</BodyText>
          ) : (
            <>
              <FeedTable
                path={path}
                entries={entries}
                showTask={showTask}
                actions={rowActions}
              />
              {footer?.(entries)}
              <ShowMore gradings={gradings} shown={entries.length} total={total} />
            </>
          )
        }
      </Loaded>
      <AskingDialog
        asking={asking}
        pending={actions.pending}
        error={actions.error}
        onChange={setAsking}
        onConfirm={() => void confirm()}
        onClose={() => ask(null)}
      />
    </>
  );
}

function ShowMore({
  gradings,
  shown,
  total,
}: {
  gradings: Gradings;
  shown: number;
  total?: number;
}) {
  if (!gradings.hasNextPage) return null;
  return (
    <>
      {total !== undefined && (
        <BodyText tone="secondary">
          The newest {shown} of {counted(total, 'grading')}.
        </BodyText>
      )}
      {gradings.isFetchNextPageError && <ErrorBlock error={gradings.error} compact />}
      <Group gap={8}>
        <Button
          size="xs"
          variant="secondary"
          loading={gradings.isFetchingNextPage}
          onClick={() => void gradings.fetchNextPage()}
        >
          Show more
        </Button>
      </Group>
    </>
  );
}
