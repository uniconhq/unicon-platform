import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import { renderApp } from '@/test/render';
import { orgMay } from '@/test/may';
import { problem, server, signedIn } from '@/test/server';
import { ORG_API } from '@/test/organiser';
import type { components } from '@/api/schema';

type OrgMachine = components['schemas']['OrgMachine'];

const MACHINES = `${ORG_API}/machines`;
const STARTED: OrgMachine = {
  id: 1,
  name: 'machine-1',
  online: true,
  spec: { memory_mb: 7812, cores: 4, disk_gb: 38, gpus: 0, gpu_memory_mb: 0, cuda: 0 },
};
const GPU: OrgMachine = {
  id: 3,
  name: 'machine-3',
  online: true,
  spec: {
    memory_mb: 7812,
    cores: 4,
    disk_gb: 38,
    gpus: 1,
    gpu_memory_mb: 24564,
    cuda: 13,
  },
};
const LAB = 'Lab PC 3 (RTX 4090)';
const NEW: OrgMachine = { id: 2, name: LAB, online: false, spec: null };

/**
 * The org's machines as the server holds them; `sent` holds each add's body
 * and `removed` each id deleted.
 */
function machinesAt() {
  let listed: OrgMachine[] = [STARTED, GPU];
  const sent: unknown[] = [];
  const removed: number[] = [];
  server.use(
    signedIn,
    http.get(ORG_API, () =>
      HttpResponse.json({ display_name: null, description: '', may: orgMay('admin') }),
    ),
    http.get(MACHINES, () => HttpResponse.json(listed)),
    http.post(MACHINES, async ({ request }) => {
      sent.push(await request.json());
      listed = [...listed, NEW];
      return HttpResponse.json(
        {
          id: 2,
          name: LAB,
          command: 'sudo python3 setup.py setup',
          token: 'tok-2',
        },
        { status: 201 },
      );
    }),
    http.delete(`${MACHINES}/:machine`, ({ params }) => {
      removed.push(Number(params['machine']));
      listed = listed.filter((machine) => machine.id !== Number(params['machine']));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return { sent, removed };
}

describe("the org's machines", () => {
  it('lists each machine with what it has, and adds one under its name with its command and token', async () => {
    const { sent } = machinesAt();
    renderApp('/orgs/acme/machines');

    const row = await screen.findByRole('row', { name: /machine-1/ });
    expect(row).toHaveTextContent('Online');
    expect(row).toHaveTextContent('7.6 GB memory, 4 cores, 38 GB disk');
    expect(row).not.toHaveTextContent('GPU');
    expect(screen.getByRole('row', { name: /machine-3/ })).toHaveTextContent(
      '7.6 GB memory, 4 cores, 38 GB disk, 1 GPU of 24564 MB, CUDA 13',
    );

    await userEvent.type(screen.getByRole('textbox', { name: 'Name' }), ` ${LAB}`);
    await userEvent.click(screen.getByRole('button', { name: 'Add machine' }));

    expect(await screen.findByLabelText('Command')).toHaveTextContent(
      'sudo python3 setup.py setup',
    );
    expect(sent).toEqual([{ name: ` ${LAB}` }]);
    expect(screen.getByText(`Added ${LAB}.`)).toBeVisible();
    expect(screen.getByLabelText('Token')).toHaveTextContent('tok-2');
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('');
    const added = await screen.findByRole('row', { name: /Lab PC 3/ });
    expect(added).toHaveTextContent('OfflineNot started yet');
  });

  it("shows the server's refusal of a name, keeping what was typed", async () => {
    machinesAt();
    server.use(
      http.post(MACHINES, () =>
        problem(409, 'conflict', {
          detail: 'There is already a machine called machine-1. Choose another name.',
        }),
      ),
    );
    renderApp('/orgs/acme/machines');

    const name = await screen.findByRole('textbox', { name: 'Name' });
    await userEvent.type(name, 'machine-1');
    await userEvent.click(screen.getByRole('button', { name: 'Add machine' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is already a machine called machine-1. Choose another name.',
    );
    expect(name).toHaveValue('machine-1');
    expect(name).toHaveFocus();
    expect(screen.queryByLabelText('Token')).not.toBeInTheDocument();
  });

  it('removes a machine once asked', async () => {
    const { removed } = machinesAt();
    renderApp('/orgs/acme/machines');

    const row = await screen.findByRole('row', { name: /machine-1/ });
    await userEvent.click(within(row).getByRole('button', { name: 'Remove' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove machine-1?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

    await waitFor(() => expect(removed).toEqual([1]));
    await waitFor(() =>
      expect(screen.queryByRole('row', { name: /machine-1/ })).not.toBeInTheDocument(),
    );
  });
});
