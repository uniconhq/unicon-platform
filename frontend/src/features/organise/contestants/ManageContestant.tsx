import { useState, type ReactNode, type SubmitEvent } from 'react';
import { isApiError, type ApiError } from '@/api/problem';
import type { Change } from '@/api/change';
import { $api } from '@/api/query';
import type { OrganisedContestant, OrganisedMember } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { InviteForm } from '@/ui/InviteForm';
import { SectionTitle } from '@/ui/SectionTitle';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group, Stack } from '@/ui/layout';
import { memberName, STATUS_WORD } from '@/lib/contestants';
import { useInviteChanges } from '../invites/invites';
import { AnswerPanel, Question } from '../shared/SaveAnswer';
import { CONTESTANT, isRegistered, minutesOf, type Path } from './contestants';
import classes from './contestants.module.css';

type Extension = { seconds: number; tasks: string[] | null };

function checkedMinutes(typed: string): number | null {
  const trimmed = typed.trim();
  return /^\d+$/.test(trimmed) ? Number(trimmed) : null;
}

/** Makes one change and says `after` once it is made; whether it was. */
type Run = (
  key: string,
  made: () => Promise<unknown>,
  after?: string,
) => Promise<boolean>;

function Rename({
  path,
  name: current,
  change,
  run,
}: {
  path: Path & { contestant_id: string };
  name: string;
  change: Change;
  run: Run;
}) {
  const rename = $api.useMutation('put', `${CONTESTANT}/name` as const);
  const [name, setName] = useState(current);
  return (
    <form
      className={classes.inline}
      aria-label="Rename"
      onSubmit={(event) => {
        event.preventDefault();
        void run(
          'rename',
          () => rename.mutateAsync({ params: { path }, body: { name: name.trim() } }),
          'Renamed.',
        );
      }}
    >
      <TextInput label="Name" value={name} onChange={setName} />
      <Group gap={6} align="stretch">
        <Button
          size="xs"
          variant="secondary"
          type="submit"
          loading={change.pending === 'rename'}
          disabled={change.pending !== null || name.trim() === current}
        >
          Rename
        </Button>
      </Group>
    </form>
  );
}

function ExtraTime({
  path,
  contestant,
  change,
  onSave,
  onSay,
}: {
  path: Path;
  contestant: OrganisedContestant;
  change: Change;
  onSave: (extension: Extension) => void;
  onSay: (said: string) => void;
}) {
  const tasks = $api.useQuery('get', '/api/v1/orgs/{org}/contests/{contest}/tasks', {
    params: { path },
  });
  const [minutes, setMinutes] = useState(String(minutesOf(contestant.time_extension)));
  /** The tasks it is for; null for every one. */
  const [only, setOnly] = useState(contestant.extension_tasks);
  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    const checked = checkedMinutes(minutes);
    if (checked === null) onSay('Give a whole number of minutes.');
    else onSave({ seconds: checked * 60, tasks: only });
  };
  return (
    <form className={classes.inline} aria-label="Extra time" onSubmit={submit}>
      <TextInput
        label="Extra minutes"
        description="Moves the due and closing times of the tasks below. Enter 0 to take the extra time away."
        value={minutes}
        onChange={setMinutes}
        inputMode="decimal"
        required
      />
      <Checkbox
        label="On every task"
        checked={only === null}
        onChange={(every) => setOnly(every ? null : [])}
      />
      {only !== null &&
        tasks.data?.map((task) => (
          <Checkbox
            key={task.name}
            label={task.name}
            checked={only.includes(task.name)}
            onChange={(on) =>
              setOnly(
                on ? [...only, task.name] : only.filter((name) => name !== task.name),
              )
            }
          />
        ))}
      <Group gap={6} align="stretch">
        <Button
          size="xs"
          variant="secondary"
          type="submit"
          loading={change.pending === 'extension'}
          disabled={change.pending !== null || only?.length === 0}
        >
          Save the extra time
        </Button>
      </Group>
    </form>
  );
}

function MemberActions({
  members,
  movable,
  disabled,
  onMove,
  onTakeOut,
}: {
  members: OrganisedMember[];
  /** Whether there is another contestant to move one to. */
  movable: boolean;
  disabled: boolean;
  onMove: (member: OrganisedMember) => void;
  onTakeOut: (member: OrganisedMember) => void;
}) {
  if (members.length === 0) return null;
  return (
    <Stack gap="sm">
      <SectionTitle order={3}>Members</SectionTitle>
      <ul className={classes.members} aria-label="Members">
        {members.map((member) => {
          const who = memberName(member);
          return (
            <li key={member.user_id} className={classes.member}>
              <span>{who}</span>
              <Group gap={6} align="stretch">
                {movable && (
                  <Button
                    size="xs"
                    variant="secondary"
                    label={`Move ${who}`}
                    disabled={disabled}
                    onClick={() => onMove(member)}
                  >
                    Move
                  </Button>
                )}
                <Button
                  size="xs"
                  variant="danger"
                  label={`Take ${who} out`}
                  disabled={disabled}
                  onClick={() => onTakeOut(member)}
                >
                  Take out
                </Button>
              </Group>
            </li>
          );
        })}
      </ul>
    </Stack>
  );
}

