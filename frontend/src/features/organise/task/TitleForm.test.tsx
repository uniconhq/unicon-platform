import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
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
