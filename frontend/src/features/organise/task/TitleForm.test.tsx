import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import type { SaveRequest } from '@/api/schema';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { renderApp } from '@/test/render';
import { problem, server, signedIn } from '@/test/server';
import {
  TASK_API,
  published,
  repoFiles,
  taskRequestOf,
  taskState,
  unchanged,
} from '@/test/organiser';

describe("the task's title", () => {
  it('saves the title as the task request with no file changes, then reads the request again', async () => {
    const sent: unknown[] = [];
    let name = 'Sum';
    server.use(
      signedIn,
      taskState,
      http.get(`${TASK_API}/request`, () =>
        HttpResponse.json(
          taskRequestOf({ name, workflow: 'unicon/classic@v6' }, `token-${name}`),
        ),
      ),
      http.post(`${TASK_API}/save`, async ({ request }) => {
        sent.push(await request.json());
        name = 'Sum of two';
        return HttpResponse.json(published({ number: 2 }));
      }),
      ...repoFiles,
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum/settings');

    const form = await screen.findByRole('form', { name: 'Title' });
    await userEvent.type(within(form).getByRole('textbox', { name: 'Title' }), ' too');
    await userEvent.click(within(form).getByRole('button', { name: 'Save title' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      request: {
        request: { name: 'Sum too', workflow: 'unicon/classic@v6' },
        token: 'token-Sum',
      },
      changes: [],
    });
    // The form starts again from the request as saved.
    await waitFor(() =>
      expect(
        within(screen.getByRole('form', { name: 'Title' })).getByRole('textbox', {
          name: 'Title',
        }),
      ).toHaveValue('Sum of two'),
    );
  });

  it('asks before leaving with a title not saved, and leaves at once after the save', async () => {
    server.use(
      signedIn,
      taskState,
      http.post(`${TASK_API}/save`, () => HttpResponse.json(published())),
      ...repoFiles,
    );
    const { router } = renderApp('/orgs/acme/contests/spring/tasks/sum/settings');
    await userEvent.type(await screen.findByRole('textbox', { name: 'Title' }), '!');

    await expectAskedToLeave(router, 'Your changes to the title');

    await userEvent.click(screen.getByRole('button', { name: 'Save title' }));
    await screen.findByRole('status');
    await expectLeavesAtOnce(router);
  });

  it('holds the title while its save is sent and read back', async () => {
    let answer = () => {};
    const waits = new Promise<void>((done) => {
      answer = done;
    });
    server.use(
      signedIn,
      taskState,
      http.post(`${TASK_API}/save`, async () => {
        await waits;
        return HttpResponse.json(published());
      }),
      ...repoFiles,
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum/settings');

    const form = await screen.findByRole('form', { name: 'Title' });
    const title = within(form).getByRole('textbox', { name: 'Title' });
    await userEvent.type(title, ' too');
    await userEvent.click(within(form).getByRole('button', { name: 'Save title' }));
    expect(title).toBeDisabled();

    answer();
    await waitFor(() => expect(title).toBeEnabled());
    expect(await screen.findByRole('status')).toHaveFocus();
  });

  it('keeps the title typed while the save’s packages are prepared, and saves it over what they were prepared for', async () => {
    const sent: SaveRequest[] = [];
    let status = 'preparing';
    let name = 'Sum';
    server.use(
      signedIn,
      taskState,
      http.get(`${TASK_API}/request`, () =>
        HttpResponse.json(taskRequestOf({ name }, `token-${name}-${status}`)),
      ),
      http.post(`${TASK_API}/save`, async ({ request }) => {
        const body = (await request.json()) as SaveRequest;
        sent.push(body);
        name = String(body.request?.request['name']);
        return HttpResponse.json({ preparation: 'one' });
      }),
      http.get(`${TASK_API}/preparation`, () =>
        HttpResponse.json({
          id: 'one',
          status,
          reason: null,
          result: status === 'ready' ? published() : null,
        }),
      ),
      ...repoFiles,
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum/settings');
    const form = await screen.findByRole('form', { name: 'Title' });
    const title = within(form).getByRole('textbox', { name: 'Title' });
    await userEvent.type(title, 's');
    await userEvent.click(within(form).getByRole('button', { name: 'Save title' }));
    await screen.findByText('Preparing packages…');
    await waitFor(() => expect(title).toBeEnabled());

    await userEvent.type(title, ' of two');
    status = 'ready';
    await screen.findByText('Saved and published as publication 3.', undefined, {
      timeout: 5_000,
    });
    await waitFor(() => expect(title).toHaveValue('Sums of two'));
    expect(title).toHaveFocus();
    await userEvent.click(within(form).getByRole('button', { name: 'Save title' }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]?.request).toEqual({
      request: { name: 'Sums of two' },
      token: 'token-Sums-ready',
    });
  });

  it('holds the title as it was asked about while a save asks before it publishes', async () => {
    server.use(
      signedIn,
      taskState,
      ...repoFiles,
      http.post(`${TASK_API}/save`, () =>
        problem(409, 'confirmation_required', {
          changes: [],
          regrades: 0,
          ...unchanged,
          asked: 'b1c2d3e:12',
        }),
      ),
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum/settings');

    const form = await screen.findByRole('form', { name: 'Title' });
    await userEvent.type(within(form).getByRole('textbox', { name: 'Title' }), ' too');
    await userEvent.click(within(form).getByRole('button', { name: 'Save title' }));

    expect(
      await screen.findByRole('button', { name: 'Publish the change' }),
    ).toBeVisible();
    expect(within(form).getByRole('textbox', { name: 'Title' })).toBeDisabled();
    expect(within(form).getByRole('button', { name: 'Save title' })).toBeDisabled();
  });
});
