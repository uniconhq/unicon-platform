import { useState, type ReactNode } from 'react';
import type { FeedEntry, Grading } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { PageLink } from '@/ui/PageLink';
import { formatDateTime } from '@/lib/time';
import { taskPath } from '@/lib/organiser-paths';
import { STATUS, bySubmission, nameOf, submitterOf } from './feed';
import { overLimitSentence } from '@/ui/scored/scored-text';
import { changeOf } from './regrades';
import { ScoredView } from './ScoredView';
import tableClasses from '@/ui/table.module.css';
import classes from './feed.module.css';

type ContestPath = { org: string; contest: string };

/** What a latest attempt offers, drawn in a column of its own. */
export type RowActions = (entry: FeedEntry, name: string) => ReactNode;

function when(at: string | null): string | null {
  return at === null ? null : formatDateTime(at);
}

function TaskCell({ path, entry }: { path: ContestPath; entry: FeedEntry }) {
  const { task, label } = entry;
  if (task === null) {
    return <BodyText tone="secondary">A task the contest no longer lists</BodyText>;
  }
  return (
    <span className={classes.task}>
      {label !== null && <span className={classes.letter}>{label}</span>}
      <PageLink to={taskPath(path.org, path.contest, task)}>{task}</PageLink>
    </span>
  );
}

/**
 * While a latest attempt is graded, after it failed or once it was
 * cancelled, the submission keeps the result of its latest earlier attempt
 * that finished with one, on the leaderboards and for its contestant.
 */
function standsLine(grading: Grading): string | null {
  if (grading.last_good === null) return null;
  const earlier = `attempt ${String(grading.last_good)}'s result`;
  return grading.status === 'cancelled'
    ? `The contestant and the leaderboards keep ${earlier}.`
    : `The contestant and the leaderboards see ${earlier} until a newer attempt finishes with one.`;
}

function StatusCell({ entry }: { entry: FeedEntry }) {
  const { grading } = entry;
  const stands = standsLine(grading);
  return (
    <>
      <span>{STATUS[grading.status]}</span>
      {grading.status === 'over_limit' && (
        <BodyText tone="secondary">
          {overLimitSentence('the contestant', grading.limit)}
        </BodyText>
      )}
      {grading.error !== null && <BodyText tone="secondary">{grading.error}</BodyText>}
      {grading.cancel_reason !== null && (
        <BodyText tone="secondary">
          Told the contestant: &ldquo;{grading.cancel_reason}&rdquo;
        </BodyText>
      )}
      {stands !== null && <BodyText tone="secondary">{stands}</BodyText>}
    </>
  );
}

function ChangeCell({ entry }: { entry: FeedEntry }) {
  return <td>{changeOf(entry.grading.change) ?? '—'}</td>;
}

