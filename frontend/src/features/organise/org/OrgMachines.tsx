import { useRef, useState, type ReactNode, type SubmitEvent } from 'react';
import { $api, queryView } from '@/api/query';
import { useChange } from '@/api/change';
import type { NewMachine, OrgMachine } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Chip } from '@/ui/Chip';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { RadioGroup } from '@/ui/RadioGroup';
import { SectionTitle } from '@/ui/SectionTitle';
import { ShownField } from '@/ui/ShownField';
import { LogText } from '@/ui/LogText';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { Stack } from '@/ui/layout';
import tableClasses from '@/ui/table.module.css';
import { counted } from '@/lib/counted';
import classes from './org.module.css';

const MACHINES = '/api/v1/orgs/{org}/machines';

type Kind = NonNullable<OrgMachine['kind']>;

const KINDS: Record<Kind, { name: string; is: string; about: ReactNode }> = {
  standard: {
    name: 'Standard',
    is: 'one container on your existing Docker.',
    about: (
      <>
        Needs: access to Docker. Not privileged, but seccomp, AppArmor and Docker’s
        protection of /proc are relaxed so isolate can create its namespaces.
        <br />
        On Docker Desktop, add <code>--disk 100</code> at the end of the command: the GB
        of disk it may use. Otherwise it may fill your drive.
        <br />
        Best for: a computer you also use for other things.
      </>
    ),
  },
  strict: {
    name: 'Strict',
    is: 'turns an Ubuntu 24.04 computer or VM into a dedicated grading machine.',
    about: (
      <>
        Needs: <code>sudo</code> once, to set up rootless Docker, a firewall and two
        unprivileged users. Grading itself runs without root.
        <br />
        Best for: high-stakes results or participants you don’t trust.
      </>
    ),
  },
};

const heading = (kind: Kind) => `${KINDS[kind].name}: ${KINDS[kind].is}`;

/** What a machine has, as its last start measured it. */
function specWords(spec: OrgMachine['spec']): string {
  if (spec === null) return 'Not started yet';
  const memory = (spec.memory_mb / 1024).toFixed(1);
  const words = `${memory} GB memory, ${String(spec.cores)} cores, ${String(spec.disk_gb)} GB disk`;
  if (spec.gpus === 0) return words;
  // In MB, as a task's gpu_memory asks for it.
  return `${words}, ${counted(spec.gpus, 'GPU')} of ${String(spec.gpu_memory_mb)} MB, CUDA ${String(spec.cuda)}`;
}

const OFFLINE_MS = 10_000;
const ONLINE_MS = 30_000;

/**
 * The org's grading machines. "Add machine" shows, once, the command to run
 * on it and the token the command asks for.
 */
export function OrgMachines({ org }: { org: string }) {
  const path = { params: { path: { org } } };
  // A machine just added comes online once its command has run on it, minutes
  // later, so the list is read more often while any machine is offline.
  const list = $api.useQuery('get', MACHINES, path, {
    refetchInterval: (query) =>
      query.state.data?.some((machine) => !machine.online) ? OFFLINE_MS : ONLINE_MS,
  });
  const add = $api.useMutation('post', MACHINES);
  const [name, setName] = useState('');
  const [chosen, setChosen] = useState<Kind>('standard');
  const nameField = useRef<HTMLInputElement>(null);
  const [added, setAdded] = useState<NewMachine | null>(null);
  const change = useChange({ reread: () => list.refetch() });

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    void change
      .run('add', () => add.mutateAsync({ ...path, body: { name } }))
      .then((done) => {
        if (!done.ok) {
          // The button held the focus until it went busy.
          nameField.current?.focus();
          return;
        }
        setAdded(done.value);
        setName('');
      });
  };

  return (
    <Stack>
      <Card>
        <SectionTitle>Add a machine</SectionTitle>
        <BodyText tone="secondary">
          Every submission runs in the isolate sandbox, with no network and hard limits,
          whichever you choose.
        </BodyText>
        <form onSubmit={submit}>
          <Stack>
            <RadioGroup
              label="How to set it up"
              value={chosen}
              options={(['standard', 'strict'] as const).map((kind) => ({
                value: kind,
                label: heading(kind),
                description: <span className={classes.about}>{KINDS[kind].about}</span>,
              }))}
              onChange={(kind) => setChosen(kind === 'strict' ? 'strict' : 'standard')}
            />
            <TextInput
              ref={nameField}
              label="Name"
              description="Such as Lab PC 3 (RTX 4090)."
              value={name}
              onChange={setName}
              readOnly={change.pending === 'add'}
              width="lg"
            />
            <div>
              <Button type="submit" loading={change.pending === 'add'}>
                Add machine
              </Button>
            </div>
          </Stack>
        </form>
        {added !== null && (
          <>
            <BodyText>Added {added.name}.</BodyText>
            <ShownField label="Command">
              <LogText title="Command" text={added.commands[chosen]} />
            </ShownField>
            <ShownField
              label="Token"
              description="Paste it when the command asks for it. It is shown only now."
            >
              <LogText title="Token" text={added.token} />
            </ShownField>
          </>
        )}
        {change.error !== null && (
          <ErrorBlock
            error={change.error}
            compact
            alert
            heading="Couldn’t add the machine"
          />
        )}
      </Card>
      <Card>
        <SectionTitle>Machines</SectionTitle>
        <Loaded view={queryView(list)}>
          {(machines) =>
            machines.length === 0 ? (
              <BodyText tone="secondary">The org has no machine yet.</BodyText>
            ) : (
              <div className={tableClasses.scroll}>
                <table className={tableClasses.table}>
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Status</th>
                      <th>Kind</th>
                      <th>Has</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {machines.map((machine) => (
                      <MachineRow
                        key={machine.id}
                        org={org}
                        machine={machine}
                        onRemoved={() => list.refetch()}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </Loaded>
      </Card>
    </Stack>
  );
}

function MachineRow({
  org,
  machine,
  onRemoved,
}: {
  org: string;
  machine: OrgMachine;
  onRemoved: () => Promise<unknown>;
}) {
  const remove = $api.useMutation('delete', `${MACHINES}/{machine}`);
  const change = useChange({ reread: onRemoved });
  const [asking, setAsking] = useState(false);
  return (
    <>
      <tr>
        <th scope="row">{machine.name}</th>
        <td>
          {machine.online ? 'Online' : 'Offline'}
          {machine.update !== null && (
            <>
              {' '}
              <Chip tone="warn">Out of date</Chip>
            </>
          )}
        </td>
        <td>{machine.kind === null ? '—' : KINDS[machine.kind].name}</td>
        <td>{machine.problem ?? specWords(machine.spec)}</td>
        <td>
          <Button variant="secondary" size="xs" onClick={() => setAsking(true)}>
            Remove
          </Button>
          <ConfirmDialog
            opened={asking}
            onClose={() => setAsking(false)}
            title={`Remove ${machine.name}?`}
            confirm="Remove"
            variant="danger"
            loading={change.pending !== null}
            error={change.error}
            onConfirm={() =>
              void change.run('remove', () =>
                remove.mutateAsync({ params: { path: { org, machine: machine.id } } }),
              )
            }
          >
            <BodyText>It stops taking this org’s gradings at once.</BodyText>
          </ConfirmDialog>
        </td>
      </tr>
      {machine.update !== null && (
        <tr>
          <td colSpan={5}>
            <div className={classes.update}>
              <ShownField label={`Run this on ${machine.name} to update it`}>
                <LogText title={`Update ${machine.name}`} text={machine.update} />
              </ShownField>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
