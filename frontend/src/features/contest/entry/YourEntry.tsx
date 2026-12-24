import { useRef, useState, type SubmitEvent } from 'react';
import { useQueryClient, type Query } from '@tanstack/react-query';
import { useChange, type Change } from '@/api/change';
import { $api } from '@/api/query';
import type { ContestHome, Contestant, Invitation, MyEntry } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { SectionTitle } from '@/ui/SectionTitle';
import { TextInput } from '@/ui/TextInput';
import { InviteForm, type Target } from '@/ui/InviteForm';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group } from '@/ui/layout';
import { useMe } from '@/session';
import {
  inTeams,
  lockSentence,
  memberName,
  sizeSentence,
  wayText,
} from '@/lib/contestants';
import { formatDateTime } from '@/lib/time';
import { counted } from '@/lib/counted';
import classes from './entry.module.css';

type Path = { org: string; contest: string };

/** Refusals that mean the page is behind: an invite, a team or a place moved on. */
const BEHIND = new Set([
  'not_found',
  'in_contestant',
  'contestant_full',
  'roster_locked',
  'contestant_changed',
  'wrong_status',
  'invite_expired',
]);

/** Whether a read is one of this contest's, which a change of entry may change. */
function ofContest(query: Query, { org, contest }: Path): boolean {
  const [, path, init] = query.queryKey as [unknown, unknown, unknown];
  if (typeof path !== 'string' || !path.includes('/contests/{contest}')) return false;
  const params = (init as { params?: { path?: Partial<Path> } } | undefined)?.params
    ?.path;
  return params?.org === org && params.contest === contest;
}

type Standing = { title: string; message: string };

function standing(contestant: Contestant, entry: MyEntry): Standing {
  const team = inTeams(entry);
  switch (contestant.status) {
    case 'pending':
      if (!contestant.complete) {
        return {
          title: 'Your team is not complete yet',
          message: `A team needs at least ${String(entry.fewest)} people before it can be approved. ${
            contestant.locked
              ? 'Your team is fixed now, so ask the organisers to add the others.'
              : 'Invite the others below.'
          }`,
        };
      }
      return {
        title: team
          ? 'Your team’s registration is waiting'
          : 'Your registration is waiting',
        message: 'An organiser decides it. This page moves on when they do.',
      };
    case 'rejected':
      return {
        title: team
          ? 'Your team’s registration was not accepted'
          : 'Your registration was not accepted',
        message: contestant.reason ?? 'The organisers gave no reason.',
      };
    case 'approved':
      return team
        ? {
            title: 'Your team is in',
            message:
              'Any member submits to any task that is open. The team’s submissions, its extra time and its questions are shared by everyone in it.',
          }
        : { title: 'You are in', message: 'Submit to any task that is open.' };
    case 'removed':
      return {
        title: team
          ? 'Your team was removed from this contest'
          : 'You were removed from this contest',
        message: 'What was submitted stays, and nothing more can be added to it.',
      };
  }
}

/**
 * A status the page reads out. After the person's own change the focus is on
 * the section around it, whose button has gone.
 */
function Status({ title, message, onRetry }: Standing & { onRetry?: () => void }) {
  return (
    <div className={classes.panel} role="status" aria-label="Registration">
      <BodyText>{title}</BodyText>
      <BodyText tone="secondary">{message}</BodyText>
      {onRetry !== undefined && (
        <div>
          <Button size="xs" variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        </div>
      )}
    </div>
  );
}

function refusedStanding(entry: MyEntry): Standing {
  if (!entry.registration_open) {
    return {
      title: 'Registration is closed',
      message: 'This contest is not taking registrations right now.',
    };
  }
  if (entry.refused === null) {
    return {
      title: 'You cannot register',
      message: 'This contest is not taking your registration.',
    };
  }
  return { title: 'You cannot register', message: entry.refused.detail };
}

function RegisterForm({
  path,
  entry,
  change,
}: {
  path: Path;
  entry: MyEntry;
  change: Change;
}) {
  const register = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/contestants',
  );
  const team = inTeams(entry);
  const [name, setName] = useState('');
  const [code, setCode] = useState('');

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    void change.run('register', () =>
      register.mutateAsync({
        params: { path },
        body: {
          name: team ? name.trim() : null,
          code: entry.asks_code ? code : null,
        },
      }),
    );
  };

  return (
    <form
      className={classes.form}
      aria-label={team ? 'Register a team' : 'Register'}
      onSubmit={submit}
    >
      {team && (
        <BodyText tone="secondary">
          {sizeSentence(entry)} You register a team and invite the others to it; each of
          them joins by accepting.
        </BodyText>
      )}
      {team && <TextInput label="Team name" value={name} onChange={setName} required />}
      {entry.asks_code && (
        <TextInput
          label="Contest code"
          description="The code the organisers gave you."
          value={code}
          onChange={setCode}
          required
        />
      )}
      <Group gap={6}>
        <Button type="submit" loading={change.pending === 'register'}>
          {team ? 'Register the team' : 'Register'}
        </Button>
      </Group>
    </form>
  );
}