/** A change that takes away, asked in the dialog before it is made. */
function AskFirst({
  confirm,
  disabled = false,
  pending,
  onConfirm,
  onCancel,
  children,
}: {
  confirm: string;
  disabled?: boolean;
  pending: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
}) {
  return (
    <div className={classes.panel} role="alert">
      {children}
      <Group gap={6} align="stretch">
        <Button
          size="xs"
          variant="danger"
          disabled={disabled}
          loading={pending}
          onClick={onConfirm}
        >
          {confirm}
        </Button>
        <Button size="xs" variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </Group>
    </div>
  );
}

function TakeOutMember({
  contestant,
  member,
  ...asked
}: {
  contestant: OrganisedContestant;
  member: OrganisedMember;
  pending: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <AskFirst confirm="Take out" {...asked}>
      <BodyText>
        Take {memberName(member)} out of {contestant.display_name}? They lose access to
        its submissions and questions.
        {contestant.members.length === 1 && !contestant.submitted
          ? ' Nobody is left in it, so it is deleted.'
          : ''}
      </BodyText>
    </AskFirst>
  );
}

function MoveMember({
  contestant,
  member,
  others,
  onConfirm,
  ...asked
}: {
  contestant: OrganisedContestant;
  member: OrganisedMember;
  others: OrganisedContestant[];
  pending: boolean;
  onConfirm: (to: string) => void;
  onCancel: () => void;
}) {
  const [to, setTo] = useState('');
  const chosen = others.find((found) => found.id === to);
  return (
    <AskFirst
      confirm="Move"
      disabled={chosen === undefined}
      onConfirm={() => onConfirm(to)}
      {...asked}
    >
      <Select
        label={`Move ${memberName(member)} to`}
        value={to}
        placeholder="Choose a contestant"
        options={others.map((found) => ({
          value: found.id,
          label: found.display_name,
        }))}
        onChange={setTo}
      />
      <BodyText>
        They lose access to the submissions and questions of {contestant.display_name}
        {chosen === undefined
          ? '.'
          : ` and gain access to those of ${chosen.display_name} instead.`}
      </BodyText>
    </AskFirst>
  );
}

/** Only a contestant that has not submitted may be deleted. */
function DeleteContestant({
  contestant,
  asked,
  change,
  onAsk,
  onConfirm,
  onCancel,
}: {
  contestant: OrganisedContestant;
  asked: boolean;
  change: Change;
  onAsk: () => void;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Stack gap="sm">
      <SectionTitle order={3}>Delete</SectionTitle>
      {contestant.submitted ? (
        <BodyText tone="secondary">
          It has submitted, so it stays with its results. Remove it instead to stop it
          submitting.
        </BodyText>
      ) : asked ? (
        <AskFirst
          confirm="Delete"
          pending={change.pending === 'delete'}
          onConfirm={onConfirm}
          onCancel={onCancel}
        >
          <BodyText>
            Delete {contestant.display_name}? Its registration and invites are removed,
            and its members are no longer entered in this contest.
          </BodyText>
        </AskFirst>
      ) : (
        <Group gap={6} align="stretch">
          <Button
            size="xs"
            variant="danger"
            disabled={change.pending !== null}
            onClick={onAsk}
          >
            Delete this contestant
          </Button>
        </Group>
      )}
    </Stack>
  );
}

/**
 * What a manager does with one contestant beyond deciding it. A change that
 * takes away asks first, here in the dialog.
 */
