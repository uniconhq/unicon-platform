import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { delay, http, HttpResponse, type HttpResponseResolver } from 'msw';
import {
  CONTEST_API,
  contestSettings,
  fileContent,
  publicationList,
  repoFiles,
  taskList,
  taskRequestOf,
  taskState,
} from '@/test/organiser';
import { partTransport } from '@/test/part-uploads';
import { renderApp } from '@/test/render';
import { problem, server, signedIn } from '@/test/server';
import userEvent from '@/test/user-event';
import { barButton, openEditor } from '@/test/workflow-editor';
import { WORKFLOW_API } from '@/test/workflows';

const CONTEST_PAGE = '/orgs/acme/contests/spring';
const TASK_PAGE = `${CONTEST_PAGE}/tasks/sum`;
const TASK_API = `${CONTEST_API}/tasks/:task`;

function openContest(page: string) {
  server.use(signedIn, taskList, ...contestSettings().handlers, ...repoFiles);
  renderApp(`${CONTEST_PAGE}${page}`);
}

function openTask(page: string) {
  server.use(
    signedIn,
    taskState,
    publicationList,
    ...partTransport(`${TASK_API}/organise/part-uploads`),
    http.get(`${TASK_API}/request`, () =>
      HttpResponse.json(taskRequestOf({ name: 'Sum' }, 'token-task')),
    ),
    http.get(`${TASK_API}/files/:path`, ({ params }) =>
      params['path'] === 'statement.md'
        ? HttpResponse.json(
            fileContent({
              path: 'statement.md',
              content: '# Sum\n',
              token: 'token-statement',
            }),
          )
        : undefined,
    ),
    ...repoFiles,
  );
  renderApp(`${TASK_PAGE}${page}`);
}

async function type(name: string, value: string) {
  const field = await screen.findByRole('textbox', { name });
  await waitFor(() => expect(field).toBeEnabled());
  fireEvent.change(field, { target: { value } });
}

const named = (name: string) => () => screen.getByRole('button', { name });
const field = (name: string) => () => screen.getByRole('textbox', { name });

/** Each page that saves what an organiser edits: a change made on it, its save and its Save. */
const PAGES: {
  page: string;
  change: () => Promise<void>;
  save: (answer: HttpResponseResolver) => ReturnType<typeof http.put>;
  button: () => HTMLElement;
  /** A field the save would replace what is typed in, on a page that has one. */
  held?: () => HTMLElement;
}[] = [
  {
    page: 'the contest’s settings',
    change: async () => {
      openContest('/settings');
      await type('Name', 'Spring again');
    },
    save: (answer) => http.put(`${CONTEST_API}/settings`, answer),
    button: named('Save settings'),
    held: field('Name'),
  },
  {
    page: 'how people enter the contest',
    change: async () => {
      openContest('/entry');
      await type('Max number of contestants', '7');
    },
    save: (answer) => http.put(`${CONTEST_API}/settings`, answer),
    button: named('Save how people enter'),
    held: field('Max number of contestants'),
  },
  {
    page: 'the contest’s leaderboards',
    change: async () => {
      openContest('/leaderboards');
      await userEvent.click(
        await screen.findByRole('button', { name: 'Add a leaderboard' }),
      );
      await waitFor(() => expect(named('Save')()).toBeEnabled());
    },
    save: (answer) => http.put(`${CONTEST_API}/settings`, answer),
    button: named('Save'),
  },
  {
    page: 'the task’s cards',
    change: async () => {
      openTask('');
      const most = await screen.findByLabelText(/^Most submissions/);
      await waitFor(() => expect(most).toBeEnabled());
      fireEvent.change(most, { target: { value: '7' } });
    },
    save: (answer) => http.post(`${TASK_API}/save`, answer),
    button: named('Save'),
    held: () => screen.getByLabelText(/^Most submissions/),
  },
  {
    page: 'the task’s title',
    change: async () => {
      openTask('/settings');
      await type('Title', 'Sums');
    },
    save: (answer) => http.post(`${TASK_API}/save`, answer),
    button: named('Save title'),
    held: field('Title'),
  },
  {
    page: 'the task’s statement',
    change: async () => {
      openTask('?card=statement');
      await type('Statement source', '# Sums\n');
    },
    save: (answer) => http.post(`${TASK_API}/save`, answer),
    button: named('Save statement'),
    held: field('Statement source'),
  },
  {
    page: 'a workflow’s draft',
    change: async () => {
      openEditor();
      await type('Description', 'Sums');
      fireEvent.blur(screen.getByRole('textbox', { name: 'Description' }));
    },
    save: (answer) => http.put(`${WORKFLOW_API}/draft`, answer),
    button: () => barButton('Save'),
  },
];

describe.each(PAGES)('a save of $page', { timeout: 20_000 }, (page) => {
  beforeEach(() => {
    // The formula line measures its text. jsdom's ranges have no client rects.
    Range.prototype.getClientRects = () => Object.assign([], { item: () => null });
  });

  it('keeps its button busy, and what is typed held, until it is answered', async () => {
    await page.change();
    server.use(
      page.save(async () => {
        await delay('infinite');
        return HttpResponse.json({});
      }),
    );
    await userEvent.click(page.button());

    await waitFor(() => expect(page.button()).toHaveAttribute('data-loading'));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(page.held?.().matches(':disabled, [readonly]') ?? true).toBe(true);
  });

  it('says why it was refused, where the keyboard is', async () => {
    await page.change();
    server.use(
      page.save(() =>
        problem(403, 'permission_denied', { detail: 'Only an admin may do this.' }),
      ),
    );
    await userEvent.click(page.button());

    const refusal = await screen.findByRole('alert');
    expect(refusal).toHaveTextContent('Couldn’t saveOnly an admin may do this.');
    expect(refusal).toHaveFocus();
    expect(page.button()).toBeEnabled();
  });

  it('says someone else changed it first, and offers to read theirs', async () => {
    await page.change();
    server.use(
      page.save(() =>
        problem(409, 'conflict', { detail: 'It has changed since you opened it.' }),
      ),
    );
    await userEvent.click(page.button());

    const conflict = await screen.findByRole('alert');
    expect(conflict).toHaveTextContent(
      'It has changed since you opened it.Nothing was saved, and your changes are still here.',
    );
    expect(conflict).toHaveFocus();
    await userEvent.click(within(conflict).getByRole('button', { name: 'Reload' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });
});
