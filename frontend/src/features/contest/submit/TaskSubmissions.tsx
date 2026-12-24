import { useState } from 'react';
import { useLocation, useSearchParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { isTransient, type ApiError } from '@/api/problem';
import { $api } from '@/api/query';
import type { Submission, TaskPage, TaskRelease } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Card } from '@/ui/Card';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { SectionTitle } from '@/ui/SectionTitle';
import { notIn, SUBMIT_WORDS } from '../entry/not-in';
import { emptyDraft, type Draft } from './draft';
import { newestFirst } from './grading';
import { SubmissionDetail } from './SubmissionDetail';
import { SubmissionList } from './SubmissionList';
import { openSubmission } from './submission-param';
import { SubmitAnswer, SubmitPanel, type Notice } from './SubmitPanel';
import { useSubmit } from './use-submit';
import shared from '../contest.module.css';

const CLOSED: Record<
  Exclude<NonNullable<TaskRelease['closed']>, 'not_approved'>,
  string
> = {
  not_released: 'This task is not released yet.',
  archived: 'The contest is archived, so its tasks take no submissions.',
  closed: 'This task has closed for you, so it takes no more submissions from you.',
  withdrawn: 'This task was withdrawn from the contest, so it takes no submissions.',
};

function NotApproved({ org, contest }: { org: string; contest: string }) {
  const home = $api.useQuery('get', '/api/v1/orgs/{org}/contests/{contest}/home', {
    params: { path: { org, contest } },
  });
  return (
    <BodyText>
      {home.data === undefined
        ? 'Only the contest’s approved contestants can submit to this task.'
        : SUBMIT_WORDS[notIn(home.data)]}
    </BodyText>
  );
}

function ClosedReason({
  org,
  contest,
  closed,
  refused,
}: {
  org: string;
  contest: string;
  closed: TaskRelease['closed'];
  refused: boolean;
}) {
  if (refused)
    return (
      <BodyText>
        You can no longer open this task, so nothing more can be submitted to it. What
        you had filled in is still here to copy.
      </BodyText>
    );
  if (closed === 'not_approved') return <NotApproved org={org} contest={contest} />;
  return (
    <BodyText>
      {closed === null ? 'This task takes no submissions right now.' : CLOSED[closed]}
    </BodyText>
  );
}

/**
 * An answer that was lost may be of a submission that was made: the form stays
 * past the close, as sending it again says which. A busy server's 429 took nothing.
 */
function mayBeMade(refusal: ApiError | null): boolean {
  return refusal !== null && isTransient(refusal) && refusal.status !== 429;
}

/** The submission the address opens, and the list of them all. */
function Submissions({
  org,
  contest,
  task,
  page,
}: {
  org: string;
  contest: string;
  task: string;
  page: TaskPage;
}) {
  const { pathname } = useLocation();
  const [search] = useSearchParams();
  const opened = openSubmission(search);
  return (
    <>
      {opened !== null && (
        <Card>
          <SubmissionDetail
            org={org}
            contest={contest}
            task={task}
            number={opened}
            closeTo={pathname}
            inputs={page.inputs}
          />
        </Card>
      )}
      <Card>
        <div className={shared.stack}>
          <SectionTitle>Your submissions</SectionTitle>
          <SubmissionList
            org={org}
            contest={contest}
            task={task}
            marked={page.marks !== null}
          />
        </div>
      </Card>
    </>
  );
}

/**
 * The contestant's half of a task page. The panel's contents live here, so a
 * submission that goes through empties it and joins the top of the list.
 */
export function TaskSubmissions({
  org,
  contest,
  task,
  page,
  refused,
}: {
  org: string;
  contest: string;
  task: string;
  page: TaskPage;
  /** The page is no longer this person's to see, so all that stays is what they typed. */
  refused: boolean;
}) {
  const queryClient = useQueryClient();
  const inputs = page.inputs;
  const open = page.release.open && !refused;

  const [draft, setDraft] = useState<Draft>(() => emptyDraft(inputs));
  const [notice, setNotice] = useState<Notice | null>(null);
  const submitter = useSubmit({
    org,
    contest,
    task,
    inputs,
  });

  const listKey = $api.queryOptions(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/submissions',
    { params: { path: { org, contest, task } } },
  ).queryKey;

  const { phase, refusal } = submitter;
  const submits = !refused && (open || phase !== 'idle' || mayBeMade(refusal));
  const filled = JSON.stringify(draft) !== JSON.stringify(emptyDraft(inputs));

  const change = (next: Draft) => {
    setDraft(next);
    setNotice(null);
  };

  const submit = async () => {
    setNotice(null);
    const made = await submitter.submit(draft);
    if (made === null) return;
    queryClient.setQueryData<Submission[]>(listKey, (current) =>
      newestFirst([
        made,
        ...(current ?? []).filter((found) => found.number !== made.number),
      ]),
    );
    void queryClient.invalidateQueries({ queryKey: listKey });
    setDraft(emptyDraft(inputs));
    setNotice({ kind: 'submitted', number: made.number });
  };

  if (refused && !filled) return null;
  return (
    <>
      <LeaveGuard
        dirty={submits && filled}
        what="The files and answers of your submission"
      />
      <Card>
        <div className={shared.stack}>
          <SectionTitle>Submit</SectionTitle>
          {!submits && (
            <div role="status" aria-label="Why you cannot submit">
              <ClosedReason
                org={org}
                contest={contest}
                closed={page.release.closed}
                refused={refused}
              />
            </div>
          )}
          {(submits || filled) && (
            <SubmitPanel
              off={!submits}
              inputs={inputs}
              draft={draft}
              onDraftChange={change}
              onSubmit={() => void submit()}
              phase={phase}
              sentOf={submitter.sentOf}
              refusal={refusal}
              due={page.due}
              closes={page.closes}
            />
          )}
          {phase === 'idle' && (
            <SubmitAnswer
              inputs={inputs}
              refusal={refusal}
              notice={notice}
              onAgain={() => void submit()}
            />
          )}
        </div>
      </Card>
      {!refused && <Submissions org={org} contest={contest} task={task} page={page} />}
    </>
  );
}