export function ManageContestant({
  path,
  contestant,
  contestants,
  teams,
  change,
  onClose,
}: {
  path: Path;
  contestant: OrganisedContestant;
  contestants: OrganisedContestant[];
  teams: boolean;
  change: Change;
  onClose: () => void;
}) {
  const here = { ...path, contestant_id: contestant.id };
  const extend = $api.useMutation('put', `${CONTESTANT}/extension` as const);
  const removeMember = $api.useMutation(
    'delete',
    `${CONTESTANT}/members/{user_id}` as const,
  );
  const moveMember = $api.useMutation(
    'post',
    `${CONTESTANT}/members/{user_id}/move` as const,
  );
  const drop = $api.useMutation('delete', CONTESTANT);
  const { create } = useInviteChanges({ kind: 'contest', ...path });
  const [extensionAsked, setExtensionAsked] = useState<{
    error: ApiError;
    extension: Extension;
  } | null>(null);
  const [asking, setAsking] = useState<
    | { kind: 'remove'; member: OrganisedMember }
    | { kind: 'move'; member: OrganisedMember }
    | { kind: 'delete' }
    | null
  >(null);
  const [said, setSaid] = useState<string | null>(null);
  const [refused, setRefused] = useState<unknown>(null);
  const busy = change.pending !== null;
  const others = contestants.filter(
    (found) => found.id !== contestant.id && isRegistered(found),
  );

  const run: Run = async (key, made, after) => {
    setSaid(null);
    setRefused(null);
    const outcome = await change.run(key, made, { own: true });
    if (outcome.ok) {
      setAsking(null);
      if (after !== undefined) setSaid(after);
    } else if (outcome.error !== null) {
      setRefused(outcome.error);
    }
    return outcome.ok;
  };

  const sendExtension = async (extension: Extension, confirm = false) => {
    setExtensionAsked(null);
    await run('extension', async () => {
      try {
        await extend.mutateAsync({
          params: { path: here },
          body: { confirm, ...extension },
        });
      } catch (error) {
        if (isApiError(error) && error.code === 'confirmation_required') {
          setExtensionAsked({ error, extension });
          return;
        }
        throw error;
      }
      setSaid(
        extension.seconds === 0
          ? 'The extra time is taken away.'
          : 'The extra time is saved.',
      );
    });
  };

  return (
    <Stack gap="sm">
      {extensionAsked !== null && (
        <AnswerPanel role="alert">
          <Question
            error={extensionAsked.error}
            onConfirm={() => void sendExtension(extensionAsked.extension, true)}
            onCancel={() => setExtensionAsked(null)}
          />
        </AnswerPanel>
      )}
      {teams && (
        <Rename path={here} name={contestant.name ?? ''} change={change} run={run} />
      )}
      {isRegistered(contestant) ? (
        <ExtraTime
          path={path}
          contestant={contestant}
          change={change}
          onSave={(extension) => void sendExtension(extension)}
          onSay={setSaid}
        />
      ) : (
        <BodyText tone="secondary">
          It is {STATUS_WORD[contestant.status].toLowerCase()}, so it cannot be given
          extra time.
        </BodyText>
      )}
      {teams && (
        <InviteForm
          name="Invite someone into it"
          className={classes.inline}
          label="Invite someone into it"
          size="xs"
          variant="secondary"
          loading={change.pending === 'invite'}
          blocked={busy}
          onInvite={(target, typed) =>
            run(
              'invite',
              () => create('contestant', target, contestant.id),
              `Invited ${typed}. They join ${contestant.display_name} once they accept.`,
            )
          }
        />
      )}
      {teams && (
        <MemberActions
          members={contestant.members}
          movable={others.length > 0}
          disabled={busy}
          onMove={(member) => setAsking({ kind: 'move', member })}
          onTakeOut={(member) => setAsking({ kind: 'remove', member })}
        />
      )}
      {asking?.kind === 'remove' && (
        <TakeOutMember
          contestant={contestant}
          member={asking.member}
          pending={change.pending === 'remove-member'}
          onConfirm={() =>
            void run('remove-member', () =>
              removeMember.mutateAsync({
                params: { path: { ...here, user_id: asking.member.user_id } },
              }),
            ).then((ok) => {
              if (ok && contestant.members.length === 1) onClose();
            })
          }
          onCancel={() => setAsking(null)}
        />
      )}
      {asking?.kind === 'move' && (
        <MoveMember
          key={asking.member.user_id}
          contestant={contestant}
          member={asking.member}
          others={others}
          pending={change.pending === 'move'}
          onConfirm={(to) =>
            void run('move', () =>
              moveMember.mutateAsync({
                params: { path: { ...here, user_id: asking.member.user_id } },
                body: { to },
              }),
            )
          }
          onCancel={() => setAsking(null)}
        />
      )}
      <DeleteContestant
        contestant={contestant}
        asked={asking?.kind === 'delete'}
        change={change}
        onAsk={() => setAsking({ kind: 'delete' })}
        onConfirm={() =>
          void run('delete', () => drop.mutateAsync({ params: { path: here } })).then(
            (ok) => {
              if (ok) onClose();
            },
          )
        }
        onCancel={() => setAsking(null)}
      />
      {said !== null && (
        <div role="status">
          <BodyText tone="secondary">{said}</BodyText>
        </div>
      )}
      {refused !== null && (
        <ErrorBlock error={refused} compact alert heading="Couldn’t do that" />
      )}
    </Stack>
  );
}
