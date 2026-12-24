import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { http, HttpResponse } from 'msw';
import userEvent from '@/test/user-event';
import { apiClient } from '@/api/client';
import type { SaveRequest } from '@/api/schema';
import { renderWithProviders } from '@/test/render';
import { problem, server } from '@/test/server';
import { fakeTimerUser, passTime, withFakeTimers } from '@/test/timers';
import {
  TASK_API,
  draftTask,
  fileContent,
  published,
  publishedTask,
  taskState,
} from '@/test/organiser';
import { useTaskSave, type Attempt } from './use-task-save';
import { TaskSaveAnswer } from './TaskSaveAnswer';

const PLACE = { kind: 'task' as const, org: 'acme', contest: 'spring', task: 'sum' };

/** A settings change and an upload for `data/big.bin`, which this save writes together. */
const BOTH: Attempt = {
  request: { request: { name: 'Sum' }, read: { name: 'Add' }, token: 'token-task' },
  planned: [
    { path: 'data/big.bin', token: 'token-big', upload: 'upload-1', size: 300 },
  ],
};

/** The one save and its one answer, on a page of their own. */
function Saving({ attempt }: { attempt: Attempt }) {
  const saving = useTaskSave(PLACE);
  return (
    <>
      <button type="button" onClick={() => void saving.send(attempt)}>
        Send
      </button>
      <button type="button" onClick={() => saving.restore('1a2b3c')}>
        Restore
      </button>
      <TaskSaveAnswer saving={saving} onDiscard={() => undefined} />
    </>
  );
}

function renderSaving(attempt: Attempt = BOTH) {
  const router = createMemoryRouter([
    { path: '*', element: <Saving attempt={attempt} /> },
  ]);
  return renderWithProviders(<RouterProvider router={router} />);
}

/** The task's save answered by `answer`, each body kept in `sent`. */
function saveRoute(answer: (body: SaveRequest) => Response) {
  const sent: SaveRequest[] = [];
  server.use(
    http.post(`${TASK_API}/save`, async ({ request }) => {
      const body = (await request.json()) as SaveRequest;
      sent.push(body);
      return answer(body);
    }),
  );
  return sent;
}

beforeEach(() => server.use(taskState));

describe('the task’s one save and its one answer', () => {
  it('sends an upload and a settings change in one save, and says what it published', async () => {
    const sent = saveRoute(() => HttpResponse.json(published()));
    renderSaving();

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    expect(sent).toEqual([
      {
        changes: [
          {
            path: 'data/big.bin',
            token: 'token-big',
            upload: 'upload-1',
            encoding: 'utf-8',
            remove: false,
          },
        ],
        request: { request: { name: 'Sum' }, token: 'token-task' },
        confirm: false,
        keep_as_draft: false,
      },
    ]);
  });

  it('keeps a save with problems as a draft, each problem where it is fixed', async () => {
    saveRoute(() =>
      HttpResponse.json({ version: '5e6f', errors: draftTask.errors, held_back: [] }),
    );
    renderSaving();

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));

    const outcome = (await screen.findByText(/Saved as a draft/))
      .parentElement as HTMLElement;
    expect(within(outcome).getByRole('list', { name: 'Errors' })).toHaveTextContent(
      'Inputs: setter: There is no file under data/hidden/ in the task.',
    );
  });

  it('asks first, then sends the same save confirmed with what it was asked about', async () => {
    const sent = saveRoute((body) =>
      body.confirm
        ? HttpResponse.json(published({ number: 4 }))
        : problem(409, 'confirmation_required', { changes: [], asked: 'b1c2:3' }),
    );
    renderSaving();

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await userEvent.click(
      within(await screen.findByRole('alert')).getByRole('button', {
        name: 'Publish the change',
      }),
    );

    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    expect(sent[1]).toEqual({ ...sent[0], confirm: true, asked: 'b1c2:3' });
  });

  it('lists a file someone else changed since, and saves mine over theirs at its token now', async () => {
    const sent = saveRoute((body) =>
      body.changes[0]?.token === 'token-theirs'
        ? HttpResponse.json(published())
        : problem(409, 'conflict'),
    );
    server.use(
      http.get(`${TASK_API}/request`, () =>
        HttpResponse.json({
          request: { name: 'Add' },
          token: 'token-task',
          version: 'v1',
          formulas: {},
        }),
      ),
      http.get(`${TASK_API}/files/:path`, () =>
        HttpResponse.json(
          fileContent({ path: 'data/big.bin', content: 'x', token: 'token-theirs' }),
        ),
      ),
    );
    renderSaving();

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    const merge = await screen.findByRole('alert');
    expect(merge).toHaveTextContent(
      'Since you started, someone else changed a file this save also changes.',
    );
    expect(
      within(merge).getByRole('radiogroup', { name: 'data/big.bin' }),
    ).toHaveTextContent('Yours: big.bin, 300 B');
    await userEvent.click(
      within(merge).getByRole('button', { name: 'Save yours over theirs' }),
    );
    await userEvent.click(
      within(
        await screen.findByRole('dialog', { name: 'Save yours over theirs?' }),
      ).getByRole('button', { name: 'Save yours over theirs' }),
    );

    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    expect(sent[1]?.changes).toMatchObject([
      { path: 'data/big.bin', upload: 'upload-1', token: 'token-theirs' },
    ]);
  });

  it('answers a restore on the same screen, asked first', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post(`${TASK_API}/restore`, async ({ request }) => {
        const body = (await request.json()) as { confirm: boolean };
        sent.push(body);
        return body.confirm
          ? HttpResponse.json({ version: '4d5e', errors: [], held_back: [] })
          : problem(409, 'confirmation_required', { changes: [], asked: '2b3c:2' });
      }),
    );
    renderSaving();

    await userEvent.click(screen.getByRole('button', { name: 'Restore' }));
    await userEvent.click(
      within(await screen.findByRole('alert')).getByRole('button', {
        name: 'Publish the change',
      }),
    );

    expect(await screen.findByRole('status')).toHaveTextContent('Saved as a draft.');
    expect(sent).toEqual([
      { version: '1a2b3c', confirm: false, keep_as_draft: false },
      { version: '1a2b3c', confirm: true, asked: '2b3c:2', keep_as_draft: false },
    ]);
  });
});

