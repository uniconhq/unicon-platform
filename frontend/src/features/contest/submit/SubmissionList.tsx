import { useState } from 'react';
import { $api, queryView } from '@/api/query';
import type { Submission } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Checkbox } from '@/ui/Checkbox';
import { PageLink } from '@/ui/PageLink';
import { lookOf } from '@/ui/statuses';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { formatDateTime } from '@/lib/time';
import { justFinished, newestFirst, readAgainIn, resultLine } from './grading';
import { SubmissionStatus } from './SubmissionStatus';
import { submissionHref } from './submission-param';
import { useMarks, type MarkState } from './use-marks';
import tableClasses from '@/ui/table.module.css';
import classes from './submit.module.css';

/**
 * The table changes in place, which a screen reader does not say on its own.
 * The last read is kept in state and compared as the component renders, so
 * nothing is said on the first read.
 */
function useJustFinished(submissions: Submission[] | undefined): string {
  const [previous, setPrevious] = useState(submissions);
  const [said, setSaid] = useState('');
  if (submissions !== previous) {
    setPrevious(submissions);
    const finished = justFinished(previous, submissions);
    if (finished.length > 0) {
      setSaid(
        finished
          .map(
            (found) =>
              `Submission #${found.number}: ${
                found.grading === null
                  ? 'Not graded'
                  : lookOf(found.grading.status).label
              }.`,
          )
          .join(' '),
      );
    }
  }
  return said;
}

/**
 * The server answers with the caller's own alone. On a task a marked
 * leaderboard covers, each also has the contestant's mark on it, a toggle until the
 * task closes for them.
 */
export function SubmissionList({
  org,
  contest,
  task,
  marked,
}: {
  org: string;
  contest: string;
  task: string;
  /** Whether the task page says the reader's contestant may mark submissions here. */
  marked: boolean;
}) {
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/submissions',
      { params: { path: { org, contest, task } } },
      {
        refetchInterval: (query) => readAgainIn(query.state.data),
      },
    ),
  );

  const said = useJustFinished(view.state === 'ready' ? view.data : undefined);
  const marks = useMarks({ org, contest, task }, marked);

  return (
    <>
      <div role="status" className={classes.announce}>
        {said}
      </div>
      {marks.kind === 'held' && <MarksSummary state={marks} />}
      <Loaded view={view} rows={2}>
        {(submissions) => <Listed submissions={submissions} marks={marks} />}
      </Loaded>
    </>
  );
}

/** A team's members share the one set of marks. */
function MarksSummary({ state }: { state: Extract<MarkState, { kind: 'held' }> }) {
  const { marks, refusal } = state;
  const until = formatDateTime(marks.closes_at);
  return (
    <>
      <BodyText tone="secondary">
        {marks.frozen
          ? `Your marks are final: ${marks.numbers.length} of ${marks.most} marked.`
          : `Marked ${marks.numbers.length} of ${marks.most}. The leaderboards that count marks count the best of those you mark, and you may change them until ${until}.`}
      </BodyText>
      {refusal !== null && (
        <div role="alert">
          <ErrorBlock error={refusal} compact heading="Couldn’t mark" />
        </div>
      )}
    </>
  );
}

/** A submission's mark: a toggle until the task closes for the contestant, then whether
 * it is marked. */
function MarkCell({
  state,
  number,
}: {
  state: Extract<MarkState, { kind: 'held' }>;
  number: number;
}) {
  const marked = state.marks.numbers.includes(number);
  if (state.marks.frozen) return <>{marked ? 'Marked' : ''}</>;
  return (
    <Checkbox
      label={`Mark #${number}`}
      checked={marked}
      disabled={state.busy}
      onChange={(checked) => state.toggle(number, checked)}
    />
  );
}

function Listed({
  submissions,
  marks,
}: {
  submissions: Submission[];
  marks: MarkState;
}) {
  if (submissions.length === 0) {
    return (
      <BodyText tone="secondary">You have not submitted to this task yet.</BodyText>
    );
  }

  return (
    <div className={tableClasses.scroll}>
      <table
        className={`${tableClasses.table} ${tableClasses.compact}`}
        aria-label="Your submissions"
      >
        <thead>
          <tr>
            <th scope="col">Submission</th>
            <th scope="col">Submitted</th>
            <th scope="col">Status</th>
            <th scope="col">Result</th>
            {marks.kind === 'held' && <th scope="col">Mark</th>}
          </tr>
        </thead>
        <tbody>
          {newestFirst(submissions).map((submission) => (
            <tr key={submission.number}>
              <th scope="row">
                <PageLink to={submissionHref(submission.number)}>
                  #{submission.number}
                </PageLink>
              </th>
              <td>{formatDateTime(submission.submitted_at)}</td>
              <td>
                <SubmissionStatus grading={submission.grading} />
              </td>
              <td>{resultLine(submission.grading)}</td>
              {marks.kind === 'held' && (
                <td>
                  <MarkCell state={marks} number={submission.number} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
