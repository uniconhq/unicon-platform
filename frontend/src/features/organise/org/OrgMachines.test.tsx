import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import { expectNoWordsWhileSent } from '@/test/sending';
import { renderApp } from '@/test/render';
import { orgMay } from '@/test/may';
import { afterAnswers, problem, server, signedIn } from '@/test/server';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import { ORG_API } from '@/test/organiser';
import { passTime, withFakeTimers } from '@/test/timers';
import type { OrgMachine } from '@/api/schema';

const MACHINES = `${ORG_API}/machines`;
const STARTED: OrgMachine = {
  id: 1,
  name: 'machine-1',
  online: true,
  spec: { memory_mb: 7812, cores: 4, disk_gb: 38, gpus: 0, gpu_memory_mb: 0, cuda: 0 },
  problem: null,
  kind: 'strict',
  update: null,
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
  problem: null,
  kind: 'standard',
  update: null,
};
const LAB = 'Lab PC 3 (RTX 4090)';
const NEW: OrgMachine = {
  id: 2,
  name: LAB,
  online: false,
  spec: null,
  problem: null,
  kind: null,
  update: null,
};
const STANDARD = 'docker run --name unicon-machine unicon/machine';
const STRICT = 'sudo python3 setup.py setup';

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
          commands: { standard: STANDARD, strict: STRICT },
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
    expect(within(row).getByRole('cell', { name: 'Strict' })).toBeVisible();
    expect(screen.getByRole('row', { name: /machine-3/ })).toHaveTextContent(
      '7.6 GB memory, 4 cores, 38 GB disk, 1 GPU of 24564 MB, CUDA 13',
    );

    await userEvent.type(screen.getByRole('textbox', { name: 'Name' }), ` ${LAB}`);
    await userEvent.click(screen.getByRole('button', { name: 'Add machine' }));

    expect(await screen.findByLabelText('Command')).toHaveTextContent(STANDARD);
    expect(sent).toEqual([{ name: ` ${LAB}` }]);
    expect(screen.getByText(`Added ${LAB}.`)).toBeVisible();
    expect(screen.getByLabelText('Token')).toHaveTextContent('tok-2');
    expect(
      screen.getByText('Paste it when the command asks for it. It is shown only now.'),
    ).toBeVisible();
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('');
    const added = await screen.findByRole('row', { name: /Lab PC 3/ });
    expect(added).toHaveTextContent('Offline—Not started yet');
  });

  it('explains the two ways to set a machine up before one is added', async () => {
    machinesAt();
    renderApp('/orgs/acme/machines');

    const standard = await screen.findByRole('radio', {
      name: 'Standard: one container on your existing Docker.',
    });
    expect(standard).toBeChecked();
    expect(standard).toHaveAccessibleDescription(
      /^Needs: access to Docker\. Not privileged, but seccomp, AppArmor and Docker’s protection of \/proc are relaxed so isolate can create its namespaces\.\s*On Docker Desktop, add --disk 100 at the end of the command: the GB of disk it may use\. Otherwise it may fill your drive\.\s*Best for: a computer you also use for other things\.$/,
    );
    expect(
      screen.getByRole('radio', {
        name: 'Strict: turns an Ubuntu 24.04 computer or VM into a dedicated grading machine.',
      }),
    ).toHaveAccessibleDescription(
      /^Needs: sudo once, to set up rootless Docker, a firewall and two unprivileged users\. Grading itself runs without root\.\s*Best for: high-stakes results or participants you don’t trust\.$/,
    );
    expect(
      screen.getByText(
        'Every submission runs in the isolate sandbox, with no network and hard limits, whichever you choose.',
      ),
    ).toBeVisible();
  });

  it('shows the command of the way chosen, for the one machine added', async () => {
    const { sent } = machinesAt();
    renderApp('/orgs/acme/machines');
    await userEvent.click(await screen.findByRole('radio', { name: /^Strict/ }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Name' }), LAB);
    await userEvent.click(screen.getByRole('button', { name: 'Add machine' }));

    expect(await screen.findByLabelText('Command')).toHaveTextContent(STRICT);
    await userEvent.click(screen.getByRole('radio', { name: /^Standard/ }));
    expect(screen.getByLabelText('Command')).toHaveTextContent(STANDARD);
    expect(screen.getByLabelText('Token')).toHaveTextContent('tok-2');
    expect(sent).toHaveLength(1);
  });

  it('says a machine is out of date, with the lines to run on it', async () => {
    machinesAt();
    const update = 'docker pull unicon/machine\ndocker restart unicon-machine';
    server.use(
      http.get(MACHINES, () => HttpResponse.json([STARTED, { ...GPU, update }])),
    );
    renderApp('/orgs/acme/machines');

    const row = await screen.findByRole('row', { name: /^machine-3/ });
    expect(row).toHaveTextContent('Out of date');
    expect(screen.getByRole('row', { name: /machine-1/ })).not.toHaveTextContent(
      'Out of date',
    );
    expect(screen.getByLabelText('Update machine-3')).toHaveTextContent(update, {
      normalizeWhitespace: false,
    });
  });

  describe('while the live stream is open', () => {
    beforeEach(fakeLiveStream);
    afterEach(realLiveStream);

    it('keeps a new machine’s token on the page when what the reader may do cannot be read again', async () => {
      machinesAt();
      renderApp('/orgs/acme/machines');
      await userEvent.type(await screen.findByRole('textbox', { name: 'Name' }), LAB);
      await userEvent.click(screen.getByRole('button', { name: 'Add machine' }));
      await screen.findByLabelText('Token');
      openStream();

      server.use(http.get(ORG_API, () => problem(429, 'too_many_requests')));
      await afterAnswers(comeBackToTab);

      expect(screen.getByLabelText('Token')).toHaveTextContent('tok-2');
    });
  });

  it('takes no more words of a name while its machine is added', async () => {
    machinesAt();
    server.use(http.post(MACHINES, () => delay('infinite')));
    renderApp('/orgs/acme/machines');
    const name = await screen.findByRole('textbox', { name: 'Name' });
    await userEvent.type(name, LAB);
    await expectNoWordsWhileSent(
      name,
      screen.getByRole('button', { name: 'Add machine' }),
    );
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

  it('says what is wrong with a machine whose labels do not read, which can be removed', async () => {
    const { removed } = machinesAt();
    const words =
      'This machine’s labels do not say what it has in a way Unicon can read. Remove it and add it again.';
    server.use(
      http.get(MACHINES, () =>
        HttpResponse.json([{ ...STARTED, spec: null, problem: words }]),
      ),
    );
    renderApp('/orgs/acme/machines');

    const row = await screen.findByRole('row', { name: /machine-1/ });
    expect(row).toHaveTextContent(`OnlineStrict${words}`);
    expect(row).not.toHaveTextContent('Not started yet');

    await userEvent.click(within(row).getByRole('button', { name: 'Remove' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove machine-1?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(removed).toEqual([1]));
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

describe('while the page stays open', () => {
  withFakeTimers();

  it('a machine reads as online once it is, and as offline once it stops', async () => {
    let online = false;
    machinesAt();
    server.use(
      http.get(MACHINES, () => HttpResponse.json([STARTED, { ...NEW, online }])),
    );
    renderApp('/orgs/acme/machines');
    const status = (word: string) =>
      waitFor(() =>
        expect(screen.getByRole('row', { name: /Lab PC 3/ })).toHaveTextContent(word),
      );
    await screen.findByRole('row', { name: /Lab PC 3/ });
    await status('Offline');

    online = true;
    await passTime(10_000);
    await status('Online');

    online = false;
    await passTime(30_000);
    await status('Offline');
  });
});
