import { useCallback, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { useServerClock } from '@/api/use-server-time';
import type { ContestHome, PublicTask, TaskEntry } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Card } from '@/ui/Card';
import { PageLink } from '@/ui/PageLink';
import { Page, PageHeader } from '@/ui/Page';
import { SectionTitle } from '@/ui/SectionTitle';
import { Loaded } from '@/ui/feedback/Loaded';
import { taskPoints } from './leaderboards/points';
import { ShownValue } from '@/ui/number/ShownValue';
import { formatExact } from '@/lib/exact';
import { LeaderboardTable } from '@/ui/leaderboards/table';
import { taskPagePath } from '@/lib/contest-paths';
import { contestPath } from '@/lib/organiser-paths';
import { useContestParams } from '@/lib/route-params';
import { contestViewSectionPath } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { readWhile } from '@/lib/unfinished';
import { ContestAnnouncements } from './threads/AnnouncementList';
import { useMyQuestions } from './threads/questions';
import { BySession } from './BySession';
import { useAnchor } from '@/ui/anchor';
import { Countdown } from '@/ui/Countdown';
import { Group } from '@/ui/layout';
import { YourEntry } from './entry/YourEntry';
import { notIn, TASK_STANDING, type NotIn } from './entry/not-in';
import { SignInButtons, SignInPrompt } from './SignInPrompt';
import { labelOf } from '@/lib/task-names';
import { countedSubmissionTo } from './submit/submission-param';
import { contestCountdown, taskTimeLines } from './time-left';
import classes from './contest.module.css';

const MEANWHILE_MS = 60_000;

/**
 * What the live connection does not tell of: an organiser's decision, an
 * invite taken, and another contestant's grading, which can move a standing.
 */
function awaits({ registration: { contestant }, standing }: ContestHome): boolean {
  return (
    standing.length > 0 ||
    contestant?.status === 'pending' ||
    (contestant?.invites.length ?? 0) > 0
  );
}

/** For one who is not an approved contestant, `TASK_STANDING` says it. */
const NOT_OPEN: Record<
  Exclude<NonNullable<TaskEntry['release']['closed']>, 'not_approved'>,
  string | null
> = {
  not_released: 'Not released yet',
  archived: 'No longer takes submissions',
  closed: null,
  withdrawn: 'Withdrawn from the contest',
};

/** Where one task stands for the reader, their extra time included. */
function Standing({
  task,
  at,
  counting,
  notApproved,
}: {
  task: TaskEntry;
  at: number;
  counting: boolean;
  notApproved: string;
}) {
  const { closed } = task.release;
  const reason =
    closed === null ? null : closed === 'not_approved' ? notApproved : NOT_OPEN[closed];
  const lines = taskTimeLines(task.due, task.closes, at, counting);
  const shown =
    reason !== null
      ? [
          { key: 'why', text: reason },
          ...(task.release.closed === 'not_approved' ? lines : []),
        ]
      : lines.length > 0
        ? lines
        : [{ key: 'open', text: 'Open' }];
  return (
    <span className={classes.standing}>
      {shown.map(({ key, text }) => (
        <span key={key}>{text}</span>
      ))}
    </span>
  );
}

function TaskList<T extends PublicTask>({
  org,
  contest,
  tasks,
  none = 'No tasks are released yet.',
  after,
}: {
  org: string;
  contest: string;
  tasks: T[];
  /** Said in place of the list where it is empty. */
  none?: string;
  after?: (task: T) => ReactNode;
}) {
  if (tasks.length === 0) {
    return <BodyText tone="secondary">{none}</BodyText>;
  }
  return (
    <ul className={classes.tasks} aria-label="Tasks">
      {tasks.map((task) => (
        <li key={task.name} className={classes.task}>
          <span className={classes.label}>{labelOf(task)}</span>
          <PageLink to={taskPagePath(org, contest, task.name)}>{task.title}</PageLink>
          {after?.(task)}
        </li>
      ))}
    </ul>
  );
}

/** A hidden contest shows its tasks to its approved contestants alone. */
const WAITING_FOR_TASKS =
  'No tasks to see yet. An organiser has to approve your registration first: after that, the tasks show here once they are released.';