/**
 * For someone in a team already, accepting moves them, and is off when the
 * server says their own team can no longer lose them.
 */
function Invitations({ entry, change }: { entry: MyEntry; change: Change }) {
  const accept = $api.useMutation('post', '/api/v1/me/invites/{invite_id}/accept');
  const decline = $api.useMutation('post', '/api/v1/me/invites/{invite_id}/decline');
  const [code, setCode] = useState('');
  const own = entry.contestant;
  const stuck = entry.may.move;
  const busy = change.pending !== null;
  const needsCode =
    entry.asks_code && entry.invitations.some((one) => !one.by_organiser);

  if (entry.invitations.length === 0) return null;
  return (
    <>
      <SectionTitle order={3}>Invites for you</SectionTitle>
      {own !== null && (
        <BodyText tone="secondary">
          {stuck ??
            `Accepting one moves you out of ${own.display_name} and into the team that invited you.`}
        </BodyText>
      )}
      {needsCode && stuck === null && (
        <TextInput
          label="Contest code"
          description="Joining a team that invited you still needs the contest’s code."
          value={code}
          onChange={setCode}
        />
      )}
      <ul className={classes.list} aria-label="Invites for you">
        {entry.invitations.map((invitation: Invitation) => {
          const into = invitation.contestant.name;
          return (
            <li key={invitation.invite} className={classes.item}>
              <div className={classes.who}>
                <span className={classes.name}>{into}</span>
                <BodyText tone="secondary">
                  {invitation.by_organiser
                    ? 'The organisers invited you into this team.'
                    : 'A member invited you to join them.'}{' '}
                  It expires on {formatDateTime(invitation.expires_at)}.
                </BodyText>
              </div>
              <Group gap={6}>
                <Button
                  size="xs"
                  label={`Join ${into}`}
                  loading={change.pending === `accept:${invitation.invite}`}
                  disabled={busy}
                  refused={stuck}
                  onClick={() =>
                    void change.run(`accept:${invitation.invite}`, () =>
                      accept.mutateAsync({
                        params: { path: { invite_id: invitation.invite } },
                        body: {
                          code:
                            needsCode && !invitation.by_organiser && code !== ''
                              ? code
                              : null,
                        },
                      }),
                    )
                  }
                >
                  Join
                </Button>
                <Button
                  size="xs"
                  variant="secondary"
                  label={`Decline the invite to ${into}`}
                  loading={change.pending === `decline:${invitation.invite}`}
                  disabled={busy}
                  onClick={() =>
                    void change.run(`decline:${invitation.invite}`, () =>
                      decline.mutateAsync({
                        params: { path: { invite_id: invitation.invite } },
                      }),
                    )
                  }
                >
                  Decline
                </Button>
              </Group>
            </li>
          );
        })}
      </ul>
    </>
  );
}

/**
 * Off when the server says no invite can be sent now: the team is full,
 * counting the invites waiting, or fixed.
 */
function InviteToTeam({
  path,
  refused,
  change,
}: {
  path: Path;
  refused: string | null;
  change: Change;
}) {
  const invite = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/contestants/mine/invites',
  );
  const [made, setMade] = useState<string | null>(null);

  const send = async (target: Target, typed: string) => {
    setMade(null);
    const { ok } = await change.run('invite', () =>
      invite.mutateAsync({ params: { path }, body: target }),
    );
    if (ok) setMade(`Invited ${typed}. They join once they accept.`);
    return ok;
  };

  return (
    <InviteForm
      name="Invite someone to your team"
      className={classes.form}
      description={refused ?? undefined}
      required
      disabled={refused !== null}
      size="xs"
      loading={change.pending === 'invite'}
      blocked={change.pending !== null && change.pending !== 'invite'}
      onInvite={send}
      outcome={
        made !== null && (
          <div role="status">
            <BodyText tone="secondary">{made}</BodyText>
          </div>
        )
      }
    />
  );
}

/**
 * Any member may rename the team. Save or Cancel puts the name back as text,
 * the focus back on Edit; Escape in the box cancels.
 */
