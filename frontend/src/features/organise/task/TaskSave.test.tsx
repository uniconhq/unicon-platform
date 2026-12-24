import { describe, expect, it } from 'vitest';
import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse, type HttpResponseResolver } from 'msw';
import { renderApp } from '@/test/render';
import { problem, server, signedIn } from '@/test/server';
import {
  TASK_API,
  draftTask,
  publications,
  publishedTask,
  repoFiles,
  unchanged,
  published,
  fileContent,
} from '@/test/organiser';

const SAVE = `${TASK_API}/save`;

/** The statement saved as `content`, as the task's one save sends it. */
function statementSave(content: string, token = 'token-statement') {
  return {
    changes: [
      { path: 'statement.md', token, content, encoding: 'utf-8', remove: false },
    ],
    confirm: false,
    keep_as_draft: false,
  };
}

/** What a save that grades submissions again does, in the server's words. */
const REGRADED = {
  results_change: true,
  summary: 'Results change.',
  runs_again: ['4 submissions are graded again: the time limit changes.'],
  scores: ['The leaderboard Standings is counted again.'],
  reading: ['Nothing contestants read changes.'],
};

/** The lines of the list named `name` inside `inside`. */
function linesOf(inside: HTMLElement, name: string): (string | null)[] {
  return within(within(inside).getByRole('list', { name }))
    .getAllByRole('listitem')
    .map((item) => item.textContent);
}

/**
 * The sum task with its state, its publications and its top folder counted,
 * so a test can see that a save fetched each again, and its save answered by
 * `answer`.
 */
type Reads = { state: number; publications: number; tree: number };

function taskBackend(answer: HttpResponseResolver) {
  const reads: Reads = { state: 0, publications: 0, tree: 0 };
  const sent: unknown[] = [];
  server.use(
    signedIn,
    http.get(TASK_API, () => {
      reads.state += 1;
      return HttpResponse.json(publishedTask);
    }),
    http.get(`${TASK_API}/publications`, () => {
      reads.publications += 1;
      return HttpResponse.json(publications);
    }),
    http.get(`${TASK_API}/tree`, () => {
      reads.tree += 1;
      return undefined;
    }),
    ...repoFiles,
    http.post(SAVE, async (info) => {
      sent.push(await info.request.clone().json());
      return answer(info);
    }),
  );
  return { reads, sent };
}

/** The statement, on its card of the task's page, changed and saved. */
async function changeStatementAndSave() {
  fireEvent.change(await screen.findByRole('textbox', { name: 'Statement source' }), {
    target: { value: 'Write the sum of two numbers.\n Now.' },
  });
  await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
}

async function editAndSave() {
  renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
  await changeStatementAndSave();
}

/** Goes to one of the task's pages by the breadcrumb, as an organiser does. */
async function goTo(section: string) {
  const trail = screen.getByRole('navigation', { name: 'Breadcrumb' });
  const crumb = within(trail).queryByRole('link', { name: section });
  if (crumb !== null) {
    await userEvent.click(crumb);
    return;
  }
  await userEvent.click(within(trail).getByRole('button', { name: 'sum menu' }));
  await userEvent.click(await screen.findByRole('menuitem', { name: section }));
}

/**
 * The task's page and its publications read first, then the statement saved
 * from its card, as an organiser comes to it: so the reads the save leaves
 * stale are ones the page has. Answers how often each was read just before
 * the save.
 */
async function readThenEditAndSave(reads: Reads): Promise<Reads> {
  renderApp('/orgs/acme/contests/spring/tasks/sum');
  await screen.findByLabelText('Where the task stands');
  await goTo('Publications');
  await screen.findByRole('list', { name: 'Publications' });
  await goTo('sum');
  await screen.findByLabelText('Where the task stands');
  await screen.findByRole('textbox', { name: 'Statement source' });
  const before = { ...reads };
  await changeStatementAndSave();
  return before;
}

/** The publications page, read again after the save left them stale. */
async function toPublications() {
  await goTo('Publications');
  await screen.findByRole('list', { name: 'Publications' });
}