function TimesCell({ entry }: { entry: FeedEntry }) {
  const { grading } = entry;
  const times = [
    ['Queued', when(grading.queued_at)],
    ['Started', when(grading.started_at)],
    ['Finished', when(grading.finished_at)],
  ].filter((pair): pair is [string, string] => pair[1] !== null);
  return (
    <dl className={classes.times}>
      {times.map(([label, at]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{at}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The highest attempt of a submission on the page heads it and carries the
 * toggle for the others. Only the submission's latest attempt, as the server
 * says, carries what `actions` gives it; an earlier one, also the head when a
 * filter left the latest out, is there to be read.
 */
function AttemptRow({
  path,
  entry,
  head,
  showTask,
  compared,
  earlier,
  scored,
  actions,
}: {
  path: ContestPath;
  entry: FeedEntry;
  head: boolean;
  showTask: boolean;
  compared: boolean;
  earlier?: { count: number; shown: boolean; toggle: () => void };
  scored?: { shown: boolean; toggle: () => void };
  actions: RowActions | null;
}) {
  const { grading } = entry;
  const name = nameOf(entry);
  return (
    <tr className={grading.latest ? undefined : classes.earlier}>
      {showTask && (
        <td>
          <TaskCell path={path} entry={entry} />
        </td>
      )}
      <td>{submitterOf(entry.by)}</td>
      <th scope="row">
        {head ? (
          <>
            Submission {grading.submission_number}
            <BodyText tone="meta">{formatDateTime(grading.submitted_at)}</BodyText>
            {!grading.latest && (
              <BodyText tone="meta">
                An earlier attempt; the latest is not among these.
              </BodyText>
            )}
            {earlier !== undefined && earlier.count > 0 && (
              <button
                type="button"
                className={classes.toggle}
                aria-expanded={earlier.shown}
                onClick={earlier.toggle}
              >
                {earlier.shown ? 'Hide' : 'Show'} earlier attempts ({earlier.count})
              </button>
            )}
            {scored !== undefined && (
              <button
                type="button"
                className={classes.toggle}
                aria-expanded={scored.shown}
                aria-label={`Scored view of submission ${String(grading.submission_number)}`}
                onClick={scored.toggle}
              >
                {scored.shown ? 'Hide the scored view' : 'Scored view'}
              </button>
            )}
          </>
        ) : (
          <span className={classes.earlierName}>
            Submission {grading.submission_number}, replaced
          </span>
        )}
      </th>
      {compared && <ChangeCell entry={entry} />}
      <td>
        {grading.attempt}
        <BodyText tone="meta">publication {grading.publication}</BodyText>
        {grading.automatic && (
          <BodyText tone="meta">
            Retried by Unicon after attempt {grading.attempt - 1} failed
          </BodyText>
        )}
      </td>
      <td>
        <StatusCell entry={entry} />
      </td>
      <td>
        <TimesCell entry={entry} />
      </td>
      {actions !== null && <td>{grading.latest && actions(entry, name)}</td>}
    </tr>
  );
}

function Submission({
  path,
  attempts,
  showTask,
  compared,
  actions,
}: {
  path: ContestPath;
  attempts: FeedEntry[];
  showTask: boolean;
  compared: boolean;
  actions: RowActions | null;
}) {
  const [open, setOpen] = useState(false);
  const [scored, setScored] = useState(false);
  const [head, ...earlier] = attempts;
  if (head === undefined) return null;
  const task = head.task;
  const columns = (showTask ? 6 : 5) + (compared ? 1 : 0) + (actions !== null ? 1 : 0);
  return (
    <tbody aria-label={nameOf(head).replace(/, attempt \d+$/, '')}>
      <AttemptRow
        path={path}
        entry={head}
        head
        showTask={showTask}
        compared={compared}
        earlier={{ count: earlier.length, shown: open, toggle: () => setOpen(!open) }}
        scored={
          task !== null
            ? { shown: scored, toggle: () => setScored(!scored) }
            : undefined
        }
        actions={actions}
      />
      {scored && task !== null && (
        <tr>
          <td colSpan={columns}>
            <ScoredView path={path} task={task} entry={head} />
          </td>
        </tr>
      )}
      {open &&
        earlier.map((entry) => (
          <AttemptRow
            key={entry.grading.id}
            path={path}
            entry={entry}
            head={false}
            showTask={showTask}
            compared={compared}
            actions={actions}
          />
        ))}
    </tbody>
  );
}

/**
 * Each submission once, headed by its highest attempt, with its earlier
 * attempts opening below it. The task column is left out where every row is
 * of one task.
 */
export function FeedTable({
  path,
  entries,
  showTask,
  actions,
}: {
  path: ContestPath;
  entries: FeedEntry[];
  showTask: boolean;
  actions: RowActions | null;
}) {
  const compared = entries.some((entry) => entry.grading.change !== null);
  return (
    <div className={tableClasses.scroll}>
      <table className={`${tableClasses.table} ${classes.heads}`} aria-label="Gradings">
        <thead>
          <tr>
            {showTask && <th scope="col">Task</th>}
            <th scope="col">Submitted by</th>
            <th scope="col">Submission</th>
            {compared && <th scope="col">What the regrade did</th>}
            <th scope="col">Attempt</th>
            <th scope="col">Status</th>
            <th scope="col">Times</th>
            {actions !== null && <th scope="col">Actions</th>}
          </tr>
        </thead>
        {bySubmission(entries).map(({ key, attempts }) => (
          <Submission
            key={key}
            path={path}
            attempts={attempts}
            showTask={showTask}
            compared={compared}
            actions={actions}
          />
        ))}
      </table>
    </div>
  );
}