describe('a save whose packages are prepared first', () => {
  withFakeTimers();

  const preparing = {
    id: 'one',
    status: 'preparing',
    reason: null,
    errors: [],
    result: null,
  };

  /** Saves, with the preparation read as each of `reads` in turn, the last one kept. */
  async function saveAndPrepare(...reads: (() => Response)[]) {
    const asked = { times: 0 };
    saveRoute(() => HttpResponse.json({ preparation: 'one' }));
    server.use(
      http.get(`${TASK_API}/preparation`, () => {
        const read = reads[Math.min(asked.times, reads.length - 1)];
        asked.times += 1;
        return read?.();
      }),
    );
    renderSaving();
    await fakeTimerUser().click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(asked.times).toBe(1));
    return asked;
  }

  it('is read every three seconds until its publication is made', async () => {
    const asked = await saveAndPrepare(
      () => HttpResponse.json(preparing),
      () => problem(502, 'bad_gateway'),
      () =>
        HttpResponse.json({
          ...preparing,
          status: 'ready',
          result: published({ number: 4 }),
        }),
    );
    expect(await screen.findByText('Preparing packages…')).toBeVisible();
    await passTime(2_500);
    expect(asked.times).toBe(1);
    await passTime(600);
    expect(asked.times).toBe(2);
    expect(screen.getByText('Preparing packages…')).toBeVisible();
    await passTime(3_000);
    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    await passTime(10_000);
    expect(asked.times).toBe(3);
  });

  it.each([
    {
      latest: publishedTask.latest,
      grades: 'so contestants are still graded on the last publication.',
    },
    { latest: null, grades: 'so the task is not published yet.' },
  ])(
    'says a save whose packages could not be prepared is kept as a draft, why, and $grades',
    async ({ latest, grades }) => {
      server.use(
        http.get(TASK_API, () => HttpResponse.json({ ...publishedTask, latest })),
      );
      await saveAndPrepare(() =>
        HttpResponse.json({
          ...preparing,
          status: 'refused',
          reason: 'No Python 3.14 wheel for old-package',
        }),
      );
      const answer = await screen.findByRole('status');
      await waitFor(() =>
        expect(answer).toHaveTextContent(
          `Saved as a draft. Nothing was published, ${grades}`,
        ),
      );
      expect(answer).toHaveTextContent(
        'Its packages could not be prepared: No Python 3.14 wheel for old-package',
      );
      expect(screen.queryByText('Couldn’t save')).toBeNull();
    },
  );

  it('leads from each package it could not prepare to its field', async () => {
    server.use(http.get(TASK_API, () => HttpResponse.json(publishedTask)));
    await saveAndPrepare(() =>
      HttpResponse.json({
        ...preparing,
        status: 'refused',
        reason: 'No wheel for old-package',
        errors: [
          {
            path: ['environment', 'python', 'packages', 0],
            message: 'No wheel for old-package',
          },
        ],
      }),
    );
    expect(
      await screen.findByRole('link', { name: 'Toolchains: python' }),
    ).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/tasks/sum?card=environment&field=toolchain-python',
    );
    expect(screen.getAllByText(/No wheel for old-package/)).toHaveLength(1);
  });

  it.each([408, 429])('asks again after a %s', async (status) => {
    await saveAndPrepare(
      () => problem(status, 'later'),
      () => HttpResponse.json({ ...preparing, status: 'ready', result: published() }),
    );
    await passTime(3_100);
    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
  });

  it('says the save is kept when what became of it may not be read', async () => {
    const asked = await saveAndPrepare(() => problem(403, 'permission_denied'));
    expect(await screen.findByText(/could not be read/)).toHaveTextContent(
      'Saved as a draft.',
    );
    await passTime(10_000);
    expect(asked.times).toBe(1);
  });

  it('is asked about no more once the page is left, even while it is being asked', async () => {
    const get = vi.spyOn(apiClient, 'GET');
    let answer = () => {};
    const waits = new Promise<void>((done) => {
      answer = done;
    });
    const asked = { times: 0 };
    saveRoute(() => HttpResponse.json({ preparation: 'one' }));
    server.use(
      http.get(`${TASK_API}/preparation`, async () => {
        asked.times += 1;
        await waits;
        return HttpResponse.json(preparing);
      }),
    );
    const { unmount } = renderSaving();
    await fakeTimerUser().click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(asked.times).toBe(1));

    unmount();
    answer();
    const before = get.mock.calls.length;
    await passTime(10_000);
    expect(get.mock.calls.length).toBe(before);
  });

  it.each([
    { later: 'prepares packages too', read: { ...preparing, id: 'later' } },
    { later: 'had none to prepare', read: null },
  ])('says when a later save replaced it, which $later', async ({ read }) => {
    await saveAndPrepare(() => HttpResponse.json(read));
    expect(
      await screen.findByText('A later save replaced this preparation.'),
    ).toBeVisible();
  });
});
