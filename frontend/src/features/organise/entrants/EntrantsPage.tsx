import { useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { isApiError, type ApiError } from '@/api/problem';
import { useChange } from '@/api/change';
import { $api, queryView } from '@/api/query';
import type { OrganisedEntrant } from '@/api/schema';
import type { EntrantStatus } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { Modal } from '@/ui/Modal';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { memberName, STATUS_WORD, wayText } from '@/lib/entrants';
import { useContestParams } from '@/lib/route-params';
import { CONTEST_SECTIONS, contestSectionPath, sectionOf } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { PageLink } from '@/ui/PageLink';
import { Group, Stack } from '@/ui/layout';
import { usePlaceMay } from '../shared/may';
import { AnswerPanel, Question } from '../shared/SaveAnswer';
import { SectionPage } from '../shared/SectionPage';
import { ManageEntrant } from './ManageEntrant';
import {
  ENTRANTS,
  ENTRANT,
  entrantsLine,
  minutesOf,
  useEntrants,
  type Path,
} from './entrants';
import tableClasses from '@/ui/table.module.css';
import classes from './entrants.module.css';

/** How often the list is read again, since nothing pushes a change of entrant. */
const POLL_MS = 30_000;
const STATUS_PARAM = 'status';

/** The refusals that mean the list is behind: an entrant or a member moved on. */
const BEHIND = new Set([
  'wrong_status',
  'not_found',
  'entrant_has_submissions',
  'entrant_full',
  'in_entrant',
]);

const ORDER: EntrantStatus[] = [
  'pending',
  'approved',
  'rejected',
  'removed',
  'withdrawn',
];

function extensionText(entrant: OrganisedEntrant): string {
  if (entrant.time_extension <= 0) return '—';
  const minutes = `${String(minutesOf(entrant.time_extension))} min`;
  return entrant.extension_tasks === null
    ? `${minutes} on every task`
    : `${minutes} on ${entrant.extension_tasks.join(', ')}`;
}

/**
 * For a manager in a contest of teams, removing a member or moving them to
 * another entrant is asked first in the manage dialog.
 */
function Members({ entrant }: { entrant: OrganisedEntrant }) {
  return (
    <ul className={classes.members} aria-label={`Members of ${entrant.display_name}`}>
      {entrant.members.map((member) => (
        <li key={member.user_id} className={classes.person}>
          <span>{memberName(member)}</span>
          {member.user?.email !== undefined && member.user.email !== null && (
            <BodyText tone="secondary" mono>
              {member.user.email}
            </BodyText>
          )}
          <BodyText tone="secondary">{wayText(member, 'a manager')}</BodyText>
        </li>
      ))}
      {entrant.invites.map((invited) => (
        <li key={invited.invite} className={classes.person}>
          <span>{invited.username ?? invited.email ?? 'Someone'}</span>
          <BodyText tone="secondary">
            Invited, not joined yet. The invite expires on{' '}
            {formatDateTime(invited.expires_at)}.
          </BodyText>
        </li>
      ))}
    </ul>
  );
}

function Registration({
  entrant,
  teams,
}: {
  entrant: OrganisedEntrant;
  teams: boolean;
}) {
  return (
    <div className={classes.person}>
      <span>{STATUS_WORD[entrant.status]}</span>
      {entrant.reason !== null && (
        <BodyText tone="secondary">{entrant.reason}</BodyText>
      )}
      {!entrant.complete && entrant.status === 'pending' && (
        <BodyText tone="secondary">Too few members to be approved yet.</BodyText>
      )}
      {teams && entrant.locked && <BodyText tone="secondary">Team fixed</BodyText>}
      <BodyText tone="meta">
        Registered {formatDateTime(entrant.registered_at)}
      </BodyText>
    </div>
  );
}

function Reject({
  name,
  reason,
  onReason,
  pending,
  onReject,
  onCancel,
}: {
  name: string;
  reason: string;
  onReason: (reason: string) => void;
  pending: boolean;
  onReject: () => void;
  onCancel: () => void;
}) {
  return (
    <form
      className={classes.inline}
      aria-label={`Reject ${name}`}
      onSubmit={(event) => {
        event.preventDefault();
        onReject();
      }}
    >
      <TextInput
        label="Reason"
        description="Its members read this on the contest's page."
        value={reason}
        onChange={onReason}
        readOnly={pending}
        required
        autoFocus
      />
      <Group gap={6} align="stretch">
        <Button size="xs" type="submit" loading={pending}>
          Reject
        </Button>
        <Button size="xs" variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </Group>
    </form>
  );
}

/**
 * One entrant. A manager may not approve one while it is short of people.
 * Each answer reads the list again and puts the focus back on the row.
 */
function Row({
  path,
  entrant,
  entrants,
  teams,
  manages,
}: {
  path: Path;
  entrant: OrganisedEntrant;
  entrants: OrganisedEntrant[];
  teams: boolean;
  manages: boolean;
}) {
  const queryClient = useQueryClient();
  const here = { ...path, entrant_id: entrant.id };
  const approve = $api.useMutation('post', `${ENTRANT}/approve` as const);
  const reject = $api.useMutation('post', `${ENTRANT}/reject` as const);
  const reopen = $api.useMutation('post', `${ENTRANT}/reopen` as const);
  const remove = $api.useMutation('post', `${ENTRANT}/remove` as const);
  const row = useRef<HTMLTableRowElement>(null);
  const change = useChange({
    reread: () =>
      queryClient.invalidateQueries({
        queryKey: $api.queryOptions('get', ENTRANTS, { params: { path } }).queryKey,
      }),
    behind: BEHIND,
    focus: row,
  });
  const [open, setOpen] = useState<'reject' | 'remove' | 'manage' | null>(null);
  const [reason, setReason] = useState('');
  const name = entrant.display_name;
  const { pending, error } = change;
  // What the row's dialog changes, named on its button rather than a bare "Manage".
  const changes = teams ? 'name, members and extra time' : 'extra time';

  const show = (next: typeof open) => {
    change.dismiss();
    setOpen(next);
  };

  const decide = async (key: string, made: () => Promise<unknown>) => {
    const outcome = await change.run(key, made);
    if (outcome.ok) setOpen(null);
  };

  // Approving an entrant whose extra time outlasts hidden results already
  // shown asks first, as giving that extra time does.
  const [approving, setApproving] = useState<ApiError | null>(null);
  const sendApprove = (confirm: boolean) => {
    setApproving(null);
    void decide('approve', async () => {
      try {
        await approve.mutateAsync({
          params: { path: here },
          ...(confirm ? { body: { confirm } } : {}),
        });
      } catch (caught) {
        if (isApiError(caught) && caught.code === 'confirmation_required') {
          setApproving(caught);
          return;
        }
        throw caught;
      }
    });
  };

  return (
    <tr ref={row} tabIndex={-1}>
      <th scope="row">
        <div className={classes.person}>
          {teams && <strong>{name}</strong>}
          <Members entrant={entrant} />
        </div>
      </th>
      <td>
        <Registration entrant={entrant} teams={teams} />
      </td>
      <td>{extensionText(entrant)}</td>
      {manages && (
        <td>
          <Group gap={6} align="stretch">
            {entrant.status === 'pending' && (
              <>
                <Button
                  size="xs"
                  label={`Approve ${name}`}
                  loading={pending === 'approve'}
                  disabled={!entrant.complete}
                  onClick={() => sendApprove(false)}
                >
                  Approve
                </Button>
                <Button
                  size="xs"
                  variant="secondary"
                  label={`Reject ${name}`}
                  onClick={() => show('reject')}
                >
                  Reject
                </Button>
              </>
            )}
            {entrant.status === 'rejected' && (
              <Button
                size="xs"
                variant="secondary"
                label={`Undo the rejection of ${name}`}
                loading={pending === 'reopen'}
                onClick={() =>
                  void decide('reopen', () =>
                    reopen.mutateAsync({ params: { path: here } }),
                  )
                }
              >
                Undo rejection
              </Button>
            )}
            {entrant.status === 'approved' && (
              <Button
                size="xs"
                variant="danger"
                label={`Remove ${name}`}
                onClick={() => show('remove')}
              >
                Remove
              </Button>
            )}
            <Button
              size="xs"
              variant="secondary"
              label={`Change the ${changes} of ${name}`}
              onClick={() => show('manage')}
            >
              {teams ? 'Name, members, extra time' : 'Extra time'}
            </Button>
          </Group>
          {open === 'reject' && (
            <Reject
              name={name}
              reason={reason}
              onReason={setReason}
              pending={pending === 'reject'}
              onReject={() =>
                void decide('reject', () =>
                  reject.mutateAsync({ params: { path: here }, body: { reason } }),
                )
              }
              onCancel={() => show(null)}
            />
          )}
          {approving !== null && (
            <AnswerPanel role="alert">
              <Question
                error={approving}
                confirmWord="Approve all the same"
                onConfirm={() => sendApprove(true)}
                onCancel={() => setApproving(null)}
              />
            </AnswerPanel>
          )}
          {error !== null && open !== 'remove' && open !== 'manage' && (
            <ErrorBlock error={error} compact alert heading="Couldn’t do that" />
          )}
          <ConfirmDialog
            opened={open === 'remove'}
            onClose={() => show(null)}
            title={`Remove ${name}?`}
            confirm="Remove"
            variant="danger"
            loading={pending === 'remove'}
            error={error}
            refused="Couldn’t do that"
            onConfirm={() =>
              void decide('remove', () =>
                remove.mutateAsync({ params: { path: here } }),
              )
            }
          >
            <BodyText>
              {teams ? 'Its members' : name} can no longer submit or ask. What was
              submitted stays, and so does its place on the leaderboards.
            </BodyText>
          </ConfirmDialog>
          <Modal
            opened={open === 'manage'}
            onClose={() => show(null)}
            title={`${name}: ${changes}`}
          >
            {open === 'manage' && (
              <ManageEntrant
                path={path}
                entrant={entrant}
                entrants={entrants}
                teams={teams}
                change={change}
                onClose={() => show(null)}
              />
            )}
          </Modal>
        </td>
      )}
    </tr>
  );
}

/**
 * Every entrant of one contest, for its organisers; an observer reads the
 * table alone. Invites to enter are made under How people enter.
 */
export function EntrantsPage() {
  const { org, contest } = useContestParams();
  const path = { org, contest };
  const manages = usePlaceMay({ kind: 'contest', org, contest }).manage;
  const [search, setSearch] = useSearchParams();
  const status = search.get(STATUS_PARAM);
  const view = queryView(useEntrants(org, contest, { every: POLL_MS }));

  const filter = (value: string) => {
    const next = new URLSearchParams(search);
    if (value === '') next.delete(STATUS_PARAM);
    else next.set(STATUS_PARAM, value);
    setSearch(next);
  };

  return (
    <SectionPage
      section={sectionOf(CONTEST_SECTIONS, 'entrants')}
      links={
        <PageLink to={contestSectionPath(org, contest, 'entry')}>
          How people enter
        </PageLink>
      }
    >
      <Card>
        <Loaded view={view} rows={4}>
          {(entrants) => {
            const teams = entrants.some((entrant) => entrant.name !== null);
            const shown =
              status === null
                ? entrants
                : entrants.filter((entrant) => entrant.status === status);
            const options = ORDER.map((value) => ({
              value,
              label: `${STATUS_WORD[value]} (${String(entrants.filter((one) => one.status === value).length)})`,
            }));
            return (
              <Stack gap="sm">
                <BodyText>{entrantsLine(entrants)}</BodyText>
                {entrants.length > 0 && (
                  <Group gap="sm" align="flex-end">
                    <Select
                      label="Show"
                      value={status ?? ''}
                      options={options}
                      placeholder={`Every entrant (${String(entrants.length)})`}
                      onChange={filter}
                    />
                  </Group>
                )}
                {entrants.length > 0 &&
                  (shown.length === 0 ? (
                    <BodyText tone="secondary">No entrants have this status.</BodyText>
                  ) : (
                    <div className={tableClasses.scroll}>
                      <table className={tableClasses.table} aria-label="Entrants">
                        <thead>
                          <tr>
                            <th scope="col">{teams ? 'Entrant' : 'Person'}</th>
                            <th scope="col">Registration</th>
                            <th scope="col">Extra time</th>
                            {manages && <th scope="col">Actions</th>}
                          </tr>
                        </thead>
                        <tbody>
                          {shown.map((entrant) => (
                            <Row
                              key={entrant.id}
                              path={path}
                              entrant={entrant}
                              entrants={entrants}
                              teams={teams}
                              manages={manages}
                            />
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ))}
              </Stack>
            );
          }}
        </Loaded>
      </Card>
    </SectionPage>
  );
}
