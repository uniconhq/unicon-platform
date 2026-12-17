import { useRef, useState, type FormEvent } from 'react';
import { $api, queryView } from '@/api/query';
import { useChange } from '@/api/change';
import type { components } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { SectionTitle } from '@/ui/SectionTitle';
import { ShownField } from '@/ui/ShownField';
import { LogText } from '@/ui/LogText';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { Stack } from '@/ui/layout';
import tableClasses from '@/ui/table.module.css';

type OrgMachine = components['schemas']['OrgMachine'];
type NewMachine = components['schemas']['NewMachine'];

const MACHINES = '/api/v1/orgs/{org}/machines';

/** What a machine has, as its last start measured it. */
function specWords(spec: OrgMachine['spec']): string {
  if (spec === null) return 'Not started yet';
  const memory = (spec.memory_mb / 1024).toFixed(1);
  const words = `${memory} GB memory, ${String(spec.cores)} cores, ${String(spec.disk_gb)} GB disk`;
  if (spec.gpus === 0) return words;
  const gpus = `${String(spec.gpus)} ${spec.gpus === 1 ? 'GPU' : 'GPUs'}`;
  // In MB, as a task's gpu_memory asks for it.
  return `${words}, ${gpus} of ${String(spec.gpu_memory_mb)} MB, CUDA ${String(spec.cuda)}`;
}

/**
 * The org's grading machines: "Add machine" makes one under the name typed,
 * as the server takes it, and shows, once, the command to run on it and the
 * token the command asks for; the list shows each machine as the server
 * reads it, with Remove.
 */
export function OrgMachines({ org }: { org: string }) {
  const path = { params: { path: { org } } };
  const list = $api.useQuery('get', MACHINES, path);
  const add = $api.useMutation('post', MACHINES);
  const [name, setName] = useState('');
  const nameField = useRef<HTMLInputElement>(null);
  const [added, setAdded] = useState<NewMachine | null>(null);
  const change = useChange({ reread: () => list.refetch() });

  const submit = (event: FormEvent) => {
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
          Any Linux computer or VM can grade this org’s contests. Run the command on it
          as root, and paste the token when it asks.
        </BodyText>
        <form onSubmit={submit}>
          <Stack>
            <TextInput
              ref={nameField}
              label="Name"
              description="Such as Lab PC 3 (RTX 4090)."
              value={name}
              onChange={setName}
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
              <LogText title="Command" text={added.command} />
            </ShownField>
            <ShownField label="Token" description="Shown only now.">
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
    <tr>
      <th scope="row">{machine.name}</th>
      <td>{machine.online ? 'Online' : 'Offline'}</td>
      <td>{specWords(machine.spec)}</td>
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
  );
}
