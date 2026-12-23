import { lazy, Suspense, type ComponentType, type ReactNode } from 'react';
import {
  createBrowserRouter,
  Outlet,
  useParams,
  useRouteError,
  type RouteObject,
} from 'react-router';
import { AppShell } from '@/ui/shell/AppShell';
import { LiveProvider } from '@/live';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { LeaveQuestion } from '@/ui/LeaveGuard';
import { NotFound } from '@/ui/feedback/NotFound';
import { HomePage, InviteLink, InvitesPage } from '@/features/home';
import { LoginPage } from '@/features/auth';
import { AccountPage } from '@/features/account';
import {
  ContestHomePage,
  LeaderboardsPage,
  QuestionsPage,
  TaskStatementPage,
} from '@/features/contest';
import type * as Organise from '@/features/organise';
import { RequireSession, SessionExpiredModal, SessionProvider } from '@/session';
import { CONTEST_SECTIONS, ORG_SECTIONS, TASK_SECTIONS } from '@/lib/sections';

/**
 * A page of the organisers', whose code is fetched as the first of them is
 * opened. Not the router's own `lazy`, which leaves the page blank, without its
 * header, when a deploy has taken the file away.
 */
function organise(pick: (pages: typeof Organise) => ComponentType): ReactNode {
  const Page = lazy(async () => ({
    default: pick(await import('@/features/organise')),
  }));
  return (
    <Suspense fallback={<PageSkeleton rows={6} />}>
      <Page />
    </Suspense>
  );
}

const ORG = ':org';
const CONTEST = `${ORG}/contests/:contest`;
const TASK = `${CONTEST}/tasks/:task`;

/** A route for each section, from the list that also draws its card and crumb. */
const sectionRoutes: RouteObject[] = [
  ...ORG_SECTIONS.map((section) => ({
    path: `${ORG}/${section.segment}`,
    element: organise((pages) => pages.ORG_SECTION_PAGES[section.key]),
  })),
  ...CONTEST_SECTIONS.map((section) => ({
    path: `${CONTEST}/${section.segment}`,
    element: organise((pages) => pages.CONTEST_SECTION_PAGES[section.key]),
  })),
  ...TASK_SECTIONS.map((section) => ({
    path: `${TASK}/${section.segment}`,
    element: organise((pages) => pages.TASK_SECTION_PAGES[section.key]),
  })),
];

/** The session sits above the error boundary, so an error page still knows who you are. */
function SessionRoot() {
  return (
    <SessionProvider>
      <LiveProvider>
        <Outlet />
        <LeaveQuestion />
        <SessionExpiredModal />
      </LiveProvider>
    </SessionProvider>
  );
}

/**
 * A page holds what is typed and asked about its org, contest, task or
 * workflow, so another one's page starts afresh, though its route is the same.
 */
function ShellLayout() {
  const { org, contest, task, owner, name } = useParams();
  return (
    <AppShell>
      <Outlet key={[org, contest, task, owner, name].join('/')} />
    </AppShell>
  );
}

/** A page threw: the shell stays, so the person can leave. */
function ShellError() {
  const error = useRouteError();
  return (
    <AppShell>
      <ErrorBlock error={error} onRetry={() => window.location.reload()} />
    </AppShell>
  );
}

/** The shell itself threw, which leaves nothing to render it inside. */
function BareError() {
  const error = useRouteError();
  return <ErrorBlock error={error} onRetry={() => window.location.reload()} />;
}

export const routes: RouteObject[] = [
  {
    path: '/',
    element: <SessionRoot />,
    errorElement: <BareError />,
    children: [
      {
        element: <ShellLayout />,
        errorElement: <ShellError />,
        children: [
          { index: true, element: <HomePage /> },
          { path: 'login', element: <LoginPage /> },
          // One address for visitors and the signed in; each page reads what the caller may see.
          { path: 'contests/:org/:contest', element: <ContestHomePage /> },
          {
            path: 'contests/:org/:contest/leaderboards',
            element: <LeaderboardsPage />,
          },
          {
            path: 'contests/:org/:contest/leaderboards/:leaderboard',
            element: <LeaderboardsPage />,
          },
          { path: 'contests/:org/:contest/questions', element: <QuestionsPage /> },
          {
            path: 'contests/:org/:contest/tasks/:task',
            element: <TaskStatementPage />,
          },
          // The invite mail's link; InviteLink keeps its token out of a sign-in's `?next=`.
          {
            path: 'invites',
            element: <InviteLink />,
            children: [
              {
                element: <RequireSession />,
                children: [{ index: true, element: <InvitesPage /> }],
              },
            ],
          },
          {
            element: <RequireSession />,
            children: [
              { path: 'account', element: <AccountPage /> },
              { path: 'workflows', element: organise((pages) => pages.WorkflowsPage) },
              {
                path: 'workflows/:owner/:name',
                element: organise((pages) => pages.WorkflowPage),
              },
              // The deploy proxy sends exactly /orgs and /orgs/... to this app.
              {
                path: 'orgs',
                children: [
                  { index: true, element: organise((pages) => pages.OrgsPage) },
                  { path: 'new', element: organise((pages) => pages.NewOrgPage) },
                  { path: ORG, element: organise((pages) => pages.OrgPage) },
                  { path: CONTEST, element: organise((pages) => pages.ContestPage) },
                  { path: TASK, element: organise((pages) => pages.TaskPage) },
                  {
                    path: `${TASK}/regrades/:regrade`,
                    element: organise((pages) => pages.RegradePage),
                  },
                  ...sectionRoutes,
                ],
              },
            ],
          },
          { path: '*', element: <NotFound /> },
        ],
      },
    ],
  },
];

export const router = createBrowserRouter(routes);
