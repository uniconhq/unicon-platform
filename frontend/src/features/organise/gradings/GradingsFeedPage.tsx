import { useState, type SubmitEvent } from 'react';
import { useSearchParams } from 'react-router';
import { $api, queryView } from '@/api/query';
import type { OrganisedContestant } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Checkbox } from '@/ui/Checkbox';
import { PageLink } from '@/ui/PageLink';
import { SectionTitle } from '@/ui/SectionTitle';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { Group, Stack } from '@/ui/layout';
import { useContestParams } from '@/lib/route-params';
import { CONTEST_SECTIONS, sectionOf } from '@/lib/sections';
import { counted } from '@/lib/counted';
import { useContestants } from '../contestants/contestants';
import { SectionPage } from '../shared/SectionPage';
import { GradingsList } from './GradingsList';
import { RegradeSummaries } from './RegradeSummaries';
import { IN_PAGES, PAGE } from './pages';
import { useQueue } from './queue-depth';
import { CHANGE_WORDS, regradedTask, useRegrades } from './regrades';
import {
  FAILED_SEARCH,
  STATUS,
  STATUSES,
  feedQuery,
  readFilters,
  withFilter,
  type FilterKey,
  type Filters,
} from './feed';
import classes from './feed.module.css';

type ContestPath = { org: string; contest: string };

/**
 * The contest's tasks by name, for the filter, and those the caller manages,
 * for Rejudge. The rows carry each task's letter, so the feed reads nothing
 * else for one.
 */
function useTasks(path: ContestPath): { names: string[]; managed: string[] } {
  const view = queryView(
    $api.useQuery('get', '/api/v1/orgs/{org}/contests/{contest}/tasks', {
      params: { path },
    }),
  );
  if (view.state === 'ready') {
    return {
      names: view.data.map((task) => task.name),
      managed: view.data.filter((task) => task.may_manage).map((task) => task.name),
    };
  }
  return { names: [], managed: [] };
}

function useContestantList(path: ContestPath): OrganisedContestant[] {
  return useContestants(path.org, path.contest).data ?? [];
}

/** The failed ones link to themselves unless the feed already shows them. */
function QueueDepthPanel({
  path,
  showingFailed,
}: {
  path: ContestPath;
  showingFailed: boolean;
}) {
  const view = queryView(useQueue(path));
  return (
    <Stack gap="sm">
      <SectionTitle>Waiting to be graded</SectionTitle>
      {view.state === 'loading' && <PageSkeleton rows={1} />}
      {view.state === 'error' && (
        <ErrorBlock error={view.error} onRetry={view.retry} compact />
      )}
      {view.state === 'ready' && (
        <dl className={classes.queue} aria-label="Waiting to be graded">
          <div>
            <dt>{STATUS.queued}</dt>
            <dd>{view.data.queued}</dd>
          </div>
          <div>
            <dt>{STATUS.dispatched}</dt>
            <dd>{view.data.dispatched}</dd>
          </div>
        </dl>
      )}
      {view.state === 'ready' && (
        <div aria-label="Failed gradings" role="group">
          <BodyText>
            {view.data.failed === 0
              ? 'No grading failed on Unicon’s side.'
              : `${counted(view.data.failed, 'grading')} failed on Unicon’s side.`}
          </BodyText>
          {view.data.failed > 0 && (
            <BodyText tone="secondary">
              Unicon tries a failed grading again once by itself. If that fails too, it
              waits for you to retry or cancel it.
              {!showingFailed && (
                <>
                  {' '}
                  <PageLink to={`?${FAILED_SEARCH}`}>Show the failed gradings</PageLink>
                </>
              )}
            </BodyText>
          )}
        </div>
      )}
    </Stack>
  );
}

/**
 * A choice applies at once; a username applies once sent, so the feed is not
 * read again on every key.
 */
