import { useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { Chip } from '@/ui/Chip';
import { ListCard, type ListRow } from '@/ui/ListCard';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import {
  STANDING_WORD,
  byWhatMattersNow,
  datesLine,
  standingOf,
} from '../shared/contest-state';
import { contestPath } from '@/lib/organiser-paths';
import { serverNow } from '@/lib/time';
import { CreateButton } from '../shared/Create';
import { useOrgMay } from '../shared/may';

const CONTESTS = '/api/v1/orgs/{org}/contests';

type Dated = Parameters<typeof standingOf>[0];

function Standing({ contest }: { contest: Dated }) {
  const now = serverNow();
  const standing = standingOf(contest, now);
  return (
    <>
      <Chip tone={standing === 'live' ? 'live' : 'quiet'}>
        {STANDING_WORD[standing]}
      </Chip>
      <span>{datesLine(contest, now)}</span>
    </>
  );
}

/** The state and dates the list gives, or null for a contest whose settings cannot be read. */
function datedOf(listed: {
  state: Dated['state'] | null;
  start: string | null;
  end: string | null;
}): Dated | null {
  const { state, start, end } = listed;
  return state === null || start === null || end === null
    ? null
    : { state, start, end };
}

/**
 * An org's contests as a list card, those running now first, each row its
 * state and the date that matters, as the list gives them; "New contest" at
 * the bottom when the server says the caller may make one. The list holds
 * the contests the caller holds a role in, as the server answers it.
 */
export function OrgContests({ org }: { org: string }) {
  const manages = useOrgMay(org).create_contest;
  const queryClient = useQueryClient();
  const listKey = $api.queryOptions('get', CONTESTS, {
    params: { path: { org } },
  }).queryKey;
  const view = queryView($api.useQuery('get', CONTESTS, { params: { path: { org } } }));
  const create = $api.useMutation('post', CONTESTS, {
    onSuccess: () => queryClient.invalidateQueries({ queryKey: listKey }),
  });

  const now = serverNow();
  const rows: ListRow[] =
    view.state === 'ready'
      ? byWhatMattersNow(
          view.data.map((listed) => ({ name: listed.name, contest: datedOf(listed) })),
          now,
        ).map(({ name, contest }) => ({
          key: name,
          to: contestPath(org, name),
          name,
          text: name,
          detail:
            contest === null ? (
              <BodyText tone="secondary">Its settings cannot be read</BodyText>
            ) : (
              <Standing contest={contest} />
            ),
        }))
      : [];

  return (
    <ListCard
      title="Contests"
      rows={rows}
      empty="No contests yet."
      notice={
        view.state === 'error' && <ErrorBlock error={view.error} onRetry={view.retry} />
      }
      body={
        view.state === 'loading' ? (
          <PageSkeleton rows={3} />
        ) : view.state === 'error' ? (
          <></>
        ) : undefined
      }
      action={
        manages ? (
          <CreateButton
            openLabel="New contest"
            second={{
              label: 'Title',
              description:
                'Shown on the contest’s pages. Left empty, its name is shown.',
            }}
            submitLabel="Create contest"
            pending={create.isPending}
            error={create.error}
            onOpen={create.reset}
            onSubmit={async (name, title) => {
              await create.mutateAsync({
                params: { path: { org } },
                body: { name, title: title === '' ? null : title },
              });
            }}
          />
        ) : undefined
      }
    />
  );
}