function TeamName({
  path,
  contestant,
  refused,
  change,
}: {
  path: Path;
  contestant: Contestant;
  refused: string | null;
  change: Change;
}) {
  const rename = $api.useMutation(
    'put',
    '/api/v1/orgs/{org}/contests/{contest}/contestants/mine/name',
  );
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(contestant.name ?? '');
  const edit = useRef<HTMLButtonElement>(null);
  const changed = name.trim() !== (contestant.name ?? '');

  const close = () => {
    setEditing(false);
    // Back on Edit once it is drawn again.
    requestAnimationFrame(() => edit.current?.focus());
  };
  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    if (!changed) {
      close();
      return;
    }
    const outcome = await change.run('rename', () =>
      rename.mutateAsync({ params: { path }, body: { name: name.trim() } }),
    );
    if (outcome.ok) close();
  };

  if (refused !== null || !editing) {
    return (
      <Group gap={6}>
        <span className={classes.name}>{contestant.display_name}</span>
        <Button
          ref={edit}
          size="xs"
          variant="secondary"
          label="Edit the team’s name"
          disabled={change.pending !== null}
          refused={refused}
          onClick={() => {
            setName(contestant.name ?? '');
            setEditing(true);
          }}
        >
          Edit
        </Button>
      </Group>
    );
  }
  return (
    <form
      className={classes.inline}
      aria-label="Rename your team"
      onSubmit={(event) => void submit(event)}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.preventDefault();
          close();
        }
      }}
    >
      <TextInput label="Team name" value={name} onChange={setName} autoFocus />
      <Button
        size="xs"
        type="submit"
        loading={change.pending === 'rename'}
        disabled={change.pending !== null && change.pending !== 'rename'}
      >
        Save
      </Button>
      <Button
        size="xs"
        variant="secondary"
        disabled={change.pending === 'rename'}
        onClick={close}
      >
        Cancel
      </Button>
    </form>
  );
}