function ContestantTaskList({
  org,
  contest,
  tasks,
  not,
  standing,
}: {
  org: string;
  contest: string;
  tasks: TaskEntry[];
  /** Why the reader is not in, where they are not an approved contestant. */
  not: NotIn;
  standing: ContestHome['standing'];
}) {
  const { at, measured } = useServerClock();
  return (
    <TaskList
      org={org}
      contest={contest}
      tasks={tasks}
      none={not === 'waiting' ? WAITING_FOR_TASKS : undefined}
      after={(task) => (
        <>
          {taskPoints(task.name, standing).map((points) => (
            <span key={points.leaderboard}>
              <ShownValue number={points.number} decimals={points.decimals} />
              {points.most !== null && ` / ${formatExact(points.most)}`}
            </span>
          ))}
          <Standing
            task={task}
            at={at}
            counting={measured}
            notApproved={TASK_STANDING[not]}
          />
        </>
      )}
    />
  );
}

function Dates({ start, end }: { start: string; end: string }) {
  return (
    <Group gap={24} align="stretch">
      <BodyText tone="secondary">Starts {formatDateTime(start)}</BodyText>
      <BodyText tone="secondary">Ends {formatDateTime(end)}</BodyText>
    </Group>
  );
}

/** The viewer's own row of each leaderboard they can read. */
function LeaderboardCard({
  org,
  contest,
  standing,
}: {
  org: string;
  contest: string;
  standing: ContestHome['standing'];
}) {
  const visible = standing.filter((leaderboard) => leaderboard.rows.length > 0);
  if (visible.length === 0) return null;
  return (
    <Card>
      <div className={classes.stack}>
        <SectionTitle>Your standing</SectionTitle>
        {visible.map((leaderboard) => (
          <LeaderboardTable
            key={leaderboard.key}
            leaderboard={leaderboard}
            submissionTo={countedSubmissionTo(org, contest, leaderboard.as_organiser)}
            titleTo={`${contestViewSectionPath(org, contest, 'leaderboards')}/${encodeURIComponent(leaderboard.key)}`}
          />
        ))}
      </div>
    </Card>
  );
}

/** A visitor, or a signed-in person who is not an approved contestant, has no row here.
 * */
function LeaderboardsLink({ org, contest }: { org: string; contest: string }) {
  return (
    <Card>
      <div className={classes.stack}>
        <SectionTitle>Leaderboards</SectionTitle>
        <PageLink to={contestViewSectionPath(org, contest, 'leaderboards')}>
          See the leaderboards
        </PageLink>
      </div>
    </Card>
  );
}

function QuestionsCard({ org, contest }: { org: string; contest: string }) {
  const query = useMyQuestions(org, contest);
  const asked = query.data ?? [];
  const answered = asked.filter((question) => question.answered).length;
  return (
    <Card>
      <section className={classes.stack} aria-label="Questions to the organisers">
        <SectionTitle>Questions to the organisers</SectionTitle>
        <BodyText tone="secondary">
          {asked.length === 0
            ? 'Ask about a task or about the contest. Only the organisers see what you ask.'
            : `${String(asked.length)} asked, ${String(answered)} answered.`}
        </BodyText>
        <div className={classes.links}>
          <PageLink to={contestViewSectionPath(org, contest, 'questions')}>
            {asked.length === 0
              ? 'Ask a question'
              : 'Ask a question or read the answers'}
          </PageLink>
        </div>
      </section>
    </Card>
  );
}

/**
 * Read again now and then, so an approval, an invite, extra time or a task
 * released by its own time reaches the page.
 */
function SignedInHome({ org, contest }: { org: string; contest: string }) {
  const queryClient = useQueryClient();
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/home',
      { params: { path: { org, contest } } },
      {
        refetchInterval: ({ state: { data } }) =>
          readWhile(data && awaits(data)) || MEANWHILE_MS,
      },
    ),
  );
  const readAgain = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/home', {
        params: { path: { org, contest } },
      }).queryKey,
    });
  }, [queryClient, org, contest]);

  return (
    <Loaded view={view} rows={4}>
      {(home) => (
        <Home org={org} contest={contest} home={home} onBoundary={readAgain} />
      )}
    </Loaded>
  );
}

