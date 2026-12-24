import { useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { $api } from '@/api/query';
import type { TaskStanding } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { IconButton } from '@/ui/IconButton';
import { Chip } from '@/ui/Chip';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { ListCard, type ListRow } from '@/ui/ListCard';
import { Group } from '@/ui/layout';
import { taskPath } from '@/lib/organiser-paths';
import { formatDateTime, serverNow } from '@/lib/time';
import { counted } from '@/lib/counted';
import { SaveAnswer } from '../../shared/SaveAnswer';
import { unlistedTasksQuery, useReadAfterWrite } from '../../shared/place';
import { usePlaceMay } from '../../shared/may';
import type { ContestValues } from '../../shared/contest-values';
import { isRecord, type Values } from '../../shared/values';
import { FIELD_PARAM, ITEM_PARAM } from '../../shared/contest-places';
import { useContestSave } from '../../shared/use-contest-save';
import { useContestSettings } from '../../shared/contest-settings';
import { STANDINGS, labelledTitle, useTaskTitles } from '../../shared/task-titles';
import { EntryLine, TaskEntryDialog } from '../../task/entry/TaskEntry';
import { entrySentence } from '../../task/entry/timeline';
import classes from '../contest.module.css';

function TaskState({ standing }: { standing: TaskStanding }) {
  const { latest, draft, errors } = standing.state;
  const published =
    latest === null
      ? 'Never published'
      : latest.number === 1
        ? `Publication 1, ${formatDateTime(latest.at)}`
        : `Publication ${String(latest.number)}, ${formatDateTime(latest.at)}${
            latest.grading_changed ? ', changed how it grades' : ''
          }`;
  return (
    <>
      {standing.withdrawn && <Chip tone="warn">Withdrawn</Chip>}
      {draft && errors.length > 0 && (
        <Chip tone="warn">{counted(errors.length, 'problem')} in its last save</Chip>
      )}
      {draft && errors.length === 0 && <Chip>Draft, not published</Chip>}
      <span>{published}</span>
    </>
  );
}

type Changing = {
  open: () => void;
  putBack: () => void;
  move: (by: -1 | 1) => void;
  first: boolean;
  last: boolean;
  /** Whether there is more than one task to move it among. */
  movable: boolean;
  moving: boolean;
};

/** A move waiting for the organiser's yes: the task it moves, and the one it changes places with. */
type AskedMove = { by: -1 | 1; task: TaskStanding; other: TaskStanding };

function rowOf(
  org: string,
  contest: string,
  standing: TaskStanding,
  values: ContestValues | null,
  changing: Changing | null,
  titles: ReadonlyMap<string, string>,
): ListRow {
  const label = labelledTitle(standing, titles);
  return {
    key: standing.task.name,
    to: taskPath(org, contest, standing.task.name),
    name: label,
    label,
    text: `${label} ${standing.task.name}`,
    detail: (
      <>
        <span className={classes.line}>
          <TaskState standing={standing} />
        </span>
        <span className={classes.line}>
          <EntryLine
            sentence={entrySentence(standing, values)}
            label={label}
            onOpen={changing === null ? null : changing.open}
          />
        </span>
      </>
    ),
    action:
      changing === null || (!changing.movable && !standing.withdrawn) ? undefined : (
        <Group gap={4} align="stretch" wrap="nowrap">
          {standing.withdrawn && (
            <Button
              size="xs"
              variant="secondary"
              label={`Put ${label} back in the contest`}
              onClick={changing.putBack}
            >
              Put back
            </Button>
          )}
          {changing.movable && (
            <>
              <IconButton
                sign="↑"
                label={`Move ${label} up`}
                disabled={changing.first || changing.moving}
                onClick={() => changing.move(-1)}
              />
              <IconButton
                sign="↓"
                label={`Move ${label} down`}
                disabled={changing.last || changing.moving}
                onClick={() => changing.move(1)}
              />
            </>
          )}
        </Group>
      ),
  };
}

/**
 * Found by its id in the settings as read, so a list someone else changed
 * since the page read it still moves this task.
 */
function moved(id: string, by: -1 | 1) {
  return (values: Values) => {
    const list: unknown = values['tasks'];
    if (!Array.isArray(list)) return;
    const items = list as unknown[];
    const from = items.findIndex((item) => isRecord(item) && item['id'] === id);
    const to = from + by;
    if (from < 0 || to < 0 || to >= items.length) return;
    items.splice(to, 0, ...items.splice(from, 1));
  };
}

/**
 * Which task's timeline is open, and whether on the question of a withdrawn
 * task's Put back. A link to one, by its place in the list, opens it, on
 * arrival or while the page is open.
 */
function useOpenTimeline(standings: TaskStanding[]) {
  const [search, setSearch] = useSearchParams();
  const linked = search.get('part') === 'tasks' ? search.get(ITEM_PARAM) : null;
  const task = linked === null ? undefined : standings[Number(linked)]?.task.name;
  const at = task === undefined ? null : { task, puttingBack: false };
  const [timeline, setTimeline] = useState(at);
  const [seen, setSeen] = useState(linked);
  if (seen !== linked) {
    setSeen(linked);
    if (at !== null) setTimeline(at);
  }
  const close = () => {
    setTimeline(null);
    if (!search.has('part')) return;
    const next = new URLSearchParams(search);
    for (const key of ['part', ITEM_PARAM, FIELD_PARAM]) next.delete(key);
    setSearch(next, { replace: true });
  };
  return { timeline, open: setTimeline, close };
}

function MoveDialog({
  asked,
  titles,
  loading,
  onConfirm,
  onClose,
}: {
  asked: AskedMove;
  titles: ReadonlyMap<string, string>;
  loading: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const label = labelledTitle(asked.task, titles);
  const way = asked.by < 0 ? 'up' : 'down';
  return (
    <ConfirmDialog
      opened
      onClose={onClose}
      title={`Move ${label} ${way}?`}
      confirm={`Move it ${way}`}
      loading={loading}
      onConfirm={onConfirm}
    >
      <BodyText>
        The contest has started, so contestants see this at once: {label} becomes{' '}
        {asked.other.label}, and {labelledTitle(asked.other, titles)} becomes{' '}
        {asked.task.label}. The leaderboards, the contest’s page and every announcement
        or question that names a task by its letter go by the new letters.
      </BodyText>
    </ConfirmDialog>
  );
}

function hasStarted(values: ContestValues | null): boolean {
  return (
    values?.state === 'published' && Date.parse(values.start) <= serverNow().getTime()
  );
}

/**
 * The tasks in the contest's order. Arrows on each row save at once, since a
 * task's letter is its place; once the contest has started, contestants see the
 * letters change, so a move asks first, as a save of a task does then.
 */
export function TaskList({
  org,
  contest,
  standings,
  notice,
  action,
}: {
  org: string;
  contest: string;
  standings: TaskStanding[];
  /** Shown while no move has an answer of its own to show. */
  notice: ReactNode;
  action: ReactNode;
}) {
  const place = { kind: 'contest' as const, org, contest };
  const manages = usePlaceMay(place).manage;
  const settings = useContestSettings(org, contest);
  const values = settings.state === 'ready' ? (settings.data?.values ?? null) : null;
  const titles = useTaskTitles(
    org,
    contest,
    standings.map((standing) => standing.task.name),
  );
  const { timeline, open, close } = useOpenTimeline(standings);
  const queryClient = useQueryClient();
  const moving = useContestSave(place);
  const readAgain = useReadAfterWrite(place);
  const [asked, setAsked] = useState<AskedMove | null>(null);

  const move = async (task: string, by: -1 | 1) => {
    setAsked(null);
    const answer = await moving.send({ change: moved(task, by) });
    // The list is read again to move from.
    if (answer.stage === 'conflict') await readAgain();
  };
  const changingAt = (at: number, task: TaskStanding): Changing => ({
    open: () => open({ task: task.task.name, puttingBack: false }),
    putBack: () => open({ task: task.task.name, puttingBack: true }),
    move: (by) => {
      const other = standings[at + by];
      if (hasStarted(values) && other !== undefined) setAsked({ by, task, other });
      else void move(task.task.name, by);
    },
    first: at === 0,
    last: at === standings.length - 1,
    movable: standings.length > 1,
    moving: moving.busy,
  });
  const opened = standings.find((standing) => standing.task.name === timeline?.task);

  return (
    <>
      {asked !== null && (
        <MoveDialog
          asked={asked}
          titles={titles}
          loading={moving.busy}
          onConfirm={() => void move(asked.task.task.name, asked.by)}
          onClose={() => setAsked(null)}
        />
      )}
      <TaskEntryDialog
        org={org}
        contest={contest}
        standing={opened}
        label={opened === undefined ? '' : labelledTitle(opened, titles)}
        start={timeline?.puttingBack === true ? 'put-back' : null}
        onClose={() => {
          close();
          void queryClient.invalidateQueries({
            queryKey: $api.queryOptions('get', STANDINGS, {
              params: { path: { org, contest } },
            }).queryKey,
          });
          // One whose removal stopped halfway is there.
          void queryClient.invalidateQueries({
            queryKey: unlistedTasksQuery(place).queryKey,
          });
        }}
      />
      <ListCard
        title="Tasks"
        rows={standings.map((standing, at) =>
          rowOf(
            org,
            contest,
            standing,
            values,
            manages ? changingAt(at, standing) : null,
            titles,
          ),
        )}
        empty="No tasks yet."
        notice={
          moving.state.stage === 'asking' || moving.state.stage === 'refused' ? (
            <SaveAnswer save={moving} onReload={moving.drop} />
          ) : moving.state.stage === 'conflict' ? (
            <div className={classes.panel} role="alert">
              <BodyText>
                The tasks changed since this page read them, so nothing was moved. The
                list now shows them as they are. Move the task again if you still want
                to.
              </BodyText>
            </div>
          ) : (
            notice
          )
        }
        action={action}
      />
    </>
  );
}
