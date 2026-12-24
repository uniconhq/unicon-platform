import { useId, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { $api, queryView } from '@/api/query';
import { describeError } from '@/api/describe-error';
import { toApiError } from '@/api/problem';
import type {
  QueuedMark,
  QueuedContestant,
  QueuedSubmission as Queued,
} from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Checkbox } from '@/ui/Checkbox';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { SectionTitle } from '@/ui/SectionTitle';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { MISSING } from '@/ui/number/words';
import { ScoredResult } from '@/ui/scored/ScoredResult';
import { PLAIN_DECIMAL } from '@/lib/exact';
import { useTaskParams } from '@/lib/route-params';
import { TASK_SECTIONS, sectionOf } from '@/lib/sections';
import { readWhile } from '@/lib/unfinished';
import { formatDateTime } from '@/lib/time';
import { useUnsavedForms } from '@/lib/unsaved';
import { STATUS } from '../gradings/feed';
import { usePlaceMay } from '../shared/may';
import { SubmittedFiles } from '../gradings/SubmittedFiles';
import { submissionText } from '../gradings/submission-text';
import { SectionPage } from '../shared/SectionPage';
import classes from '../shared/organise.module.css';
import { UNPUBLISHED, isUnpublished } from './marking';

const QUEUE = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/organise/queue';
const ENTER =
  '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/organise/submissions/{number}/entries';

/**
 * The task's marking: one block per contestant the task has closed
 * for, each counted submission and a box for each mark a manager enters.
 */
export function TaskMarkingPage() {
  const { org, contest, task } = useTaskParams();
  const manager = usePlaceMay({ kind: 'task', org, contest, task }).manage;
  return (
    <SectionPage
      place={{ kind: 'task', org, contest, task }}
      allowed={manager}
      section={sectionOf(TASK_SECTIONS, 'marking')}
    >
      <Queue org={org} contest={contest} task={task} manager={manager} />
    </SectionPage>
  );
}

function Queue({
  org,
  contest,
  task,
  manager,
}: {
  org: string;
  contest: string;
  task: string;
  manager: boolean;
}) {
  const view = queryView(
    $api.useQuery(
      'get',
      QUEUE,
      { params: { path: { org, contest, task } } },
      // Not once it holds some, whose cards would move under the one marking them.
      { refetchInterval: (query) => readWhile(query.state.data?.length === 0) },
    ),
  );
  const [unmarked, setUnmarked] = useState(false);
  const [leaderboard, setLeaderboard] = useState('');
  // A mark not saved stays in view, with why, whatever the page is told to show.
  const unsaved = useUnsavedForms();
  if (isUnpublished(view)) return <BodyText tone="secondary">{UNPUBLISHED}</BodyText>;
  return (
    <Loaded view={view}>
      {(queue) => {
        const leaderboards = leaderboardsOf(queue);
        const shown = queue
          .map((queued) => ({
            ...queued,
            submissions: queued.submissions.filter(
              (item) =>
                item.marks.length > 0 &&
                (shows(item, unmarked, leaderboard) ||
                  item.marks.some(({ value }) =>
                    unsaved.has(boxId(queued.contestant.id, item.number, value)),
                  )),
            ),
          }))
          .filter(({ submissions }) => submissions.length > 0);
        return (
          <div className={classes.stack}>
            <Checkbox label="Unmarked only" checked={unmarked} onChange={setUnmarked} />
            {leaderboards.length > 0 && (
              <Select
                label="Leaderboard"
                value={leaderboard}
                placeholder="Every leaderboard"
                options={leaderboards.map((key) => ({ value: key, label: key }))}
                onChange={setLeaderboard}
              />
            )}
            {shown.length === 0 ? (
              <BodyText tone="secondary">Nothing is waiting for a mark.</BodyText>
            ) : (
              shown.map(({ contestant, closed_at, submissions }) => (
                <Card key={contestant.id}>
                  <div className={classes.stack}>
                    <SectionTitle>
                      {contestant.name === '' ? MISSING : contestant.name}
                    </SectionTitle>
                    <BodyText tone="secondary">
                      Closed {formatDateTime(closed_at)}
                    </BodyText>
                    {submissions.map((item) => (
                      <Submission
                        key={item.number}
                        org={org}
                        contest={contest}
                        task={task}
                        contestant={contestant.id}
                        submission={item}
                        manager={manager}
                      />
                    ))}
                  </div>
                </Card>
              ))
            )}
          </div>
        );
      }}
    </Loaded>
  );
}

function Submission({
  org,
  contest,
  task,
  contestant,
  submission,
  manager,
}: {
  org: string;
  contest: string;
  task: string;
  contestant: string;
  submission: Queued;
  manager: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className={classes.stack}>
      <BodyText>
        {`Submission ${String(submission.number)}`}
        {submission.counted_by.length > 0 &&
          ` · ${submission.counted_by.map((item) => `${item.leaderboard} ${item.column}`).join(', ')}`}
      </BodyText>
      {submission.marks.map((mark) => (
        <MarkBox
          key={mark.value}
          org={org}
          contest={contest}
          task={task}
          contestant={contestant}
          number={submission.number}
          queued={mark}
          manager={manager}
        />
      ))}
      <Button size="xs" variant="secondary" onClick={() => setOpen((value) => !value)}>
        {open ? 'Hide the submission' : 'Open the submission'}
      </Button>
      {open && (
        <OpenedSubmission
          org={org}
          contest={contest}
          task={task}
          contestant={contestant}
          number={submission.number}
        />
      )}
    </div>
  );
}

