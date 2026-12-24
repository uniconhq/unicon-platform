import { createHash } from 'node:crypto';
import { writeFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { json, refuse } from './answers';
import { organiserState, stubOrganiserApi } from './organiser-api';

type Schemas = components['schemas'];

/**
 * An organiser changes a contest already made, by real clicks: beside another
 * organiser, its times and how people enter, which tasks it has, and back to
 * what it was. The API is stubbed.
 */
const SPRING = '/api/v1/orgs/acme/contests/spring';
const SUM = `${SPRING}/tasks/sum`;
const PAGES = '/orgs/acme/contests/spring';

async function organise(page: Page) {
  const state = organiserState();
  state.orgMade = true;
  await stubOrganiserApi(page, state);
  return state;
}

/** Spring open since this morning, and until this afternoon. */
const STARTED =
  'name: Spring 2026\nstart: 2026-09-29T09:00:00Z\nend: 2026-09-29T14:00:00Z\nstate: published\nvisibility: signed-in\n';

test('two organisers save the settings: one part each is kept, the same part is not saved over', async ({
  page,
  context,
}) => {
  const state = await organise(page);
  const other = await context.newPage();
  await stubOrganiserApi(other, state);
  const form = (of: Page) => of.getByRole('form', { name: 'Contest settings' });
  const field = (of: Page, name: string) =>
    form(of).getByRole('textbox', { name, exact: true });
  const save = (of: Page) =>
    form(of).getByRole('button', { name: 'Save settings' }).click();
  await page.goto(`${PAGES}/settings`);
  await other.goto(`${PAGES}/settings`);
  await expect(field(page, 'Name')).toHaveValue('Spring 2026');
  await expect(field(other, 'Name')).toHaveValue('Spring 2026');

  await field(other, 'Name').fill('Spring Open');
  await save(other);
  await expect(other.getByText('Saved.')).toBeVisible();
  await field(page, 'Description').fill('Five hours.');
  await save(page);
  await expect(page.getByText('Their changes are kept too.')).toBeVisible();
  expect(state.contestValues).toMatchObject({
    name: 'Spring Open',
    description: 'Five hours.',
  });

  await field(page, 'Name').fill('Spring Cup');
  await save(page);
  await expect
    .poll(() => state.contestValues)
    .toMatchObject({ name: 'Spring Cup', description: 'Five hours.' });
  await field(other, 'Name').fill('Spring Final');
  await save(other);
  const conflict = other.getByRole('alert');
  await expect(conflict).toContainText('Nothing was saved');
  await expect(field(other, 'Name')).toHaveValue('Spring Final');
  expect(state.contestValues).toMatchObject({ name: 'Spring Cup' });
  await conflict.getByRole('button', { name: 'Reload' }).click();
  await expect(field(other, 'Name')).toHaveValue('Spring Cup');
});

test('two organisers save one statement: the second chooses whose is kept', async ({
  page,
  context,
}) => {
  const state = await organise(page);
  const other = await context.newPage();
  await stubOrganiserApi(other, state);
  const write = async (on: Page, text: string) => {
    await on.getByRole('textbox', { name: 'Statement source' }).click();
    await on.keyboard.press('ControlOrMeta+a');
    await on.keyboard.type(text);
    await on.getByRole('button', { name: 'Save statement' }).click();
  };
  for (const one of [page, other]) {
    await one.goto(`${PAGES}/tasks/sum?card=statement`);
    await expect(one.getByRole('textbox', { name: 'Statement source' })).toContainText(
      'Write the sum.',
    );
  }

  await write(other, 'Theirs.');
  await expect(other.getByText('Saved and published as publication 2.')).toBeVisible();
  await write(page, 'Mine.');
  const conflict = page.getByRole('alert');
  await expect(conflict).toContainText(
    'Since you started, someone else changed a file',
  );
  expect(state.statement).toBe('Theirs.');

  await conflict.getByRole('button', { name: 'Save yours over theirs' }).click();
  const over = page.getByRole('dialog', { name: 'Save yours over theirs?' });
  await over.getByRole('button', { name: 'Save yours over theirs' }).click();
  await expect(page.getByText('Saved and published as publication 3.')).toBeVisible();
  expect(state.statement).toBe('Mine.');
});

test('two organisers save one task’s cards: the second is told and reloads theirs', async ({
  page,
  context,
}) => {
  const state = await organise(page);
  const other = await context.newPage();
  await stubOrganiserApi(other, state);
  const limit = (of: Page) =>
    of
      .getByRole('region', { name: 'Inputs' })
      .getByRole('group', { name: 'Time limit (seconds)' })
      .getByRole('textbox', { name: /^Time limit/ });
  const bar = (of: Page) => of.getByRole('region', { name: 'Save the task' });
  for (const one of [page, other]) {
    await one.goto(`${PAGES}/tasks/sum`);
    await expect(limit(one)).toHaveValue('2');
  }
  await limit(other).fill('3');
  await bar(other).getByRole('button', { name: 'Save' }).click();
  await expect(bar(other).getByRole('status')).toContainText('publication 2');

  await limit(page).fill('4');
  await bar(page).getByRole('button', { name: 'Save' }).click();
  const conflict = page.getByRole('alert');
  await expect(conflict).toContainText('Nothing was saved');
  await expect(limit(page)).toHaveValue('4');
  expect(state.taskSaves).toHaveLength(1);
  await conflict.getByRole('button', { name: 'Reload' }).click();
  await expect(limit(page)).toHaveValue('3');
});

test('an organiser sets the contest’s times, how people enter, and a task’s times', async ({
  page,
}) => {
  const state = await organise(page);
  await page.goto(`${PAGES}/settings`);
  const settings = page.getByRole('form', { name: 'Contest settings' });
  await settings.getByLabel(/^Start/).fill('2030-10-02T10:00');
  await settings.getByLabel(/^End/).fill('2030-10-02T15:30');
  await settings.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  const utc = (local: string) =>
    page.evaluate((text) => new Date(text).getTime(), local);
  const saved = (key: string) => Date.parse(String(state.contestValues?.[key]));
  expect(saved('start')).toBe(await utc('2030-10-02T10:00'));
  expect(saved('end')).toBe(await utc('2030-10-02T15:30'));

  await page.goto(`${PAGES}/entry`);
  await page.getByRole('button', { name: 'Contest code' }).click();
  const save = page.getByRole('button', { name: 'Save how people enter' });
  await expect(save).toBeDisabled();
  await page.getByRole('textbox', { name: 'Code' }).fill('spring-26');
  await page
    .getByRole('radiogroup', { name: 'Registration closes' })
    .getByRole('radio', { name: 'At a time' })
    .check();
  await page.getByLabel(/^Closes at/).fill('2030-10-02T09:00');
  await page.getByRole('textbox', { name: 'Max number of contestants' }).fill('40');
  await save.click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(state.contestValues).toMatchObject({
    registration: {
      ways: [{ signup: { code: 'spring-26' } }],
      capacity: 40,
    },
  });

  await page.goto(PAGES);
  await page.getByRole('button', { name: 'Change A · Sum in this contest' }).click();
  const timeline = page.getByRole('dialog', { name: 'A · Sum in this contest' });
  await timeline
    .getByRole('radiogroup', { name: 'Due' })
    .getByRole('radio', { name: 'At a time' })
    .check();
  await timeline.getByLabel(/^Due at/).fill('2030-10-02T12:00');
  await timeline
    .getByRole('radiogroup', { name: 'Closes' })
    .getByRole('radio', { name: 'At a time' })
    .check();
  await timeline.getByLabel(/^Closes at/).fill('2030-10-02T13:00');
  await timeline.getByRole('button', { name: 'Save' }).click();
  await expect(timeline.getByText('Saved.')).toBeVisible();
  const [task] = state.contestValues?.['tasks'] as Record<string, unknown>[];
  expect(Date.parse(String(task?.['due']))).toBe(await utc('2030-10-02T12:00'));
  expect(Date.parse(String(task?.['closes']))).toBe(await utc('2030-10-02T13:00'));
});

/** Spring's tasks as its settings list them, each named and lettered by its place. */
async function stubTasks(page: Page, state: ReturnType<typeof organiserState>) {
  state.contestYaml = `${STARTED}tasks:\n  - id: sum\n  - id: sort\n`;
  const submissions: Record<string, number> = { sum: 2, sort: 0 };
  const withdrawn = new Set<string>();
  const listed = () =>
    (state.contestValues?.['tasks'] ?? [{ id: 'sum' }, { id: 'sort' }]) as {
      id: string;
    }[];
  await page.route(`**${SPRING}/organise/tasks`, (route) =>
    json(
      route,
      listed().map(({ id }, at): Schemas['TaskStanding'] => ({
        task: { name: id },
        label: 'AB'.charAt(at),
        marks: null,
        state: {
          head: 'head-1',
          latest: null,
          draft: false,
          errors: [],
          statement_written: true,
          head_statement_written: true,
          missing: [],
          toolchains: {},
          results: { released: false, history: [] },
          may: {
            manage: true,
            edit_admin_settings: true,
            locked_keys: [],
            see_people: true,
            manage_people: true,
            give_admin: true,
          },
        },
        timeline: {
          release_at: '2026-09-29T09:00:00Z',
          due: null,
          closes: '2026-09-29T14:00:00Z',
        },
        submissions: submissions[id] ?? 0,
        take_out: withdrawn.has(id)
          ? null
          : (submissions[id] ?? 0) > 0
            ? 'withdraw'
            : 'remove',
        withdrawn: withdrawn.has(id),
      })),
    ),
  );
  await page.route(`**${SPRING}/tasks/*/take-out`, (route) => {
    const id = route.request().url().split('/').at(-2) ?? '';
    const { confirmed } = route.request().postDataJSON() as Schemas['TakeOutRequest'];
    const would = (submissions[id] ?? 0) > 0 ? 'withdraw' : 'remove';
    if (confirmed !== would)
      return refuse(route, 409, 'take_out_changed', 'Its submissions changed.', {
        take_out: would,
        submissions: submissions[id],
      });
    if (would === 'withdraw') withdrawn.add(id);
    else
      state.contestValues = {
        ...state.contestValues,
        tasks: listed().filter((task) => task.id !== id),
      };
    return json(route, { done: would } satisfies Schemas['TakenOut']);
  });
  await page.route(`**${SPRING}/tasks/*/put-back`, (route) => {
    withdrawn.delete(route.request().url().split('/').at(-2) ?? '');
    return json(route, { notes: [] } satisfies Schemas['PutBack']);
  });
  return { submissions, listed };
}

test('an organiser reorders the tasks, withdraws one and puts it back, and removes another', async ({
  page,
}) => {
  const state = await organise(page);
  const { submissions, listed } = await stubTasks(page, state);
  await page.goto(PAGES);
  const rows = page.getByRole('list', { name: 'Tasks' }).getByRole('listitem');
  await expect(rows).toHaveText([/A · Sum/, /B · sort/]);

  await page.getByRole('button', { name: 'Move B · sort up' }).click();
  const moving = page.getByRole('dialog', { name: 'Move B · sort up?' });
  await expect(moving).toContainText('B · sort becomes A');
  await moving.getByRole('button', { name: 'Move it up' }).click();
  await expect(rows).toHaveText([/A · sort/, /B · Sum/]);
  expect(listed().map(({ id }) => id)).toEqual(['sort', 'sum']);

  await page.getByRole('button', { name: 'Change B · Sum in this contest' }).click();
  await page.getByRole('button', { name: 'Withdraw B · Sum from the contest' }).click();
  const withdrawing = page.getByRole('dialog', {
    name: 'Withdraw B · Sum from the contest?',
  });
  await expect(withdrawing).toContainText('B · Sum has 2 submissions.');
  await withdrawing.getByRole('button', { name: 'Withdraw it' }).click();
  await expect(rows.nth(1)).toContainText('Withdrawn');

  await page.getByRole('button', { name: 'Put B · Sum back in the contest' }).click();
  const back = page.getByRole('dialog', { name: 'Put B · Sum back in the contest?' });
  await back.getByRole('button', { name: 'Put it back' }).click();
  await expect(back).toHaveCount(0);
  await expect(rows.nth(1)).not.toContainText('Withdrawn');

  await page.getByRole('button', { name: 'Change A · sort in this contest' }).click();
  await page.getByRole('button', { name: 'Remove A · sort from the contest' }).click();
  const removing = page.getByRole('dialog', {
    name: 'Remove A · sort from the contest?',
  });
  submissions['sort'] = 1;
  await removing.getByRole('button', { name: 'Remove it' }).click();
  const instead = page.getByRole('dialog', {
    name: 'Withdraw A · sort from the contest?',
  });
  await expect(instead).toContainText('it can no longer be removed, only withdrawn');
  submissions['sort'] = 0;
  await instead.getByRole('button', { name: 'Withdraw it' }).click();
  await expect(removing).toContainText('This cannot be undone.');
  await removing.getByRole('button', { name: 'Remove it' }).click();
  await expect(rows).toHaveText([/A · Sum/]);
});

test('a manager restores an older publication of a task', async ({ page }) => {
  const state = await organise(page);
  state.published = 2;
  const publication = (number: number): Schemas['Publication'] => ({
    number,
    version: `head-${String(number)}`,
    grading_changed: false,
    changes: number === 2 ? ['The time limit changes.'] : [],
    at: `2026-09-2${String(number)}T09:00:00Z`,
    check: null,
    failed_checks: [],
    failed_programs: [],
  });
  const asked: unknown[] = [];
  await page.route(`**${SUM}/publications`, (route) =>
    json(
      route,
      Array.from({ length: state.published }, (_, at) => publication(at + 1)),
    ),
  );
  await page.route(`**${SUM}/restore`, (route) => {
    const body = route.request().postDataJSON() as Schemas['RestoreRequest'];
    asked.push(body.version);
    if (!body.confirm)
      return refuse(
        route,
        409,
        'confirmation_required',
        'It changes how the task grades.',
      );
    state.published += 1;
    return json(route, {
      number: state.published,
      grading_changed: false,
      changes: [],
      notes: [],
      regraded: 0,
      rescored: 0,
      check: null,
      regrade: null,
      effect: {
        results_change: false,
        summary: "Nobody's result changes.",
        runs_again: [],
        scores: [],
        reading: [],
      },
    } satisfies Schemas['Published']);
  });
  await page.goto(`${PAGES}/tasks/sum/publications`);
  const list = page.getByRole('list', { name: 'Publications' });
  await expect(list).toContainText('Publication 2');
  await expect(page.getByRole('button', { name: 'Restore publication 2' })).toHaveCount(
    0,
  );

  await page.getByRole('button', { name: 'Restore publication 1' }).click();
  const question = page.getByRole('alert');
  await expect(question).toContainText('It changes how the task grades.');
  expect(state.published).toBe(2);
  await question.getByRole('button', { name: /^(Save|Yes|Publish)/ }).click();
  await expect(list).toContainText('Publication 3');
  await expect(page.getByText('Saved and published as publication 3.')).toBeVisible();
  expect(asked).toEqual(['head-1', 'head-1']);
});

test('an admin archives a finished contest, and restores its older settings', async ({
  page,
}) => {
  const state = await organise(page);
  state.contestYaml = `${STARTED.replace('T14:00', 'T09:30')}tasks:\n  - id: sum\n`;
  await page.goto(PAGES);
  const status = page.getByRole('region', { name: 'Status' });
  await status.getByRole('button', { name: 'Archive' }).click();
  const archiving = page.getByRole('dialog', { name: 'Archive the contest?' });
  await expect(archiving).toContainText('Nobody can submit to its tasks any more');
  await archiving.getByRole('button', { name: 'Archive' }).click();
  await expect(archiving).toHaveCount(0);
  await expect(status.getByRole('button', { name: 'Archive' })).toHaveCount(0);
  expect(state.contestValues).toMatchObject({ state: 'archived' });

  const change = (version: string, message: string, at: string): Schemas['Change'] => ({
    version,
    message,
    at,
    author: 'kenny',
    author_id: 7,
  });
  await page.route(`**${SPRING}/history?**`, (route) =>
    json(route, [
      change('bbbbbbbbbb', 'Archive the contest', '2026-09-29T10:00:00Z'),
      change('aaaaaaaaaa', 'Open the contest', '2026-09-28T10:00:00Z'),
    ]),
  );
  await page.route(`**${SPRING}/files/contest.yaml`, (route) =>
    json(route, {
      path: 'contest.yaml',
      encoding: 'utf-8',
      content: 'name: Spring 2026\n',
      token: 'token-file',
      upload: null,
      version: 'bbbbbbbbbb',
      href: null,
    } satisfies Schemas['FileContent']),
  );
  await page.route(`**${SPRING}/files/contest.yaml/rollback`, (route) => {
    const { version, token } = route
      .request()
      .postDataJSON() as Schemas['RollbackFile'];
    expect({ version, token }).toEqual({ version: 'aaaaaaaaaa', token: 'token-file' });
    state.contestValues = { ...state.contestValues, state: 'published' };
    return json(route, {
      version: 'cccccccccc',
      notes: [],
    } satisfies Schemas['Written']);
  });
  await page.goto(`${PAGES}/settings`);
  await page.getByText('The settings as stored').click();
  await page.getByRole('button', { name: 'Every change' }).click();
  await page
    .getByRole('button', { name: /^Restore the settings as they were on / })
    .click();
  await expect(page.getByText(/^Saved as version /)).toBeVisible();
  await page.goto(PAGES);
  await expect(status.getByRole('button', { name: 'Archive' })).toBeVisible();
});

const MB = 1024 * 1024;

/** The task's uploads in parts of 5 MB, as `sent` and the store hold them. */
async function stubParts(page: Page, transfer: Schemas['Transfer']) {
  const sent: number[] = [];
  let made = transfer.parts.length > 0;
  await page.route(`**${SUM}/organise/part-uploads**`, (route) => {
    const request = route.request();
    if (request.method() !== 'POST')
      return json(route, made && transfer.status === 'open' ? [transfer] : []);
    made = true;
    const asked = request.postDataJSON() as Schemas['PartUploadRequest'];
    return json(route, Object.assign(transfer, asked), 201);
  });
  await page.route(`**${SUM}/organise/part-uploads/*`, (route) =>
    json(route, transfer),
  );
  await page.route(`**${SUM}/organise/part-uploads/*/sign`, (route) => {
    const { numbers } = route.request().postDataJSON() as { numbers: number[] };
    return json(
      route,
      Object.fromEntries(
        numbers.map((number) => [number, `/unicon-uploads/part?number=${number}`]),
      ),
    );
  });
  await page.route('**/unicon-uploads/part?**', (route) => {
    sent.push(Number(new URL(route.request().url()).searchParams.get('number')));
    return route.fulfill({ status: 200, headers: { etag: '"part"' } });
  });
  await page.route(`**${SUM}/organise/part-uploads/*/finish`, (route) => {
    transfer.status = 'stored';
    return json(route, transfer);
  });
  return sent;
}

test('a file too large for one request goes up in parts, and an interrupted one goes on', async ({
  page,
}, testInfo) => {
  const state = await organise(page);
  const file = testInfo.outputPath('statement.md');
  const bytes = Buffer.alloc(11 * MB, 'a');
  await writeFile(file, bytes);
  const digest = createHash('sha256').update(bytes).digest('hex');
  const transfer: Schemas['Transfer'] = {
    id: '0c000000-0000-4000-8000-000000000001',
    status: 'open',
    path: 'statement.md',
    sha256: digest,
    size: bytes.length,
    part_size: 5 * MB,
    reason: null,
    deadline_at: '2026-10-02T12:00:00Z',
    parts: [{ number: 1, etag: '"part"', size: 5 * MB }],
  };
  const sent = await stubParts(page, transfer);
  await page.route(`**${SUM}/files/statement.md`, (route) =>
    json(route, {
      path: 'statement.md',
      encoding: 'utf-8',
      content: 'version https://git-lfs.github.com/spec/v1\n',
      token: `token-${String(state.statementSaves + 1)}`,
      upload: { size: 10 * MB, digest: 'ab'.repeat(32) },
      version: 'v0',
      href: null,
    } satisfies Schemas['FileContent']),
  );
  await page.goto(`${PAGES}/tasks/sum`);

  const unfinished = page.getByRole('region', { name: 'Unfinished uploads' });
  await unfinished.getByLabel('Resume statement.md').setInputFiles({
    name: 'other.md',
    mimeType: 'text/markdown',
    buffer: Buffer.from('another file'),
  });
  await expect(page.getByText(/This is not the file the upload started/)).toBeVisible();
  expect(sent).toEqual([]);
  await unfinished.getByLabel('Resume statement.md').setInputFiles(file);
  await expect(page.getByText('Saved and published as publication 2.')).toBeVisible();
  expect(sent.toSorted()).toEqual([2, 3]);
  expect(state.saved).toMatchObject({ path: 'statement.md', upload: transfer.id });

  sent.length = 0;
  Object.assign(transfer, { status: 'open', parts: [] });
  await page.goto(`${PAGES}/tasks/sum?card=statement`);
  await page.getByRole('button', { name: 'Upload again' }).click();
  const again = page.getByRole('region', { name: 'Upload statement.md again' });
  await again.getByLabel('New statement.md').setInputFiles(file);
  await again.getByRole('button', { name: 'Upload and save' }).click();
  await expect(page.getByText('Saved and published as publication 3.')).toBeVisible();
  expect(sent.toSorted()).toEqual([1, 2, 3]);
});