function FilterBar({
  filters,
  tasks,
  contestants,
}: {
  filters: Filters;
  tasks: { value: string; label: string }[];
  contestants: OrganisedContestant[];
}) {
  const [search, setSearch] = useSearchParams();
  const [user, setUser] = useState(filters.user ?? '');
  const [shownUser, setShownUser] = useState(filters.user);
  // The address changed under the field, by the back button or a clear.
  if (shownUser !== filters.user) {
    setShownUser(filters.user);
    setUser(filters.user ?? '');
  }

  const set = (key: FilterKey, value: string) =>
    setSearch(withFilter(search, key, value));

  const submitUser = (event: SubmitEvent) => {
    event.preventDefault();
    set('user', user);
  };

  /** A filter set in the address that the lists do not hold stays choosable. */
  const keep = (options: { value: string; label: string }[], value: string | null) =>
    value === null || options.some((option) => option.value === value)
      ? options
      : [...options, { value, label: value }];

  const regrade = filters.regrade !== null;
  const contestantOptions = contestants
    .map((contestant) => ({ value: contestant.id, label: contestant.display_name }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const teams = contestants.some((contestant) => contestant.members.length > 1);
  const anySet = Object.values(filters).some((value) => value !== null);

  return (
    <Group gap="sm" align="flex-end">
      {regrade ? (
        <Select
          label="What the regrade did"
          value={filters.change ?? ''}
          options={Object.entries(CHANGE_WORDS).map(([value, label]) => ({
            value,
            label,
          }))}
          placeholder="Every submission it graded"
          onChange={(value) => set('change', value)}
        />
      ) : (
        <>
          <Select
            label="Task"
            value={filters.task ?? ''}
            options={keep(tasks, filters.task)}
            placeholder="Every task"
            onChange={(value) => set('task', value)}
          />
          <Select
            label="Status"
            value={filters.status ?? ''}
            options={STATUSES.map((status) => ({
              value: status,
              label: STATUS[status],
            }))}
            placeholder="Every status"
            onChange={(value) => set('status', value)}
          />
          <Checkbox
            label="Latest attempts only"
            checked={filters.latest !== null}
            onChange={(checked) => set('latest', checked ? 'true' : '')}
          />
        </>
      )}
      {(contestantOptions.length > 0 || filters.contestant !== null) && (
        <Select
          label="Contestant"
          value={filters.contestant ?? ''}
          options={keep(contestantOptions, filters.contestant)}
          placeholder="Every contestant"
          onChange={(value) => set('contestant', value)}
        />
      )}
      <form
        className={classes.user}
        onSubmit={submitUser}
        aria-label="By who submitted"
      >
        <TextInput
          label="Submitted by"
          placeholder="A username"
          description={
            teams ? 'Finds the submissions one member of a team made.' : undefined
          }
          value={user}
          onChange={setUser}
        />
        <Button type="submit" variant="secondary">
          Filter
        </Button>
      </form>
      {anySet && <PageLink to="?">Clear filters</PageLink>}
    </Group>
  );
}

/**
 * Every grading of the contest, newest first, for anyone with a role at the
 * contest or one of its tasks. Rejudge asks which task in its confirmation,
 * the one the feed is filtered to chosen to begin with.
 */
export function GradingsFeedPage() {
  const path = useContestParams();
  const [search] = useSearchParams();
  const filters = readFilters(search);
  const tasks = useTasks(path);
  const contestants = useContestantList(path);
  const gradings = $api.useInfiniteQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/gradings',
    { params: { path, query: feedQuery(filters) } },
    {
      ...IN_PAGES,
      // A regrade's list is given whole or cut short, never in pages.
      ...(filters.regrade !== null && { getNextPageParam: () => undefined }),
    },
  );
  const total = useQueue(path).data?.total;
  const filtered = Object.values(filters).some((value) => value !== null);
  const regrade = useRegrades(path).data?.find((found) => found.id === filters.regrade);

  return (
    <SectionPage section={sectionOf(CONTEST_SECTIONS, 'gradings')}>
      <Card>
        <QueueDepthPanel
          path={path}
          showingFailed={filters.status === 'system_error' && filters.latest === true}
        />
      </Card>
      <RegradeSummaries path={path} />
      <Card>
        <Stack gap="sm">
          <SectionTitle>
            {filters.regrade === null
              ? 'Every grading'
              : regrade === undefined
                ? 'What a regrade changed'
                : `What the regrade of ${regradedTask(regrade)} changed`}
          </SectionTitle>
          {filters.regrade !== null && (
            <BodyText tone="secondary">
              Each submission it graded, with its result before the regrade and after
              it. <PageLink to="?">Show every grading</PageLink>
            </BodyText>
          )}
          <FilterBar
            filters={filters}
            tasks={tasks.names.map((name) => ({ value: name, label: name }))}
            contestants={contestants}
          />
          <GradingsList
            path={path}
            gradings={gradings}
            total={filtered ? undefined : total}
            showTask
            rejudge={{
              tasks: tasks.managed,
              task: filters.task,
            }}
            empty={
              filters.regrade !== null
                ? 'No submission of this regrade matches.'
                : filtered
                  ? 'No grading matches these filters.'
                  : 'Nothing has been graded yet.'
            }
            footer={(entries) =>
              filters.regrade !== null &&
              entries.length >= PAGE && (
                <BodyText tone="secondary">
                  Only {PAGE} of its submissions. Filter to reach the others.
                </BodyText>
              )
            }
          />
        </Stack>
      </Card>
    </SectionPage>
  );
}