function MarkBox({
  org,
  contest,
  task,
  contestant,
  number,
  queued,
  manager,
}: {
  org: string;
  contest: string;
  task: string;
  contestant: string;
  number: number;
  queued: QueuedMark;
  manager: boolean;
}) {
  const { value, mark } = queued;
  const queryClient = useQueryClient();
  /** `typed`: it is not saved, and what the queue says does not take its place. */
  const [draft, setDraft] = useState({ text: mark ?? '', typed: false });
  /** The mark that what is typed goes over, and as last sent, so nothing is posted twice. */
  const kept = useRef(mark ?? '');
  const sent = useRef(mark ?? '');
  /** What was typed when the mark turned out changed: leaving the box does not send it again. */
  const refused = useRef<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [read, setRead] = useState(mark);
  if (mark !== read) {
    setRead(mark);
    if (!draft.typed && draft.text !== (mark ?? '')) {
      setDraft({ text: mark ?? '', typed: false });
      setSaved(null);
    }
  }
  // One at a time, so a mark typed while another is sent goes after it.
  const enter = useMutation({
    scope: { id: useId() },
    mutationFn: async (written: string) => {
      const { data } = await apiClient.POST(ENTER, {
        params: { path: { org, contest, task, number }, query: { contestant } },
        body: {
          value,
          mark: written,
          seen: kept.current === '' ? null : kept.current,
        },
      });
      if (data === undefined) throw new Error('The mark was given no answer.');
      kept.current = data.mark ?? '';
      return data;
    },
  });
  if (!manager) {
    return (
      <BodyText>
        {value}: {mark ?? MISSING}
      </BodyText>
    );
  }
  return (
    <>
      <TextInput
        label={value}
        value={draft.text}
        inputMode="decimal"
        error={error ?? undefined}
        description={`From ${queued.at_least} to ${queued.at_most}.${saved === null ? '' : ` Saved by you ${saved}`}`}
        onChange={(next) => {
          if (!draft.typed) {
            kept.current = draft.text.trim();
            sent.current = kept.current;
          }
          setDraft({
            text: next,
            typed: enter.isPending || next.trim() !== kept.current,
          });
          setError(null);
        }}
        onCommit={(by) => {
          const written = draft.text.trim();
          if (!draft.typed || written === sent.current) return;
          if (by === 'leave' && written === refused.current) return;
          if (written !== '' && !PLAIN_DECIMAL.test(written)) {
            setError('Write the mark as a plain decimal, such as 7.5.');
            return;
          }
          sent.current = written;
          refused.current = null;
          void enter.mutateAsync(written).then(
            (entered) => {
              if (sent.current === written) {
                sent.current = kept.current;
                setSaved(formatDateTime(entered.at));
                setDraft((now) =>
                  now.text.trim() === written
                    ? { text: kept.current, typed: false }
                    : now,
                );
              }
              void queryClient.invalidateQueries({
                queryKey: $api.queryOptions('get', QUEUE, {
                  params: { path: { org, contest, task } },
                }).queryKey,
              });
            },
            (caught: unknown) => {
              if (sent.current !== written) return;
              const problem = toApiError(caught);
              if (problem.code === 'mark_changed') {
                const now = problem.extensions['mark'];
                kept.current = typeof now === 'string' ? now : '';
                refused.current = written;
              }
              sent.current = kept.current;
              setSaved(null);
              setError(describeError(problem, 'Couldn’t save').message);
            },
          );
        }}
      />
      <LeaveGuard
        id={boxId(contestant, number, value)}
        dirty={draft.typed}
        what="Some marks you typed"
      />
    </>
  );
}

function boxId(contestant: string, number: number, value: string): string {
  return `${contestant}/${String(number)}/${value}`;
}

function shows(item: Queued, unmarked: boolean, leaderboard: string): boolean {
  if (unmarked && item.marks.every((mark) => mark.mark !== null)) return false;
  if (
    leaderboard !== '' &&
    !item.counted_by.some((cell) => cell.leaderboard === leaderboard)
  )
    return false;
  return true;
}

function leaderboardsOf(queue: QueuedContestant[]): string[] {
  const found = new Set<string>();
  for (const { submissions } of queue) {
    for (const item of submissions) {
      for (const cell of item.counted_by) found.add(cell.leaderboard);
    }
  }
  return [...found];
}

function OpenedSubmission({
  org,
  contest,
  task,
  contestant,
  number,
}: {
  org: string;
  contest: string;
  task: string;
  contestant: string;
  number: number;
}) {
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/organise/submissions/{number}',
      { params: { path: { org, contest, task, number }, query: { contestant } } },
    ),
  );
  const files = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/organise/submissions/{number}/files',
      { params: { path: { org, contest, task, number }, query: { contestant } } },
    ),
  );
  return (
    <Loaded view={view} rows={2}>
      {(submission) => {
        const where = { org, contest, task, number };
        const grading = submission.grading;
        return (
          <div className={classes.stack}>
            {files.state === 'error' && (
              <ErrorBlock error={files.error} onRetry={files.retry} />
            )}
            {files.state === 'ready' && (
              <SubmittedFiles where={where} files={files.data} />
            )}
            {grading === null ? (
              <BodyText tone="secondary">Not graded</BodyText>
            ) : (
              <>
                <BodyText tone="secondary">{STATUS[grading.status]}</BodyText>
                <ScoredResult
                  grading={grading}
                  readText={(ask) => submissionText(where, contestant, ask)}
                />
              </>
            )}
          </div>
        );
      }}
    </Loaded>
  );
}