function TeamPart({
  path,
  entry,
  contestant,
  change,
}: {
  path: Path;
  entry: MyEntry;
  contestant: Contestant;
  change: Change;
}) {
  const me = useMe().user.id;
  const withdraw = $api.useMutation(
    'delete',
    '/api/v1/orgs/{org}/contests/{contest}/contestants/mine/invites/{invite_id}',
  );
  const nameOf = (userId: number) =>
    contestant.members.find((member) => member.user_id === userId)?.user?.username;

  return (
    <>
      <div className={classes.panel}>
        <TeamName
          path={path}
          contestant={contestant}
          refused={entry.may.rename}
          change={change}
        />
        <BodyText tone="secondary">
          {sizeSentence(entry)} {lockSentence(entry.locks, contestant.locked)}
        </BodyText>
      </div>
      <ul className={classes.list} aria-label="Members">
        {contestant.members.map((member) => (
          <li key={member.user_id} className={classes.item}>
            <div className={classes.who}>
              <span className={classes.name}>{memberName(member)}</span>
              {member.user !== null && member.user.name !== null && (
                <span>{member.user.name}</span>
              )}
              <BodyText tone="secondary">
                {[
                  ...(member.user_id === me ? ['You'] : []),
                  wayText(member, 'an organiser'),
                ].join(' · ')}
              </BodyText>
            </div>
          </li>
        ))}
      </ul>
      {contestant.invites.length > 0 && (
        <>
          <SectionTitle order={3}>Invited, not joined yet</SectionTitle>
          <ul className={classes.list} aria-label="Invited, not joined yet">
            {contestant.invites.map((invited) => {
              const who = invited.username ?? invited.email ?? 'Someone';
              const by = invited.by_organiser
                ? 'by the organisers'
                : `by ${nameOf(invited.invited_by) ?? 'a member'}`;
              return (
                <li key={invited.invite} className={classes.item}>
                  <div className={classes.who}>
                    <span className={classes.name}>{who}</span>
                    <BodyText tone="secondary">
                      Invited {by}. The invite expires on{' '}
                      {formatDateTime(invited.expires_at)}.
                    </BodyText>
                  </div>
                  {!invited.by_organiser && (
                    <Button
                      size="xs"
                      variant="secondary"
                      label={`Withdraw the invite for ${who}`}
                      loading={change.pending === `withdraw:${invited.invite}`}
                      disabled={change.pending !== null}
                      onClick={() =>
                        void change.run(`withdraw:${invited.invite}`, () =>
                          withdraw.mutateAsync({
                            params: { path: { ...path, invite_id: invited.invite } },
                          }),
                        )
                      }
                    >
                      Withdraw
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
      <SectionTitle order={3}>Invite someone</SectionTitle>
      <InviteToTeam path={path} refused={entry.may.invite} change={change} />
    </>
  );
}

function Leave({
  path,
  entry,
  contestant,
  change,
}: {
  path: Path;
  entry: MyEntry;
  contestant: Contestant;
  change: Change;
}) {
  const leave = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/contestants/mine/leave',
  );
  const [asking, setAsking] = useState(false);
  const team = inTeams(entry);
  const refused = entry.may.leave;
  const outcome = team
    ? entry.leaving_deletes
      ? 'Nobody is left in it, so the team is deleted.'
      : 'You lose access to the team’s submissions and questions.'
    : 'Your registration is taken away. You can register again while registration is open.';

  return (
    <>
      <Group gap={6}>
        <Button
          size="xs"
          variant="secondary"
          disabled={change.pending !== null}
          refused={refused}
          loading={change.pending === 'leave'}
          onClick={() => setAsking(true)}
        >
          {team ? 'Leave the team' : 'Withdraw my registration'}
        </Button>
      </Group>
      <ConfirmDialog
        opened={asking}
        onClose={() => setAsking(false)}
        title={
          team ? `Leave ${contestant.display_name}?` : 'Withdraw your registration?'
        }
        confirm={team ? 'Leave' : 'Withdraw'}
        variant="danger"
        onConfirm={() => {
          setAsking(false);
          void change.run('leave', () => leave.mutateAsync({ params: { path } }));
        }}
      >
        <BodyText>{outcome}</BodyText>
      </ConfirmDialog>
    </>
  );
}

function Extension({
  contestant,
  tasks,
}: {
  contestant: Contestant;
  tasks: ContestHome['tasks'];
}) {
  if (contestant.time_extension <= 0) return null;
  const minutes = Math.round(contestant.time_extension / 60);
  const named = contestant.extension_tasks;
  const on =
    named === null
      ? 'every task'
      : tasks
          .filter((task) => named.includes(task.name))
          .map((task) => task.title)
          .join(', ');
  if (on === '') return null;
  return (
    <BodyText tone="secondary">
      The organisers gave you {counted(minutes, 'more minute')} on {on}.
    </BodyText>
  );
}

/**
 * The caller's part in the contest. Every change reads the contest's reads
 * again, since submissions, their caps, extra time and questions are the
 * entry's.
 */
export function YourEntry({
  org,
  contest,
  home,
}: {
  org: string;
  contest: string;
  home: ContestHome;
}) {
  const path = { org, contest };
  const entry = home.registration;
  const queryClient = useQueryClient();
  const section = useRef<HTMLElement>(null);
  const change = useChange({
    reread: () =>
      Promise.all([
        queryClient.invalidateQueries({ predicate: (query) => ofContest(query, path) }),
        queryClient.invalidateQueries({
          queryKey: $api.queryOptions('get', '/api/v1/contests').queryKey,
        }),
        queryClient.invalidateQueries({
          queryKey: $api.queryOptions('get', '/api/v1/me/invites').queryKey,
        }),
      ]),
    behind: BEHIND,
    focus: section,
  });
  const team = inTeams(entry);
  const contestant = entry.contestant;

  return (
    <section
      ref={section}
      className={classes.section}
      tabIndex={-1}
      aria-label="Your entry"
    >
      {contestant === null ? (
        home.organises ? (
          <Status
            title="You organise this contest"
            message="Organisers of a contest cannot also enter it."
          />
        ) : entry.can_register ? (
          <RegisterForm path={path} entry={entry} change={change} />
        ) : (
          <Status
            {...refusedStanding(entry)}
            onRetry={
              entry.refused?.code === 'forgejo_unavailable'
                ? () =>
                    void queryClient.invalidateQueries({
                      predicate: (query) => ofContest(query, path),
                    })
                : undefined
            }
          />
        )
      ) : (
        <>
          <Status {...standing(contestant, entry)} />
          <Extension contestant={contestant} tasks={home.tasks} />
          {team && (
            <TeamPart
              path={path}
              entry={entry}
              contestant={contestant}
              change={change}
            />
          )}
          <Leave path={path} entry={entry} contestant={contestant} change={change} />
        </>
      )}
      {!home.organises && <Invitations entry={entry} change={change} />}
      {change.error !== null && (
        <div className={classes.panel} role="alert">
          <ErrorBlock error={change.error} compact heading="Couldn’t do that" />
          <Group gap={6}>
            <Button size="xs" variant="secondary" onClick={change.dismiss}>
              Dismiss
            </Button>
          </Group>
        </div>
      )}
    </section>
  );
}