describe('saving the statement through the task’s one save', () => {
  it('shows the publication and what it does, then refetches the task', async () => {
    const { reads, sent } = taskBackend(() =>
      HttpResponse.json(
        published({
          grading_changed: true,
          changes: ['The time limit changes.'],
          regraded: 4,
          effect: REGRADED,
        }),
      ),
    );

    const before = await readThenEditAndSave(reads);

    const status = await screen.findByText('Saved and published as publication 3.');
    const outcome = status.parentElement as HTMLElement;
    expect(outcome).toHaveTextContent('Results change.');
    expect(linesOf(outcome, 'Runs again')).toEqual([
      '4 submissions are graded again: the time limit changes.',
    ]);
    expect(linesOf(outcome, 'Scores')).toEqual([
      'The leaderboard Standings is counted again.',
    ]);
    expect(linesOf(outcome, 'What contestants read')).toEqual([
      'Nothing contestants read changes.',
    ]);
    expect(sent).toEqual([statementSave('Write the sum of two numbers.\n Now.')]);
    // The page in view reads where the task stands again; the publications,
    // once their page is opened.
    await expect.poll(() => reads.state).toBeGreaterThan(before.state);
    await toPublications();
    expect(reads.publications).toBeGreaterThan(before.publications);
  });

  it('says when a publication moves nobody’s result, in the same parts and never that grading is unchanged', async () => {
    taskBackend(() => HttpResponse.json(published()));

    await editAndSave();

    const outcome = (await screen.findByText('Saved and published as publication 3.'))
      .parentElement as HTMLElement;
    expect(outcome).toHaveTextContent("Nobody's result changes.");
    expect(linesOf(outcome, 'Runs again')).toEqual([
      'No submission runs again: what runs, and how, is the same.',
    ]);
    expect(linesOf(outcome, 'Scores')).toEqual(['No score changes.']);
    expect(outcome).not.toHaveTextContent('does not change how the task grades');
    expect(outcome).not.toHaveTextContent('Notes:');
  });

  it('says what a first publication does: nothing runs again, and contestants read it from its release', async () => {
    taskBackend(() =>
      HttpResponse.json(
        published({
          number: 1,
          effect: {
            ...unchanged,
            runs_again: [
              "No submission runs again: this is the task's first publication.",
            ],
            scores: ['Points: main is worth up to 100.'],
            reading: ['Contestants read the task from its release.'],
          },
        }),
      ),
    );

    await editAndSave();

    const outcome = (await screen.findByText('Saved and published as publication 1.'))
      .parentElement as HTMLElement;
    expect(linesOf(outcome, 'Runs again')).toEqual([
      "No submission runs again: this is the task's first publication.",
    ]);
    expect(linesOf(outcome, 'Scores')).toEqual(['Points: main is worth up to 100.']);
    expect(linesOf(outcome, 'What contestants read')).toEqual([
      'Contestants read the task from its release.',
    ]);
  });

  it('shows the notes a publication makes under a label that says what they are', async () => {
    taskBackend(() =>
      HttpResponse.json(
        published({
          grading_changed: true,
          changes: ['The time limit changes.'],
          notes: [
            'sum shows its hidden results on 15 October 2026, 09:00.',
            'The leaderboard Practice ranks by points but counts none from sum.',
          ],
          regraded: 4,
          effect: REGRADED,
        }),
      ),
    );

    await editAndSave();

    const outcome = (await screen.findByText('Saved and published as publication 3.'))
      .parentElement as HTMLElement;
    expect(outcome).toHaveTextContent('About the task as published:');
    expect(linesOf(outcome, 'About the task as published')).toEqual([
      'sum shows its hidden results on 15 October 2026, 09:00.',
      'The leaderboard Practice ranks by points but counts none from sum.',
    ]);
    expect(outcome).not.toHaveTextContent('Notes:');
  });

  it('says nothing of notes when a publication has none', async () => {
    taskBackend(() => HttpResponse.json(published()));

    await editAndSave();

    const outcome = (await screen.findByText('Saved and published as publication 3.'))
      .parentElement as HTMLElement;
    expect(
      within(outcome).queryByRole('list', { name: 'About the task as published' }),
    ).toBeNull();
    expect(outcome).not.toHaveTextContent('graded again');
  });

  it('shows a draft with its errors at their paths, and that the last publication keeps grading', async () => {
    const { reads } = taskBackend(() =>
      HttpResponse.json({
        version: '4d5e6f',
        errors: draftTask.errors,
        held_back: [],
      }),
    );

    const before = await readThenEditAndSave(reads);

    const outcome = (await screen.findByText(/Saved as a draft/))
      .parentElement as HTMLElement;
    expect(outcome).toHaveTextContent(
      'contestants are still graded on the last publication',
    );
    expect(within(outcome).getByRole('list', { name: 'Errors' })).toHaveTextContent(
      'Inputs: setter: There is no file under data/hidden/ in the task.',
    );
    await expect.poll(() => reads.state).toBeGreaterThan(before.state);
  });

  it('asks first during the contest in the words of what the save does, and publishes once confirmed', async () => {
    const { sent } = taskBackend(({ request }) =>
      request
        .clone()
        .json()
        .then((body) =>
          (body as { confirm: boolean }).confirm
            ? HttpResponse.json(
                published({
                  grading_changed: true,
                  changes: ['The time limit changes.'],
                  regraded: 4,
                  effect: REGRADED,
                }),
              )
            : problem(409, 'confirmation_required', {
                detail:
                  'The contest is running, so this save asks before it publishes. Publish it, or keep it as a draft.',
                changes: ['The time limit changes.'],
                regrades: 4,
                ...REGRADED,
                hiding: ['Contestants may have kept samples shown since noon.'],
                asked: 'b1c2d3e:12',
              }),
        ),
    );

    await editAndSave();

    const alert = await screen.findByRole('alert');
    // The first line, then each part with its lines, then the server's question.
    expect(alert.textContent).toMatch(
      /^Results change\.Runs again4 submissions .*Scores.*What contestants read.*The contest is running, so this save asks before it publishes\. Publish it, or keep it as a draft\./,
    );
    expect(linesOf(alert, 'Runs again')).toEqual([
      '4 submissions are graded again: the time limit changes.',
    ]);
    expect(linesOf(alert, 'Scores')).toEqual([
      'The leaderboard Standings is counted again.',
    ]);
    expect(linesOf(alert, 'What contestants read')).toEqual([
      'Nothing contestants read changes.',
    ]);
    expect(linesOf(alert, 'Contestants have already seen this')).toEqual([
      'Contestants may have kept samples shown since noon.',
    ]);
    expect(alert).not.toHaveTextContent('changes how the task grades');

    await userEvent.click(
      within(alert).getByRole('button', { name: 'Publish the change' }),
    );

    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    expect(sent).toHaveLength(2);
    // A confirmation stands only for the save it was asked about.
    expect(sent[1]).toEqual({
      ...(sent[0] as object),
      confirm: true,
      asked: 'b1c2d3e:12',
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('holds the statement as it was asked about while the question stands, so nothing typed meanwhile is lost', async () => {
    taskBackend(() =>
      problem(409, 'confirmation_required', {
        changes: [],
        regrades: 0,
        ...unchanged,
        asked: 'b1c2d3e:12',
      }),
    );

    await editAndSave();

    const alert = await screen.findByRole('alert');
    expect(
      within(alert).getByRole('button', { name: 'Publish the change' }),
    ).toBeVisible();
    expect(screen.getByRole('textbox', { name: 'Statement source' })).toHaveAttribute(
      'readonly',
    );
    expect(screen.getByRole('button', { name: 'Save statement' })).toBeDisabled();
  });

  it('asks before a statement fix that moves nobody’s result too', async () => {
    taskBackend(() =>
      problem(409, 'confirmation_required', {
        changes: [],
        regrades: 0,
        ...unchanged,
        reading: ['The statement changes.'],
      }),
    );

    await editAndSave();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("Nobody's result changes.");
    expect(linesOf(alert, 'What contestants read')).toEqual(['The statement changes.']);
    expect(within(alert).getByRole('button', { name: 'Keep as draft' })).toBeVisible();
  });

  it('keeps a grading change as a draft instead, saying what it held back', async () => {
    const { sent } = taskBackend(({ request }) =>
      request
        .clone()
        .json()
        .then((body) =>
          (body as { keep_as_draft: boolean }).keep_as_draft
            ? HttpResponse.json({
                version: '4d5e6f',
                errors: [],
                held_back: ['The way the task grades changed.'],
              })
            : problem(409, 'confirmation_required', {
                changes: ['The way the task grades changed.'],
                ...unchanged,
              }),
        ),
    );

    await editAndSave();
    await userEvent.click(
      within(await screen.findByRole('alert')).getByRole('button', {
        name: 'Keep as draft',
      }),
    );

    const outcome = (await screen.findByText(/Saved as a draft/))
      .parentElement as HTMLElement;
    expect(within(outcome).getByRole('list', { name: 'Held back' })).toHaveTextContent(
      'The way the task grades changed.',
    );
    expect(sent[1]).toEqual({ ...(sent[0] as object), keep_as_draft: true });
  });

  it('says someone else changed the statement since, with whose it is now, and saves nothing until a side is chosen', async () => {
    const { sent } = taskBackend(() => problem(409, 'conflict'));
    let reads = 0;
    server.use(
      http.get(`${TASK_API}/files/:path`, ({ params }) => {
        if (params['path'] !== 'statement.md') return undefined;
        reads += 1;
        return HttpResponse.json(
          fileContent({
            path: 'statement.md',
            content: reads === 1 ? 'Add two numbers.\n' : 'Theirs.\n',
            token: reads === 1 ? 'token-statement' : 'token-theirs',
          }),
        );
      }),
    );

    await editAndSave();

    const merge = await screen.findByRole('alert');
    expect(merge).toHaveTextContent(
      'Since you started, someone else changed a file this save also changes.',
    );
    const row = within(merge).getByRole('radiogroup', { name: 'Statement' });
    expect(row).toHaveTextContent('Yours: Your text');
    expect(sent).toHaveLength(1);
    expect(screen.getByRole('textbox', { name: 'Statement source' })).toHaveValue(
      'Write the sum of two numbers.\n Now.',
    );
  });

  it.each([
    ['reserved_path', 403, { paths: ['task.yaml'] }, 'task.yaml'],
    ['admin_only', 403, { keys: ['statement.md'] }, 'statement.md'],
    ['invalid_path', 422, { path: '../other/task.yaml' }, '../other/task.yaml'],
  ])('shows a %s refusal with what it names', async (code, status, members, named) => {
    taskBackend(() =>
      problem(status, code, { detail: `${code} said why`, ...members }),
    );

    await editAndSave();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(`${code} said why`);
    expect(
      within(alert).getByRole('list', { name: 'What stands in the way' }),
    ).toHaveTextContent(named);
    expect(screen.getByRole('textbox', { name: 'Statement source' })).toHaveValue(
      'Write the sum of two numbers.\n Now.',
    );
  });
});
