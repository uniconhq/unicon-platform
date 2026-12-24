import { useCallback } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import type { TaskPage } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Card } from '@/ui/Card';
import { Markdown } from '@/ui/Markdown';
import { PageLink } from '@/ui/PageLink';
import { PageTitle } from '@/ui/PageTitle';
import { BackToOrganising } from './BackToOrganising';
import { SectionTitle } from '@/ui/SectionTitle';
import { Loaded } from '@/ui/feedback/Loaded';
import { contestHomePath } from '@/lib/contest-paths';
import { useTaskParams } from '@/lib/route-params';
import { contestViewSectionPath } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { TaskAnnouncements } from './threads/AnnouncementList';
import { ASK_ABOUT } from './threads/questions';
import { BySession } from './BySession';
import { SignInPrompt } from './SignInPrompt';
import { TaskSubmissions } from './submit/TaskSubmissions';
import { readShownFiles } from './submit/download';
import { ShownTask } from '@/ui/scored/ShownInputs';
import { Countdown } from '@/ui/Countdown';
import { Stack } from '@/ui/layout';
import { headingOf } from '@/lib/task-names';
import { taskCountdown } from './time-left';
import classes from './contest.module.css';

/** How often the page is read again, so a release or an extension reaches it. */
const MEANWHILE_MS = 60_000;

const PAGE = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/page';

function rate(count: number, seconds: number): string {
  const window = seconds === 1 ? 'second' : `${seconds} seconds`;
  return `At most ${count} in any ${window}`;
}

/** The due and close times include this person's extension. */
function LimitList({ page }: { page: TaskPage }) {
  const { submissions } = page;
  return (
    <dl className={classes.limits} aria-label="Limits">
      {page.due !== null && (
        <>
          <dt>Due</dt>
          <dd>{formatDateTime(page.due)}</dd>
        </>
      )}
      {page.closes !== null && (
        <>
          <dt>Closes</dt>
          <dd>{formatDateTime(page.closes)}</dd>
        </>
      )}
      <dt>Submissions allowed</dt>
      <dd>{submissions.max} in all</dd>
      <dt>Submission rate</dt>
      <dd>{rate(submissions.rate.count, submissions.rate.per)}</dd>
    </dl>
  );
}

function Back({ org, contest }: { org: string; contest: string }) {
  return <PageLink to={contestHomePath(org, contest)}>Back to the contest</PageLink>;
}

/**
 * A task not released yet, one the organisers withdrew or removed, and a
 * wrong address read alike, so a withdrawn task says nothing of itself.
 */
function NoSuchTask({ org, contest }: { org: string; contest: string }) {
  return (
    <Stack gap="md">
      <div className={classes.links}>
        <Back org={org} contest={contest} />
      </div>
      <PageTitle>Task not found</PageTitle>
      <BodyText>
        It is not released yet, the organisers took it out of the contest, or the
        address is wrong. The contest’s page lists the tasks you can open.
      </BodyText>
    </Stack>
  );
}

/** What the task shows before any submission. */
function Shown({
  where,
  runs,
  inputs,
}: {
  where: { org: string; contest: string; task: string };
  runs: TaskPage['runs'];
  inputs: TaskPage['shown_inputs'];
}) {
  if (runs.length === 0 && Object.keys(inputs).length === 0) return null;
  return (
    <Card>
      <div className={classes.stack}>
        <SectionTitle>Runs</SectionTitle>
        <ShownTask
          runs={runs}
          inputs={inputs}
          readFiles={(ask) => readShownFiles(where, ask)}
        />
      </div>
    </Card>
  );
}

function SignedInTask({
  org,
  contest,
  task,
}: {
  org: string;
  contest: string;
  task: string;
}) {
  const queryClient = useQueryClient();
  const query = $api.useQuery(
    'get',
    PAGE,
    { params: { path: { org, contest, task } } },
    { refetchInterval: MEANWHILE_MS },
  );
  const view = queryView(query);
  const readAgain = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: $api.queryOptions('get', PAGE, {
        params: { path: { org, contest, task } },
      }).queryKey,
    });
  }, [queryClient, org, contest, task]);

  const refused = view.state === 'error';
  return (
    <Stack gap="md">
      {refused && view.error.status === 404 ? (
        <NoSuchTask org={org} contest={contest} />
      ) : (
        <Loaded view={view} rows={6}>
          {(page) => {
            const asks = page.release.closed !== 'not_approved';
            return (
              <>
                <div className={classes.links}>
                  <Back org={org} contest={contest} />
                  <BackToOrganising org={org} contest={contest} />
                </div>
                <PageTitle>{headingOf(page)}</PageTitle>
                <Countdown
                  {...taskCountdown(page.due, page.closes)}
                  onBoundary={readAgain}
                  row
                />
                {asks && (
                  <div className={classes.links}>
                    <PageLink
                      to={`${contestViewSectionPath(org, contest, 'questions')}?${ASK_ABOUT}=${encodeURIComponent(task)}`}
                    >
                      Ask a question about this task
                    </PageLink>
                  </div>
                )}
                <TaskAnnouncements org={org} contest={contest} task={task} />
                <Card>
                  <Markdown task={{ org, contest, task }}>{page.statement}</Markdown>
                </Card>
                <Shown
                  where={{ org, contest, task }}
                  runs={page.runs}
                  inputs={page.shown_inputs}
                />
                <Card>
                  <div className={classes.stack}>
                    <SectionTitle>Limits</SectionTitle>
                    <LimitList page={page} />
                  </div>
                </Card>
              </>
            );
          }}
        </Loaded>
      )}
      {query.data !== undefined && (
        <TaskSubmissions
          org={org}
          contest={contest}
          task={task}
          page={query.data}
          refused={refused}
        />
      )}
    </Stack>
  );
}

/** Any task but a released one of a public contest asks a visitor to sign in. */
function PublicTask({
  org,
  contest,
  task,
}: {
  org: string;
  contest: string;
  task: string;
}) {
  const view = queryView(
    $api.useQuery('get', '/api/v1/public/contests/{org}/{contest}/tasks/{task}', {
      params: { path: { org, contest, task } },
    }),
  );

  if (view.state === 'error' && view.error.status === 404) {
    return (
      <SignInPrompt
        title="Sign in to see this task"
        back={<Back org={org} contest={contest} />}
      />
    );
  }
  return (
    <Loaded view={view} rows={6}>
      {({ task: found, statement, runs, shown_inputs: inputs }) => (
        <Stack gap="md">
          <Back org={org} contest={contest} />
          <PageTitle>{headingOf(found)}</PageTitle>
          <Card>
            <Markdown task={{ org, contest, task }}>{statement}</Markdown>
          </Card>
          <Shown where={{ org, contest, task }} runs={runs} inputs={inputs} />
        </Stack>
      )}
    </Loaded>
  );
}

/** A task's page for a contestant or a visitor, at one address for both. */
export function TaskStatementPage() {
  const { org, contest, task } = useTaskParams();
  return (
    <BySession
      signedIn={<SignedInTask org={org} contest={contest} task={task} />}
      visitor={<PublicTask org={org} contest={contest} task={task} />}
    />
  );
}