/**
 * The person's entry comes first while it is still to settle (to register,
 * to wait on, or refused), and last once they are in, or organise the contest.
 */
function Home({
  org,
  contest,
  home,
  onBoundary,
}: {
  org: string;
  contest: string;
  home: ContestHome;
  onBoundary: () => void;
}) {
  const contestant = home.registration.contestant;
  const approved = contestant?.status === 'approved';
  const settled = approved || home.organises;
  const entry = (
    <Card>
      <YourEntry org={org} contest={contest} home={home} />
    </Card>
  );
  return (
    <Page>
      <PageHeader
        title={home.name}
        links={
          home.organises ? (
            <PageLink to={contestPath(org, contest)}>Back to organising</PageLink>
          ) : undefined
        }
      >
        {home.state === 'draft' && (
          <BodyText tone="secondary">
            This contest is a draft, so only its organisers see it.
          </BodyText>
        )}
        {home.state === 'archived' && (
          <BodyText tone="secondary">
            This contest is archived: its tasks can still be read, and they take no
            submissions.
          </BodyText>
        )}
        {home.description !== '' && <BodyText size="md">{home.description}</BodyText>}
      </PageHeader>
      <Card>
        <div className={classes.stack}>
          <Countdown
            {...contestCountdown(home.start, home.end, home.now)}
            onBoundary={onBoundary}
          />
          <Dates start={home.start} end={home.end} />
        </div>
      </Card>
      {!settled && entry}
      <Card>
        <div className={classes.stack}>
          <SectionTitle>Tasks</SectionTitle>
          <ContestantTaskList
            org={org}
            contest={contest}
            tasks={home.tasks}
            not={notIn(home)}
            standing={home.standing}
          />
        </div>
      </Card>
      {/* The server gives a standing to an approved contestant alone: anyone
          else reads the leaderboards on their own page. */}
      {approved ? (
        <LeaderboardCard org={org} contest={contest} standing={home.standing} />
      ) : (
        <LeaderboardsLink org={org} contest={contest} />
      )}
      <Card>
        <ContestAnnouncements org={org} contest={contest} />
      </Card>
      {approved && <QuestionsCard org={org} contest={contest} />}
      {settled && entry}
    </Page>
  );
}

/** So a visitor whose read at the start failed still sees the tasks. */
const PUBLIC_MS = 60_000;

/**
 * A contest that is not public asks a visitor to sign in first, since it may
 * be one they can see with a session.
 */
function PublicHome({ org, contest }: { org: string; contest: string }) {
  const query = $api.useQuery(
    'get',
    '/api/v1/public/contests/{org}/{contest}',
    { params: { path: { org, contest } } },
    { refetchInterval: PUBLIC_MS },
  );
  const view = queryView(query);

  if (view.state === 'error' && view.error.status === 404) {
    return <SignInPrompt title="Sign in to see this contest" />;
  }
  return (
    <Loaded view={view} rows={4}>
      {(found) => (
        <Page>
          <PageHeader title={found.name}>
            {found.description !== '' && (
              <BodyText size="md">{found.description}</BodyText>
            )}
          </PageHeader>
          <Card>
            <div className={classes.stack}>
              <Countdown
                {...contestCountdown(found.start, found.end)}
                onBoundary={() => void query.refetch()}
              />
              <Dates start={found.start} end={found.end} />
              <BodyText>Sign in to register for this contest.</BodyText>
              <SignInButtons />
            </div>
          </Card>
          <Card>
            <div className={classes.stack}>
              <SectionTitle>Tasks</SectionTitle>
              <TaskList org={org} contest={contest} tasks={found.tasks} />
            </div>
          </Card>
          <LeaderboardsLink org={org} contest={contest} />
        </Page>
      )}
    </Loaded>
  );
}

/** A contest's page for a contestant or a visitor, at one address for both. */
export function ContestHomePage() {
  const { org, contest } = useContestParams();
  // A link to one of its announcements, such as a public answer's, lands on it.
  useAnchor();
  return (
    <BySession
      signedIn={<SignedInHome org={org} contest={contest} />}
      visitor={<PublicHome org={org} contest={contest} />}
    />
  );
}
