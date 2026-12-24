import { partTransfer, partTransport } from '@/test/part-uploads';
import { beforeEach, describe, expect, it } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import type { UserEvent } from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { problem, server } from '@/test/server';
import {
  CLASSIC,
  WORKFLOW_API,
  versionOf,
  valuesOf,
  workflowBox,
  filePort,
  workflowItem,
} from '@/test/workflows';
import type { TreeEntry } from '@/api/schema';
import type { SaveChange } from '@/api/types';
import { uniconTokens } from '@/theme/theme';
import {
  EDITOR_PAGE,
  openEditor,
  findDialog,
  barButton,
  drawer,
  entryButton,
  noDrawer,
  findPart,
  openInput,
  openMenu,
  openFiles,
  openOutputs,
  part,
  openStep,
  stepPanel,
  outputButton,
  portButton,
  savedValues,
  stepBox,
  toolButton,
  trayButton,
} from '@/test/workflow-editor';
import { expectAskedToLeave } from '@/test/leave';
import { nth } from '@/test/nth';
import { fileContent, treeEntry } from '@/test/organiser';
import { INPUTS_SHOWN_KEY } from '../graph/inputs-shown';

type Values = Record<string, unknown>;

/** The `with` of the step `id` in a draft's values. */
function withOf(values: Values, id: string): Values {
  const step = (values.steps as Values[]).find((each) => each.id === id);
  return (step?.with ?? {}) as Values;
}

/** CLASSIC with its two steps linked, run checking run's output as it goes. */
const GAME = CLASSIC.replace('outputs:\n', 'links: [run -> check]\noutputs:\n');

// Most tests read the inputs' and files' boxes, which a browser shows once it
// chooses to.
beforeEach(() => {
  localStorage.setItem(INPUTS_SHOWN_KEY, 'shown');
});

describe('the workflow editor', () => {
  it('opens an empty draft with its tray and the no-steps problem', async () => {
    const message = 'A workflow needs at least one step. Add one from the tray.';
    openEditor({
      draft: 'steps: []\n',
      problems: () => [{ path: ['steps'], message }],
    });
    expect(await screen.findByText(message, { exact: false })).toBeVisible();
    // The banner says it once, with nothing beside it to say it again.
    expect(screen.queryByText(/make a version/)).toBeNull();
    expect(screen.queryByRole('group', { name: /^Step / })).toBeNull();
    expect(trayButton('Primitives', 'Run programs')).toBeVisible();
  });

  it('draws each step, the inputs and the outputs as boxes', async () => {
    openEditor();

    expect(await stepBox('run')).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Step check' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Input submission' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Outputs' })).toBeInTheDocument();
  });

  it('opens the drawer below the bar, so Save and the bar stay in reach', async () => {
    const { user } = openEditor();

    await stepBox('run');
    // jsdom lays nothing out: the bar's frame says where it ends.
    const frame = part('[role="toolbar"]', 'The workflow').parentElement;
    if (frame === null) throw new Error('the bar has a frame');
    frame.getBoundingClientRect = () => new DOMRect(0, 0, 1000, 120);
    await openInput(user, 'submission');

    expect(drawer('Inputs').style.top).toBe('120px');
  });

  it('opens a box in a drawer, which Escape and its × close', async () => {
    const { user } = openEditor();

    await openStep(user, 'run');
    const open = screen.getByRole('complementary', { name: 'Step run' });
    expect(within(open).getByRole('heading', { name: 'Step run' })).toHaveFocus();
    expect(within(open).getByText('Run programs')).toBeInTheDocument();
    expect(
      within(open).getByText(
        'Seconds of CPU time the program may use, over all its threads',
        {
          exact: false,
        },
      ),
    ).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(noDrawer()).toBe(true);

    await openOutputs(user);
    await user.click(within(drawer('Outputs')).getByRole('button', { name: 'Close' }));
    expect(noDrawer()).toBe(true);
  });

  it('keeps under Details what the author never acts on', async () => {
    const { user } = openEditor();

    const panel = await openStep(user, 'run');
    const details = within(panel).getByText('Details').closest('details');
    expect(details).not.toBeNull();
    expect(details).not.toHaveTextContent(/container/);
    // The outcome in the primitive's own words, then each word in its colour.
    expect(details).toHaveTextContent(
      'Outcome it reports: Whether the program finished cleanly within its limits, did not (ended says how), or its source did not compile, so nothing ran.',
    );
    expect(
      within(details as HTMLElement).getByLabelText('Outcomes it reports'),
    ).toHaveTextContent('finishedunfinishedcompile_error');
    // What the step gets, in seconds and whole units, the limits the task raises
    // said so, and the contestant's program inside it.
    expect(details).toHaveTextContent(
      'What this step gets each time it runs: up to 5 seconds, 1136 MB of memory, 160 processes, 64 MB of output; its time grows with the time_limit input and what its wall_time_limit is given and its memory with the memory_limit input. The contestant’s program runs inside it, within the time_limit input, what its wall_time_limit is given and the memory_limit input.',
    );
    expect(details).not.toHaveTextContent(/GPU|ms of/);
    expect(
      within(within(panel).getByRole('list', { name: 'What it gives' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).not.toContainEqual(expect.stringMatching(/^outcome/));
  });

  it('links a step with another from its drawer', async () => {
    const { user } = openEditor();

    const run = await openStep(user, 'run');
    expect(within(run).queryByRole('checkbox', { name: /Stop the others/ })).toBeNull();
    await user.selectOptions(
      within(run).getByRole('combobox', { name: 'Link it with' }),
      'check',
    );

    expect((await savedValues(user)).links).toEqual(['run -> check']);
  });

  it('opens a link with the pipes the server names, turns it round, and removes it', async () => {
    const { user } = openEditor({
      draft: GAME,
      pipes: (values) =>
        (values.links as string[]).flatMap((link, index) => {
          const [writer = '', , reader = ''] = link.split(' ');
          return [
            {
              link: index,
              writer,
              reader,
              written: `/pipes/to_${reader}`,
              read: `/pipes/from_${writer}`,
            },
          ];
        }),
    });

    const run = await openStep(user, 'run');
    await user.click(within(run).getByRole('button', { name: 'The link with check' }));
    const link = drawer('Link');
    expect(await within(link).findByRole('listitem')).toHaveTextContent(
      'run writes to /pipes/to_check, and check reads it from /pipes/from_run.',
    );

    await user.click(within(link).getByRole('radio', { name: 'check to run' }));
    expect(within(link).queryByText(/to_check/)).toBeNull();
    expect(await within(link).findByRole('listitem')).toHaveTextContent(
      'check writes to /pipes/to_run, and run reads it from /pipes/from_check.',
    );
    expect((await savedValues(user)).links).toEqual(['check -> run']);
    await user.click(
      within(drawer('Link')).getByRole('button', { name: 'Remove the link' }),
    );
    expect(noDrawer()).toBe(true);
    expect(await savedValues(user)).not.toHaveProperty('links');
  });

  it('says a link’s problem in its drawer', async () => {
    const message = 'run and check are linked above already.';
    const { user } = openEditor({
      draft: GAME,
      problems: () => [{ path: ['links', 0], message }],
    });

    const run = await openStep(user, 'run');
    await user.click(within(run).getByRole('button', { name: 'The link with check' }));
    expect(
      await within(drawer('Link')).findByRole('list', {
        name: 'Problems with this link',
      }),
    ).toHaveTextContent(message);
  });

  it('ticks Stop the others on a linked step, which shows its program’s ports', async () => {
    const { user } = openEditor({ draft: GAME });

    const check = await openStep(user, 'check');
    expect(within(check).queryByText('stops_others', { exact: false })).toBeNull();
    await user.click(
      within(check).getByRole('checkbox', { name: 'Stop the others when this ends' }),
    );

    expect(withOf(await savedValues(user), 'check')).toMatchObject({
      stops_others: true,
    });
  });

  it('keeps Stop the others after the link goes, so it can be unticked', async () => {
    const { user } = openEditor({ draft: GAME });

    const check = await openStep(user, 'check');
    await user.click(
      within(check).getByRole('checkbox', { name: 'Stop the others when this ends' }),
    );
    await user.click(within(check).getByRole('button', { name: 'The link with run' }));
    await user.click(
      within(drawer('Link')).getByRole('button', { name: 'Remove the link' }),
    );
    const unlinked = await openStep(user, 'check');
    await user.click(
      within(unlinked).getByRole('checkbox', {
        name: 'Stop the others when this ends',
      }),
    );

    const saved = await savedValues(user);
    expect(saved).not.toHaveProperty('links');
    expect(withOf(saved, 'check')).not.toHaveProperty('stops_others');
  });

  it('says the outcome a step reports and lists how each of its outputs ended, each word in its colour', async () => {
    const { user } = openEditor();

    const run = await openStep(user, 'run');
    const ended = within(run).getByLabelText('Words of ended');
    expect(ended).toHaveTextContent(
      'finishedtime_limitmemory_limitoutput_limitcrashed',
    );
    expect(
      within(ended).getByText('crashed').closest('.mantine-Badge-root'),
    ).toHaveStyle({
      backgroundColor: uniconTokens.status.red.dark[0],
    });
  });

  it('greys out a wire whose type the port does not take, saying why, in the port’s menu', async () => {
    const { user } = openEditor();

    await user.click(await portButton(user, 'run', 'cpu_time_limit'));
    const menu = await openMenu('The port cpu_time_limit of run');
    const file = within(menu).getByRole('menuitem', { name: /^input from the inputs/ });
    expect(file).toBeDisabled();
    expect(file).toHaveTextContent('This takes a number, not a file.');
    expect(
      within(menu).getByRole('menuitem', { name: /^submission from the inputs/ }),
    ).toBeDisabled();
  });

  it('wires a port from its menu, replacing its wire, and saves it as values', async () => {
    const { user } = openEditor();

    await user.click(await portButton(user, 'run', 'cpu_time_limit'));
    const menu = await openMenu('The port cpu_time_limit of run');
    await user.click(
      within(menu).getByRole('menuitem', { name: /^memory_limit from the inputs/ }),
    );

    const saved = await savedValues(user);
    expect(withOf(saved, 'run').cpu_time_limit).toBe('${{ inputs.memory_limit }}');
    expect(saved).toEqual({
      ...valuesOf(CLASSIC),
      steps: [
        {
          ...(valuesOf(CLASSIC).steps as Values[])[0],
          with: {
            ...withOf(valuesOf(CLASSIC), 'run'),
            cpu_time_limit: '${{ inputs.memory_limit }}',
          },
        },
        (valuesOf(CLASSIC).steps as Values[])[1],
      ],
    });
  });

  it('wires a second item into a port that takes many, saved as a list, and removes one leaving a list of the other', async () => {
    const { user } = openEditor();

    await user.click(await portButton(user, 'run', 'program'));
    await user.click(
      within(await openMenu('The port program of run')).getByRole('menuitem', {
        name: /^checker from the inputs/,
      }),
    );
    expect(withOf(await savedValues(user), 'run').program).toEqual([
      '${{ inputs.submission }}',
      '${{ inputs.checker }}',
    ]);

    await user.click(await portButton(user, 'run', 'program'));
    await user.click(
      within(await openMenu('The port program of run')).getByRole('menuitem', {
        name: 'Remove the wire from submission from the inputs',
      }),
    );
    expect(withOf(await savedValues(user), 'run').program).toEqual([
      '${{ inputs.checker }}',
    ]);
  });

  it('writes what the workflow does into its file as the field is left, and undo takes it back', async () => {
    const { user } = openEditor();

    const field = await screen.findByRole('textbox', { name: 'Description' });
    await user.type(field, 'Judges one run by its answer.');
    await user.tab();

    const saved = await savedValues(user);
    expect(saved).toEqual({
      description: 'Judges one run by its answer.',
      ...valuesOf(CLASSIC),
    });
    expect(Object.keys(saved)[0]).toBe('description');
    await user.click(toolButton('Undo'));
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('');
  });

  it("writes the packages of the workflow's own programs as a field is left, and removing the language takes them out", async () => {
    const { user } = openEditor();

    const own = await screen.findByRole('region', { name: 'Toolchains' });
    await user.click(within(own).getByRole('button', { name: 'Add a language' }));
    await user.type(within(own).getByRole('textbox', { name: 'Language' }), 'python');
    await user.type(within(own).getByRole('textbox', { name: /^Packages/ }), 'six');
    await user.tab();

    const saved = await savedValues(user);
    expect(saved.environment).toEqual({ python: { packages: ['six'] } });
    expect(Object.keys(saved)[0]).toBe('environment');

    await user.click(within(own).getByRole('button', { name: 'Remove python' }));
    expect(await savedValues(user)).toEqual(valuesOf(CLASSIC));
  });

  it('undoes and redoes from the keyboard wherever the focus is, but in a field', async () => {
    const { user } = openEditor();
    const panel = await openStep(user, 'check');
    await user.click(
      within(panel).getByRole('button', { name: 'Remove the step check' }),
    );
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    expect(document.body).toHaveFocus();
    await user.keyboard('{Control>}z{/Control}');
    expect(await stepBox('check')).toBeInTheDocument();
    await user.keyboard('{Control>}{Shift>}z{/Shift}{/Control}');
    await waitFor(() => expect(toolButton('Undo')).toBeEnabled());

    await user.click(screen.getByRole('textbox', { name: 'Description' }));
    await user.keyboard('{Control>}z{/Control}');
    expect(toolButton('Undo')).toBeEnabled();
  });

  it('removes a step and undo brings it back with its wires', async () => {
    const { user } = openEditor();

    const panel = await openStep(user, 'check');
    await user.click(
      within(panel).getByRole('button', { name: 'Remove the step check' }),
    );
    expect(
      screen.queryByLabelText('Step check', { selector: '[role="group"]' }),
    ).toBeNull();
    expect(noDrawer()).toBe(true);
    await user.click(toolButton('Undo'));

    expect(await stepBox('check')).toBeInTheDocument();
    expect(barButton('Save')).toBeDisabled();
    await user.click(toolButton('Redo'));
    expect((await savedValues(user)).steps).toEqual([
      { ...(valuesOf(CLASSIC).steps as Values[])[0] },
    ]);
  });

  it('draws a box closed, saying what it needs and gives, and opens it when it is selected', async () => {
    const { user } = openEditor();

    const run = await stepBox('run');
    expect(run).not.toHaveAttribute('data-open');
    expect(run).toHaveTextContent(
      'needs program, language, data, cpu_time_limit, memory_limit · gives output, time_ms, wall_time_ms, memory_kb, values_error, ended, log',
    );
    expect(within(run).queryByRole('button', { name: /^The port / })).toBeNull();

    await openStep(user, 'run');
    const open = await stepBox('run');
    expect(open).toHaveAttribute('data-open');
    expect(open).not.toHaveTextContent('needs program');
    expect(
      within(open).getByRole('button', { name: 'The port data of run' }),
    ).toBeVisible();
    expect(
      within(open).queryByRole('button', { name: 'The port manifest of run' }),
    ).toBeNull();
    expect(await stepBox('check')).not.toHaveAttribute('data-open');

    await user.click(within(drawer('Step run')).getByRole('button', { name: 'Close' }));
    expect(await stepBox('run')).not.toHaveAttribute('data-open');
  });

  it('keeps the problems and their marks in place while the next change is checked', async () => {
    const broken = CLASSIC.replace(
      'output: ${{ steps.run.output }}',
      'output: ${{ steps.runner.output }}',
    );
    const { user } = openEditor({
      draft: broken,
      problems: () => [
        {
          path: ['steps', 1, 'with', 'data', 'output'],
          message: 'There is no step called runner before this one.',
        },
      ],
    });

    const banner = await findPart('section', 'Problems');
    await within(banner).findByText(/One problem to fix/);
    // The next check does not answer while the test looks.
    server.use(
      ...partTransport(`${WORKFLOW_API}/part-uploads`),
      http.post('/api/v1/workflows/check', () => delay('infinite')),
    );
    await user.click(await outputButton(user, 'run', 'time_ms'));
    await user.click(
      within(await openMenu('The output time_ms of run')).getByRole('menuitem', {
        name: 'Name it as an output',
      }),
    );

    expect(
      await within(part('section', 'Problems')).findByText(
        'Checking the latest change…',
      ),
    ).toBeInTheDocument();
    expect(part('section', 'Problems')).toHaveTextContent(/One problem to fix/);
    expect(
      within(await stepBox('check')).getByRole('note', {
        name: 'There is no step called runner before this one.',
      }),
    ).toBeInTheDocument();
  });

  it('says each problem beside its mark and in the banner, which opens its box', async () => {
    const broken = CLASSIC.replace(
      'output: ${{ steps.run.output }}',
      'output: ${{ steps.runner.output }}',
    );
    const { user } = openEditor({
      draft: broken,
      problems: (values) =>
        (withOf(values, 'check').data as Values).output === '${{ steps.runner.output }}'
          ? [
              {
                path: ['steps', 1, 'with', 'data', 'output'],
                message: 'There is no step called runner before this one.',
              },
              { path: ['outputs'], message: 'A workflow names at least one output.' },
            ]
          : [],
    });

    const step = await stepBox('check');
    expect(
      await within(step).findByRole('note', {
        name: 'There is no step called runner before this one.',
      }),
    ).toBeInTheDocument();
    // The message stands beside its mark, not only behind it.
    expect(
      within(step).getByText('There is no step called runner before this one.', {
        selector: 'span[aria-hidden]',
      }),
    ).toBeVisible();
    const banner = screen.getByLabelText('Problems', { selector: 'section' });
    expect(banner).toHaveTextContent(
      '2 problems to fix before publishing a version. You can still save the draft with them.',
    );
    expect(banner).toHaveTextContent('Outputs: A workflow names at least one output.');
    await user.click(within(banner).getByRole('button', { name: 'Step check, data' }));
    expect(drawer('Step check')).toHaveTextContent(
      'There is no step called runner before this one.',
    );
  });

  it('warns of a likely mistake in a draft that can be published, and opens its step', async () => {
    const message = "check is given answer, so a contestant's program can copy it.";
    const { user } = openEditor({
      warnings: [{ path: ['steps', 1, 'with', 'data'], message, step: null }],
    });

    await stepBox('check');
    const banner = await screen.findByLabelText('Problems', { selector: 'section' });
    expect(banner).toHaveTextContent(
      `This draft can be published as a version. First check this:Step check, data: ${message}`,
    );
    await user.click(within(banner).getByRole('button', { name: 'Step check, data' }));
    expect(drawer('Step check')).toBeInTheDocument();
  });

  it('adds a step from the tray and opens its drawer', async () => {
    const { user } = openEditor();

    await stepBox('run');
    // Each primitive once, by its title, what it does and its reference.
    const primitives = part('section', 'Primitives');
    expect(within(primitives).getAllByRole('button')).toHaveLength(1);
    const exec = trayButton('Primitives', 'Run programs');
    expect(exec).toHaveTextContent('unicon/exec');
    await user.click(exec);

    expect(await stepBox('exec')).toHaveAttribute('data-open', 'true');
    expect(drawer('Step exec')).toBeInTheDocument();
    expect((await savedValues(user)).steps).toContainEqual({
      id: 'exec',
      use: 'unicon/exec',
      with: {},
    });
  });

  it('adds a run workflow from the tray, found by its name, and never this one', async () => {
    const item = (owner: string, name: string, versions: string[]) =>
      workflowItem({
        owner,
        name,
        versions,
        editable: owner === 'kenny',
        yanked:
          name === 'inner'
            ? { v1: { reason: 'Use v2', by: 7, at: '2026-11-01T00:00:00Z' } }
            : {},
      });
    const { user } = openEditor({
      handlers: [
        http.get('/api/v1/workflows', () =>
          HttpResponse.json([
            item('kenny', 'tuned', ['v1']),
            item('kenny', 'inner', ['v1', 'v2']),
            item('alice', 'other', ['v1']),
          ]),
        ),
        http.get('/api/v1/workflows/:owner/:name/versions/:version/box', () =>
          HttpResponse.json(
            workflowBox({
              inputs: [filePort('source')],
              outputs: [filePort('program')],
            }),
          ),
        ),
      ],
    });

    const workflows = await findPart('section', 'Workflows');
    const inner = await within(workflows).findByRole('button', {
      name: 'kenny/inner@v2',
    });
    expect(inner).toHaveTextContent('needs source · gives program');
    expect(inner).toHaveTextContent('v2');
    expect(within(workflows).getAllByRole('button')).toHaveLength(3);
    expect(
      within(workflows).queryByRole('button', { name: 'kenny/inner@v1' }),
    ).toBeNull();
    expect(
      within(workflows).queryByRole('button', { name: /kenny\/tuned/ }),
    ).toBeNull();
    server.use(
      ...partTransport(`${WORKFLOW_API}/part-uploads`),
      http.get('/api/v1/workflow-search', ({ request }) => {
        const q = new URL(request.url).searchParams.get('q') ?? '';
        return HttpResponse.json({
          items: q.includes('zzz') ? [] : [item('alice', 'other', ['v1'])],
          next: null,
        });
      }),
    );
    await user.click(
      within(workflows).getByRole('button', { name: 'Find a workflow' }),
    );
    const search = await screen.findByRole('dialog', { name: 'Find a workflow' });
    await user.type(
      within(search).getByRole('textbox', { name: 'Search workflows' }),
      'alicezzz',
    );
    await within(search).findByText('No workflows match.');
    await user.clear(within(search).getByRole('textbox', { name: 'Search workflows' }));
    await user.type(
      within(search).getByRole('textbox', { name: 'Search workflows' }),
      'alice',
    );
    await user.click(
      await within(search).findByRole('button', { name: 'Choose alice/other' }),
    );

    expect(await stepBox('other')).toHaveAttribute('data-open', 'true');
    expect(drawer('Step other')).toBeInTheDocument();
    expect((await savedValues(user)).steps).toContainEqual({
      id: 'other',
      use: 'alice/other@v1',
      with: {},
    });
  });

  it('offers each workflow’s latest version alone in the tray, reading one box for each', async () => {
    const boxes: string[] = [];
    openEditor({
      handlers: [
        http.get('/api/v1/workflows', () =>
          HttpResponse.json([
            workflowItem({
              owner: 'kenny',
              name: 'inner',
              versions: ['v1', 'v2', 'v3'],
            }),
            workflowItem({
              owner: 'alice',
              name: 'other',
              versions: ['v1', 'v2'],
              yanked: { v2: { reason: 'Use v1', by: 7, at: '2026-11-01T00:00:00Z' } },
            }),
          ]),
        ),
        http.get(
          '/api/v1/workflows/:owner/:name/versions/:version/box',
          ({ params }) => {
            boxes.push(
              `${String(params.owner)}/${String(params.name)}@${String(params.version)}`,
            );
            return HttpResponse.json(
              workflowBox({
                inputs: [filePort('source')],
                outputs: [filePort('program')],
              }),
            );
          },
        ),
      ],
    });

    const workflows = await findPart('section', 'Workflows');
    await within(workflows).findByRole('button', { name: 'kenny/inner@v3' });
    await within(workflows).findByRole('button', { name: 'alice/other@v1' });
    expect(
      within(workflows).queryByRole('button', { name: 'kenny/inner@v2' }),
    ).toBeNull();
    expect([...new Set(boxes)].sort()).toEqual(['alice/other@v1', 'kenny/inner@v3']);
  });

  it('says while the tray’s workflows are read, and when they cannot be', async () => {
    let answer = () => undefined as void;
    const answered = new Promise<void>((resolve) => {
      answer = resolve;
    });
    openEditor({
      handlers: [
        http.get('/api/v1/workflows/:owner/:name/versions/:version/box', async () => {
          await answered;
          return HttpResponse.json(workflowBox());
        }),
      ],
    });

    const workflows = await findPart('section', 'Workflows');
    expect(
      await within(workflows).findByText('Finding workflows…'),
    ).toBeInTheDocument();
    answer();
    expect(
      await within(workflows).findByRole('button', { name: 'unicon/classic@v6' }),
    ).toBeInTheDocument();
    expect(workflows).not.toHaveTextContent('Finding workflows…');
  });

  it('says when the tray’s workflows cannot be read', async () => {
    openEditor({
      handlers: [
        http.get('/api/v1/workflows', () => HttpResponse.json({}, { status: 500 })),
      ],
    });

    const workflows = await findPart('section', 'Workflows');
    expect(
      await within(workflows).findByText('The workflows could not be read.'),
    ).toBeInTheDocument();
  });

  it('adds an input of each type from the tray, named after its type', async () => {
    const { user } = openEditor();

    await stepBox('run');
    await user.click(trayButton('Inputs', 'Number'));
    expect(await findPart('[role="group"]', 'Input number')).toHaveAttribute(
      'data-open',
      'true',
    );
    expect(
      within(drawer('Inputs')).getByLabelText('The input number', { selector: 'li' }),
    ).toBeInTheDocument();
    for (const type of ['Text', 'Boolean', 'Selection', 'File', 'Folder'])
      await user.click(trayButton('Inputs', type));
    // A second of a type is numbered, with an underscore, as the server names.
    await user.click(trayButton('Inputs', 'Number'));

    expect((await savedValues(user)).inputs).toMatchObject({
      number: 'number',
      text: 'text',
      switch: 'boolean',
      choice: { type: 'enum', options: ['a', 'b'] },
      file: 'file',
      folder: 'folder',
      number_2: 'number',
    });
  });

  it('keeps an input’s drawer on it when it is renamed', async () => {
    const { user } = openEditor();

    await openInput(user, 'time_limit');
    const row = within(drawer('Inputs')).getByLabelText('The input time_limit', {
      selector: 'li',
    });
    const name = within(row).getByRole('textbox', { name: 'Key' });
    await user.clear(name);
    await user.type(name, 'seconds{Enter}');

    expect(
      await within(drawer('Inputs')).findByLabelText('The input seconds', {
        selector: 'li',
      }),
    ).toBeInTheDocument();
    expect(part('[role="group"]', 'Input seconds')).toHaveAttribute(
      'data-open',
      'true',
    );
    expect(withOf(await savedValues(user), 'run').cpu_time_limit).toBe(
      '${{ inputs.seconds }}',
    );
  });

  it('closes an input’s drawer when the input is removed', async () => {
    const { user } = openEditor();

    await openInput(user, 'answer');
    await user.click(
      within(drawer('Inputs')).getByRole('button', { name: 'Remove the input answer' }),
    );

    await waitFor(() =>
      expect(screen.queryByRole('complementary', { name: 'Inputs' })).toBeNull(),
    );
    expect(screen.queryByRole('group', { name: 'Input answer' })).toBeNull();
    const saved = await savedValues(user);
    expect(saved.inputs).not.toHaveProperty('answer');
    expect(withOf(saved, 'check')).not.toHaveProperty('expected');
  });

  it('refuses an input named as an output, as the server would', async () => {
    const { user } = openEditor();

    await openInput(user, 'answer');
    const row = within(drawer('Inputs')).getByLabelText('The input answer', {
      selector: 'li',
    });
    const name = within(row).getByRole('textbox', { name: 'Key' });
    await user.clear(name);
    await user.type(name, 'log{Enter}');

    expect(
      await within(row).findByText(
        'Another one already has that name. Choose another.',
      ),
    ).toBeInTheDocument();
    expect(barButton('Save')).toBeDisabled();
  });

  it.each(['time limit', 'time.limit', 'Time'])(
    'refuses the input name “%s”, so its wires still read it',
    async (typed) => {
      const { user } = openEditor();

      await openInput(user, 'time_limit');
      const row = within(drawer('Inputs')).getByLabelText('The input time_limit', {
        selector: 'li',
      });
      const name = within(row).getByRole('textbox', { name: 'Key' });
      await user.clear(name);
      await user.type(name, `${typed}{Enter}`);

      expect(await within(row).findByText(/lower case letters, digits/)).toBeVisible();
      expect(name).toHaveValue(typed);
      expect(barButton('Save')).toBeDisabled();
    },
  );

  it('refuses a step or an output a name the server does not take', async () => {
    const { user } = openEditor();

    const name = within(await openStep(user, 'run')).getByRole('textbox', {
      name: 'Key',
    });
    await user.clear(name);
    await user.type(name, 'run.1{Enter}');
    expect(
      await within(stepPanel('run')).findByText(/lower case letters, digits/),
    ).toBeVisible();
    await user.clear(name);
    await user.type(name, 'run-1{Enter}');
    expect(stepPanel('run-1')).toBeInTheDocument();

    await openOutputs(user);
    const key = nth(
      within(drawer('Outputs')).getAllByRole('textbox', { name: 'Key' }),
      0,
    );
    await user.clear(key);
    await user.type(key, 'run-time{Enter}');
    expect(
      await within(drawer('Outputs')).findByText(/lower case letters, digits/),
    ).toBeVisible();
  });

  it('declares an output in place', async () => {
    const { user } = openEditor();

    await user.click(await outputButton(user, 'run', 'time_ms'));
    await user.click(
      within(await openMenu('The output time_ms of run')).getByRole('menuitem', {
        name: 'Name it as an output',
      }),
    );

    expect((await savedValues(user)).outputs).toMatchObject({
      time_ms_2: '${{ steps.run.time_ms }}',
    });
  });

  it('names an input for the task’s form: its title, unit and help', async () => {
    const { user } = openEditor();

    await openInput(user, 'memory_limit');
    const row = within(drawer('Inputs')).getByLabelText('The input memory_limit', {
      selector: 'li',
    });
    await user.type(
      within(row).getByRole('textbox', { name: 'Display name (optional)' }),
      'Memory limit{Enter}',
    );
    await user.type(within(row).getByRole('textbox', { name: 'Unit' }), 'MB{Enter}');
    await user.type(
      within(row).getByRole('textbox', { name: 'Description (optional)' }),
      'The memory the program may use.{Enter}',
    );

    expect((await savedValues(user)).inputs).toMatchObject({
      memory_limit: {
        type: 'number',
        title: 'Memory limit',
        unit: 'MB',
        help: 'The memory the program may use.',
      },
    });
  });

  it('offers a unit only for a number, and drops it when the type changes away', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace(
        '  memory_limit: number\n',
        '  memory_limit: number\n  episodes: {type: number, unit: runs}\n',
      ),
    });

    const row = (id: string) =>
      within(drawer('Inputs')).getByLabelText(`The input ${id}`, { selector: 'li' });
    await openInput(user, 'submission');
    expect(
      within(row('submission')).queryByRole('textbox', { name: 'Unit' }),
    ).toBeNull();
    await openInput(user, 'language');
    expect(within(row('language')).queryByRole('textbox', { name: 'Unit' })).toBeNull();
    await openInput(user, 'episodes');
    expect(within(row('episodes')).getByRole('textbox', { name: 'Unit' })).toHaveValue(
      'runs',
    );

    await user.selectOptions(
      within(row('episodes')).getByRole('combobox', { name: 'Type' }),
      'file',
    );
    await waitFor(() =>
      expect(
        within(row('episodes')).queryByRole('textbox', { name: 'Unit' }),
      ).toBeNull(),
    );
    expect((await savedValues(user)).inputs).toMatchObject({ episodes: 'file' });
  });

  it('shows a unit a file left on another type, to clear it', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace(
        '  memory_limit: number\n',
        '  memory_limit: number\n  data: {type: file, unit: MB}\n',
      ),
    });

    await openInput(user, 'data');
    const row = within(drawer('Inputs')).getByLabelText('The input data', {
      selector: 'li',
    });
    const unit = within(row).getByRole('textbox', { name: 'Unit' });
    expect(unit).toHaveAccessibleDescription(
      'Only a number takes a unit, so clear this one.',
    );
    await user.clear(unit);
    await user.type(unit, '{Enter}');
    expect((await savedValues(user)).inputs).toMatchObject({ data: 'file' });
  });

  it('wires a port given a whole reference in its field, and shows what the check says of it', async () => {
    const { user } = openEditor({
      problems: (values) =>
        withOf(values, 'run').entry === '${{ inputs.submission }}'
          ? [
              {
                path: ['steps', 0, 'with', 'entry'],
                message: 'This takes text, not a file.',
              },
            ]
          : withOf(values, 'run').entry === 'main ${{ inputs }}'
            ? [
                {
                  path: ['steps', 0, 'with', 'entry'],
                  message: 'Unicon cannot read ${{ inputs }}.',
                },
              ]
            : [],
    });

    const panel = await openStep(user, 'run');
    await user.selectOptions(
      within(panel).getByRole('combobox', { name: 'entry (optional)' }),
      'A fixed value',
    );
    const entry = within(panel).getByRole('textbox', { name: 'Value of entry' });
    await user.click(entry);
    await user.paste('${{ inputs.submission }}');
    await user.keyboard('{Enter}');

    // Written as given; the server's sentence comes with the check after.
    expect(
      await within(stepPanel('run')).findByText('This takes text, not a file.'),
    ).toBeInTheDocument();
    expect(withOf(await savedValues(user), 'run').entry).toBe(
      '${{ inputs.submission }}',
    );
    await user.selectOptions(
      within(stepPanel('run')).getByRole('combobox', { name: 'entry (optional)' }),
      'A fixed value',
    );
    const again = within(stepPanel('run')).getByRole('textbox', {
      name: 'Value of entry',
    });
    await user.click(again);
    await user.paste('main ${{ inputs }}');
    await user.keyboard('{Enter}');
    expect(
      await within(stepPanel('run')).findByText('Unicon cannot read ${{ inputs }}.'),
    ).toBeInTheDocument();
    const last = within(stepPanel('run')).getByRole('textbox', {
      name: 'Value of entry',
    });
    await user.clear(last);
    await user.paste('${{ inputs.language }}');
    await user.keyboard('{Enter}');
    expect(withOf(await savedValues(user), 'run').entry).toBe('${{ inputs.language }}');
  });

  it('keeps a whole reference typed in a field that would make a loop out of the file', async () => {
    const { user } = openEditor();

    const panel = await openStep(user, 'run');
    await user.selectOptions(
      within(panel).getByRole('combobox', { name: 'entry (optional)' }),
      'A fixed value',
    );
    const entry = within(panel).getByRole('textbox', { name: 'Value of entry' });
    await user.click(entry);
    await user.paste('${{ steps.check.outcome }}');
    await user.keyboard('{Enter}');

    expect(
      await within(stepPanel('run')).findByText(
        'That would make a loop: check already reads this step.',
      ),
    ).toBeInTheDocument();
    expect(barButton('Save')).toBeDisabled();
  });

  it('names a reported value for the pages that show it: its title, and a number’s unit', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace(
        'time_ms: {from: "${{ steps.run.time_ms }}", unit: ms}',
        'time_ms: ${{ steps.run.time_ms }}',
      ),
    });

    await openOutputs(user);
    const row = (name: string) =>
      within(drawer('Outputs')).getByLabelText(`The output ${name}`, {
        selector: 'li',
      });
    expect(within(row('log')).queryByRole('textbox', { name: 'Unit' })).toBeNull();
    await user.type(
      within(row('time_ms')).getByRole('textbox', { name: 'Display name (optional)' }),
      'Run time{Enter}',
    );
    await user.type(
      within(row('time_ms')).getByRole('textbox', { name: 'Unit' }),
      'ms{Enter}',
    );
    await user.type(
      within(row('log')).getByRole('textbox', { name: 'Display name (optional)' }),
      'Compile log{Enter}',
    );

    expect((await savedValues(user)).outputs).toMatchObject({
      time_ms: { from: '${{ steps.run.time_ms }}', title: 'Run time', unit: 'ms' },
      log: { from: '${{ steps.run.log }}', title: 'Compile log' },
    });
    // The outputs' box writes each out on its row: its title, type, unit and source.
    const outputs = part('[role="group"]', 'Outputs');
    expect(within(outputs).getByText('Run time')).toBeInTheDocument();
    expect(
      within(outputs).getByText('number · ms · time_ms from run'),
    ).toBeInTheDocument();

    const title = within(row('log')).getByRole('textbox', {
      name: 'Display name (optional)',
    });
    await user.clear(title);
    await user.type(title, '{Enter}');
    expect((await savedValues(user)).outputs).toMatchObject({
      log: '${{ steps.run.log }}',
    });
  });

  it('drops a reported value’s unit when it comes to read text, and shows one a file left on text, to clear it', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace(
        '  log: ${{ steps.run.log }}\n',
        '  log: {from: "${{ steps.run.log }}", title: Compile log, unit: lines}\n  total_ms: {from: "${{ steps.run.time_ms }}", title: Run time, unit: ms}\n',
      ),
    });

    await openOutputs(user);
    const row = (name: string) =>
      within(drawer('Outputs')).getByLabelText(`The output ${name}`, {
        selector: 'li',
      });
    const stray = within(row('log')).getByRole('textbox', { name: 'Unit' });
    expect(stray).toHaveValue('lines');
    expect(stray).toHaveAccessibleDescription(
      'Only a number takes a unit, so clear this one.',
    );
    await user.clear(stray);
    await user.type(stray, '{Enter}');
    expect((await savedValues(user)).outputs).toMatchObject({
      log: { from: '${{ steps.run.log }}', title: 'Compile log' },
    });

    expect(within(row('total_ms')).getByRole('textbox', { name: 'Unit' })).toHaveValue(
      'ms',
    );
    await user.selectOptions(
      within(row('total_ms')).getByRole('combobox', { name: 'From' }),
      'run.log',
    );
    await waitFor(() =>
      expect(
        within(row('total_ms')).queryByRole('textbox', { name: 'Unit' }),
      ).toBeNull(),
    );
    expect((await savedValues(user)).outputs).toMatchObject({
      total_ms: { from: '${{ steps.run.log }}', title: 'Run time' },
    });
  });

  it('keeps a reported value’s title, and its unit while it reads a number, when it is wired to read another output', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace(
        '  log: ${{ steps.run.log }}\n',
        '  log: ${{ steps.run.log }}\n  peak: {from: "${{ steps.run.time_ms }}", title: Peak, unit: ms}\n',
      ),
    });
    const readFrom = async (output: string) => {
      await user.click(await entryButton(user, 'peak'));
      await user.click(
        within(await openMenu('The output peak')).getByRole('menuitem', {
          name: output,
        }),
      );
    };

    await readFrom('memory_kb from run');
    expect((await savedValues(user)).outputs).toMatchObject({
      peak: { from: '${{ steps.run.memory_kb }}', title: 'Peak', unit: 'ms' },
    });
    await readFrom('log from run');
    expect((await savedValues(user)).outputs).toMatchObject({
      peak: { from: '${{ steps.run.log }}', title: 'Peak' },
    });
  });

  it('keeps a step’s drawer open when the step is renamed', async () => {
    const two = [
      'steps:',
      '  - {id: first, use: unicon/exec}',
      '  - {id: second, use: unicon/exec}',
      '',
    ].join('\n');
    const { user } = openEditor({ draft: two });

    const panel = await openStep(user, 'first');
    const name = within(panel).getByRole('textbox', { name: 'Key' });
    await user.clear(name);
    await user.type(name, 'opened{Enter}');

    expect(stepPanel('opened')).toBeInTheDocument();
    expect((await savedValues(user)).steps).toMatchObject([
      { id: 'opened' },
      { id: 'second' },
    ]);
  });

  it('takes the next click after a step or an input is renamed', async () => {
    const { user } = openEditor();

    const step = within(await openStep(user, 'run')).getByRole('textbox', {
      name: 'Key',
    });
    await user.type(step, 's');
    await user.click(
      within(stepPanel('run')).getByRole('button', { name: 'Remove the step run' }),
    );
    await waitFor(() => expect(noDrawer()).toBe(true));

    await openInput(user, 'time_limit');
    const row = within(drawer('Inputs'));
    await user.type(row.getByRole('textbox', { name: 'Key' }), 's');
    await user.click(row.getByRole('textbox', { name: 'Display name (optional)' }));
    await user.keyboard('Seconds');
    expect(row.getByRole('textbox', { name: 'Display name (optional)' })).toHaveValue(
      'Seconds',
    );
    expect(row.getByRole('textbox', { name: 'Key' })).toHaveValue('time_limits');
  });

  it('says the check did not run rather than that it passed', async () => {
    openEditor({
      handlers: [
        http.post('/api/v1/workflows/check', () => problem(503, 'forgejo_unavailable')),
      ],
    });

    expect(await screen.findByText(/The check did not run/)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing to fix/)).not.toBeInTheDocument();
  });

  it('changes a declaration and shows what the check says of the wire it breaks', async () => {
    const { user } = openEditor({
      problems: (values) =>
        (values.inputs as Values).time_limit === 'text'
          ? [
              {
                path: ['steps', 0, 'with', 'cpu_time_limit'],
                message: 'This takes a number, not text.',
              },
            ]
          : [],
    });

    await openInput(user, 'time_limit');
    const row = within(drawer('Inputs')).getByLabelText('The input time_limit', {
      selector: 'li',
    });
    await user.selectOptions(
      within(row).getByRole('combobox', { name: 'Type' }),
      'text',
    );

    expect(
      await within(part('section', 'Problems')).findByText(
        /This takes a number, not text\./,
      ),
    ).toBeInTheDocument();
    expect((await savedValues(user)).inputs).toMatchObject({ time_limit: 'text' });
  });

  it('shows a wire the layout cannot draw on its port', async () => {
    const backwards = CLASSIC.replace(
      'language: ${{ inputs.language }}',
      [
        'language: ${{ inputs.language }}',
        '      entry: ${{ steps.check.outcome }}',
      ].join('\n'),
    );
    const { user } = openEditor({ draft: backwards });

    await openStep(user, 'run');
    const step = await stepBox('run');
    expect(within(step).getByText(/outcome from check, not drawn/)).toBeInTheDocument();
  });

  it('asks before leaving a draft with changes not saved', async () => {
    const { user, router } = openEditor();

    const panel = await openStep(user, 'check');
    await user.click(
      within(panel).getByRole('button', { name: 'Remove the step check' }),
    );
    await user.click(screen.getByRole('link', { name: 'All workflows' }));
    const asking = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    await user.click(within(asking).getByRole('button', { name: 'Stay' }));
    expect(router.state.location.pathname).toBe(EDITOR_PAGE);

    await user.click(screen.getByRole('link', { name: 'All workflows' }));
    await user.click(
      await screen.findByRole('button', { name: 'Leave without saving' }),
    );
    await waitFor(() => expect(router.state.location.pathname).toBe('/workflows'));
  });

  it('asks before leaving a description or a key still being typed', async () => {
    const { user, router } = openEditor();
    await user.type(await screen.findByRole('textbox', { name: 'Description' }), 'J');
    await expectAskedToLeave(router, 'Your changes to the draft');
    await user.keyboard('{Backspace}');
    await openInput(user, 'time_limit');
    await user.type(
      within(drawer('Inputs')).getByRole('textbox', { name: 'Key' }),
      'x',
    );
    await expectAskedToLeave(router, 'Your changes to the draft');
  });

  it('counts a second toolchain for one language as not saved', async () => {
    const { user } = openEditor();
    const own = await screen.findByRole('region', { name: 'Toolchains' });
    for (const at of [0, 1]) {
      await user.click(within(own).getByRole('button', { name: 'Add a language' }));
      await user.type(
        nth(within(own).getAllByRole('textbox', { name: 'Language' }), at),
        'python',
      );
      await user.tab();
    }
    await savedValues(user);
    expect(
      within(own).getByText('Two toolchains are for “python”. Keep one.'),
    ).toBeVisible();
    expect(screen.queryByText('All changes saved.')).toBeNull();
    expect(screen.getByText(/Not saved yet/)).toBeVisible();
  });

  it('reads the draft again each time the editor opens', async () => {
    let reads = 0;
    const { user, router } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/draft`, () => {
          reads += 1;
        }),
      ],
    });
    await waitFor(() => barButton('Save'));
    expect(reads).toBe(1);
    await user.click(screen.getByRole('link', { name: 'All workflows' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/workflows'));

    await act(() => router.navigate(EDITOR_PAGE));
    await waitFor(() => barButton('Save'));
    expect(reads).toBe(2);
  });

  it('opens a box two levels in, and a problem opens the step inside', async () => {
    const draft = ['steps:', '  - {id: build, use: kenny/inner@v1}', ''].join('\n');
    const inner = ['steps:', '  - {id: compile, use: kenny/deep@v1}', ''].join('\n');
    const deep = ['steps:', '  - {id: link, use: unicon/exec}', ''].join('\n');
    const { user } = openEditor({
      draft,
      problems: () => [
        {
          path: ['steps', 0],
          message: 'The link failed.',
          step: 'build/compile/link',
        },
      ],
      handlers: [
        http.get('/api/v1/workflows', () =>
          HttpResponse.json([
            workflowItem({ name: 'inner' }),
            workflowItem({ name: 'deep' }),
          ]),
        ),
        http.get('/api/v1/workflows/:owner/:name/versions/:version/box', ({ params }) =>
          HttpResponse.json(
            workflowBox({
              inputs: [filePort('source')],
              outputs: [filePort('program')],
              newer_version: params.name === 'inner' ? 'v2' : null,
            }),
          ),
        ),
        http.get('/api/v1/workflows/:owner/:name/versions/:version', ({ params }) =>
          HttpResponse.json(versionOf(params.name === 'inner' ? inner : deep)),
        ),
      ],
    });

    const build = await stepBox('build');
    // Its problem stands on the line under its head, before that v2 is out.
    expect(
      await within(build).findByRole('note', { name: 'The link failed.' }),
    ).toBeInTheDocument();
    const banner = await screen.findByLabelText('Problems', { selector: 'section' });
    await user.click(within(banner).getByRole('button', { name: 'Step build' }));

    expect(await screen.findByRole('group', { name: 'Step link' })).toBeInTheDocument();
    const crumbs = screen.getByRole('navigation', { name: 'Inside the workflow' });
    expect(within(crumbs).getByRole('button', { name: 'build' })).toBeInTheDocument();
    expect(within(crumbs).getByText('compile')).toHaveAttribute('aria-current', 'page');
    await user.click(within(crumbs).getByRole('button', { name: 'tuned' }));

    expect(await stepBox('build')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Open build' }));
    expect(
      await screen.findByRole('group', { name: 'Step compile' }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Open compile' }));
    expect(await screen.findByRole('group', { name: 'Step link' })).toBeInTheDocument();
    // Deeper than the draft, Details shows the step it opened from, read only.
    await user.click(screen.getByRole('button', { name: 'Details' }));
    const details = await screen.findByRole('complementary', { name: 'Step compile' });
    expect(within(details).getByText(/^Read only\./)).toBeInTheDocument();
    expect(within(details).queryByRole('textbox')).toBeNull();
    await user.click(
      within(screen.getByRole('navigation', { name: 'Inside the workflow' })).getByRole(
        'button',
        { name: 'build' },
      ),
    );
    expect(
      await screen.findByRole('group', { name: 'Step compile' }),
    ).toBeInTheDocument();
    // Going back up closes Details, and it stays closed on the way back in.
    expect(screen.queryByRole('complementary', { name: 'Step compile' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Open compile' }));
    expect(await screen.findByRole('group', { name: 'Step link' })).toBeInTheDocument();
    expect(screen.queryByRole('complementary', { name: 'Step compile' })).toBeNull();
  });
});

function savedEntry(path: string, kind: 'file' | 'directory' = 'file'): TreeEntry {
  return treeEntry({
    path,
    kind,
    token: kind === 'file' ? 'file-token' : null,
    size: kind === 'file' ? 12 : null,
    version: 'files-v1',
  });
}

describe('the drawer', () => {
  it('wires a step’s port from its Select, which offers only what fits', async () => {
    const { user } = openEditor();

    const run = await openStep(user, 'run');
    const entry = within(run).getByRole('combobox', { name: 'entry (optional)' });
    const offered = within(entry)
      .getAllByRole('option')
      .map((option) => option.textContent);
    expect(offered).toContain('language from the inputs');
    // A file is refused by a text port, so it is not offered at all.
    expect(offered).not.toContain('input from the inputs');
    expect(offered).not.toContain('submission from the inputs');
    await user.selectOptions(entry, 'language from the inputs');
    expect(withOf(await savedValues(user), 'run').entry).toBe('${{ inputs.language }}');

    const limit = within(run).getByRole('combobox', { name: 'memory_limit' });
    expect(limit).toHaveDisplayValue('memory_limit from the inputs');
    await user.selectOptions(limit, 'Nothing yet');
    expect(
      within(run).queryByRole('textbox', { name: 'Value of memory_limit' }),
    ).toBeNull();
    expect(withOf(await savedValues(user), 'run')).not.toHaveProperty('memory_limit');
    // The step keeps its ports to wire again, though it now lacks one it needs.
    expect(
      within(stepPanel('run')).getByRole('combobox', { name: 'memory_limit' }),
    ).toHaveDisplayValue('Nothing yet');
  });

  it('shows a port’s value field once a fixed value is chosen, and clears the value on Nothing yet', async () => {
    const { user } = openEditor();

    const run = await openStep(user, 'run');
    const entry = within(run).getByRole('combobox', { name: 'entry (optional)' });
    expect(
      within(entry)
        .getAllByRole('option')
        .map((option) => option.textContent)
        .slice(0, 2),
    ).toEqual(['Nothing yet', 'A fixed value']);
    expect(within(run).queryByText('Its value, below')).toBeNull();
    await user.selectOptions(entry, 'A fixed value');
    await user.type(
      within(run).getByRole('textbox', { name: 'Value of entry' }),
      'main.c{Enter}',
    );
    expect(withOf(await savedValues(user), 'run').entry).toBe('main.c');
    expect(entry).toHaveDisplayValue('A fixed value');

    await user.selectOptions(entry, 'Nothing yet');
    expect(within(run).queryByRole('textbox', { name: 'Value of entry' })).toBeNull();
    expect(withOf(await savedValues(user), 'run')).not.toHaveProperty('entry');
  });

  it('offers no fixed value on a port that takes a file', async () => {
    const { user } = openEditor();

    const run = await openStep(user, 'run');
    const program = within(run).getByRole('combobox', {
      name: 'Add a source to program',
    });
    expect(
      within(program)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).not.toContain('A fixed value');
  });

  it('lists each wire into a port that takes many, adds one from its own choice and removes each', async () => {
    const { user } = openEditor();

    const run = await openStep(user, 'run');
    const listed = () =>
      within(within(run).getByRole('list', { name: 'The wires into program' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent);
    const add = within(run).getByRole('combobox', { name: 'Add a source to program' });
    expect(listed()).toEqual(['submission from the inputsRemove']);
    expect(
      within(add)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).not.toContain('submission from the inputs');

    await user.selectOptions(add, 'checker from the inputs');
    expect(listed()).toEqual([
      'submission from the inputsRemove',
      'checker from the inputsRemove',
    ]);
    expect(add).toHaveDisplayValue('Choose a source to add');
    expect(withOf(await savedValues(user), 'run').program).toEqual([
      '${{ inputs.submission }}',
      '${{ inputs.checker }}',
    ]);

    await user.click(
      within(run).getByRole('button', {
        name: 'Remove the wire from submission from the inputs',
      }),
    );
    expect(listed()).toEqual(['checker from the inputsRemove']);
    await user.click(
      within(run).getByRole('button', {
        name: 'Remove the wire from checker from the inputs',
      }),
    );
    expect(
      within(run).queryByRole('list', { name: 'The wires into program' }),
    ).toBeNull();
    expect(within(run).getByText(/is wired from nothing yet/)).toBeInTheDocument();
    expect(withOf(await savedValues(user), 'run')).not.toHaveProperty('program');
  });

  /**
   * The editor on a draft whose steps run kenny/inner@v1, of which v2 is
   * out. `listed` false fails the list of workflows, and `newer` false fails
   * v2's box.
   */
  const openInner = (
    steps: string[],
    { listed = true, newer = true }: { listed?: boolean; newer?: boolean } = {},
  ) => {
    const draft = ['inputs:', '  code: file', 'steps:', ...steps, ''].join('\n');
    const inner = ['steps:', '  - {id: compile, use: unicon/exec}', ''].join('\n');
    return openEditor({
      draft,
      handlers: [
        http.get('/api/v1/workflows', () =>
          listed
            ? HttpResponse.json([
                workflowItem({ name: 'inner', versions: ['v1', 'v2'] }),
              ])
            : problem(500, 'internal'),
        ),
        http.get(
          '/api/v1/workflows/:owner/:name/versions/:version/box',
          ({ params }) =>
            params.version === 'v2' && !newer
              ? problem(500, 'internal')
              : HttpResponse.json(
                  workflowBox({
                    inputs: [filePort('source')],
                    outputs: [filePort('program')],
                    newer_version: params.version === 'v1' ? 'v2' : null,
                  }),
                ),
        ),
        http.get('/api/v1/workflows/:owner/:name/versions/:version', () =>
          HttpResponse.json(versionOf(inner)),
        ),
      ],
    });
  };

  it('moves a workflow box to the newer version, wires its ports and zooms in', async () => {
    const { user } = openInner(['  - {id: build, use: kenny/inner@v1}']);

    const panel = await openStep(user, 'build');
    expect(
      await within(panel).findByText(
        'A workflow run as one step: it needs source · gives program.',
      ),
    ).toBeInTheDocument();
    await user.selectOptions(
      within(panel).getByRole('combobox', { name: 'source' }),
      'code from the inputs',
    );
    expect(withOf(await savedValues(user), 'build').source).toBe('${{ inputs.code }}');

    expect(within(stepPanel('build')).getByText('v2 is out.')).toBeInTheDocument();
    await user.click(
      within(stepPanel('build')).getByRole('button', { name: 'Move to it' }),
    );
    expect((await savedValues(user)).steps).toMatchObject([{ use: 'kenny/inner@v2' }]);
    await waitFor(() =>
      expect(within(stepPanel('build')).queryByText('v2 is out.')).toBeNull(),
    );

    await user.click(
      within(stepPanel('build')).getByRole('button', { name: 'Open build' }),
    );
    expect(
      await screen.findByRole('navigation', { name: 'Inside the workflow' }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('group', { name: 'Step compile' }),
    ).toBeInTheDocument();
  });

  it('moves to the newer version when the list of workflows fails', async () => {
    const { user } = openInner(['  - {id: build, use: kenny/inner@v1}'], {
      listed: false,
    });

    await openStep(user, 'build');
    await user.click(
      await within(stepPanel('build')).findByRole('button', { name: 'Move to it' }),
    );
    expect((await savedValues(user)).steps).toMatchObject([{ use: 'kenny/inner@v2' }]);
  });

  it('moves to a newer version whose box cannot be read, leaving the rest to the check', async () => {
    const { user } = openInner(['  - {id: build, use: kenny/inner@v1}'], {
      newer: false,
    });

    await openStep(user, 'build');
    await user.click(
      await within(stepPanel('build')).findByRole('button', { name: 'Move to it' }),
    );
    expect((await savedValues(user)).steps).toMatchObject([{ use: 'kenny/inner@v2' }]);
  });

  it('opens a box into the well, between what feeds it and what it feeds', async () => {
    const { user } = openInner([
      '  - {id: build, use: kenny/inner@v1, with: {source: "${{ inputs.code }}"}}',
      '  - {id: after, use: unicon/exec, with: {source: "${{ steps.build.program }}"}}',
    ]);

    await stepBox('build');
    await user.click(await screen.findByRole('button', { name: 'Open build' }));
    const crumbs = await screen.findByRole('navigation', {
      name: 'Inside the workflow',
    });
    expect(within(crumbs).getByText('build')).toHaveAttribute('aria-current', 'page');
    expect(await screen.findByText('kenny/inner@v1')).toBeInTheDocument();
    expect(screen.getByText(/v2 is out/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Editing' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Add to the workflow' })).toBeNull();
    const feeds = await screen.findByRole('region', { name: 'What feeds it' });
    expect(within(feeds).getByRole('button', { name: /^code/ })).toBeInTheDocument();
    const fed = screen.getByRole('region', { name: 'What it feeds' });
    expect(within(fed).getByRole('button', { name: /^after/ })).toBeInTheDocument();

    // At the draft, Details opens the step's own drawer, to change it.
    await user.click(screen.getByRole('button', { name: 'Details' }));
    expect(
      within(stepPanel('build')).getByRole('textbox', { name: 'Key' }),
    ).toBeInTheDocument();
    await user.keyboard('{Escape}');

    // A neighbour that is not a workflow goes back up, selected.
    await user.click(within(feeds).getByRole('button', { name: /^code/ }));
    expect(
      await screen.findByRole('complementary', { name: 'Inputs' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('navigation', { name: 'Inside the workflow' }),
    ).toBeNull();
  });

  it('follows a rename and a new version made through Details while inside', async () => {
    const { user } = openInner(['  - {id: build, use: kenny/inner@v1}']);

    await stepBox('build');
    await user.click(await screen.findByRole('button', { name: 'Open build' }));
    await user.click(await screen.findByRole('button', { name: 'Details' }));
    const name = within(stepPanel('build')).getByRole('textbox', { name: 'Key' });
    await user.clear(name);
    await user.type(name, 'built{Enter}');
    const crumbs = screen.getByRole('navigation', { name: 'Inside the workflow' });
    expect(await within(crumbs).findByText('built')).toHaveAttribute(
      'aria-current',
      'page',
    );

    await user.click(
      await within(stepPanel('built')).findByRole('button', { name: 'Move to it' }),
    );
    // The well and the drawer both show the version it runs now.
    await waitFor(() => expect(screen.queryByText('kenny/inner@v1')).toBeNull());
    expect(screen.getAllByText('kenny/inner@v2')).toHaveLength(2);
    expect(screen.queryByText(/v2 is out/)).toBeNull();

    await user.click(
      within(stepPanel('built')).getByRole('button', { name: 'Remove the step built' }),
    );
    expect(
      screen.queryByRole('navigation', { name: 'Inside the workflow' }),
    ).toBeNull();
  });

  it('opens a neighbour that is a workflow box in this one’s place', async () => {
    const { user } = openInner([
      '  - {id: build, use: kenny/inner@v1}',
      '  - {id: again, use: kenny/inner@v1, with: {source: "${{ steps.build.program }}"}}',
    ]);

    await stepBox('build');
    await user.click(await screen.findByRole('button', { name: 'Open build' }));
    const fed = await screen.findByRole('region', { name: 'What it feeds' });
    await user.click(within(fed).getByRole('button', { name: /^again/ }));
    const crumbs = screen.getByRole('navigation', { name: 'Inside the workflow' });
    expect(within(crumbs).getByText('again')).toHaveAttribute('aria-current', 'page');
    expect(within(crumbs).queryByText('build')).toBeNull();
    const feeds = await screen.findByRole('region', { name: 'What feeds it' });
    expect(within(feeds).getByRole('button', { name: /^build/ })).toBeInTheDocument();
  });

  it('offers a workflow box’s ports in the port menu', async () => {
    const { user } = openInner(['  - {id: build, use: kenny/inner@v1}']);

    await user.click(await portButton(user, 'build', 'source'));
    const menu = await openMenu('The port source of build');
    expect(
      within(menu).getByRole('menuitem', {
        name: 'A new input, of type file, wired here',
      }),
    ).toBeInTheDocument();
    await user.click(
      within(menu).getByRole('menuitem', { name: /^code from the inputs/ }),
    );
    expect(withOf(await savedValues(user), 'build').source).toBe('${{ inputs.code }}');
  });

  it('says which ports read an input', async () => {
    const { user } = openEditor();

    await openInput(user, 'language');
    const row = within(drawer('Inputs')).getByLabelText('The input language', {
      selector: 'li',
    });
    expect(within(row).getByRole('heading', { name: 'Read by' })).toBeInTheDocument();
    expect(within(row).getByText('run.language')).toBeInTheDocument();
  });
});

describe('a file the workflow gives, not the task', () => {
  /** The draft's saved files, as the Files card's tree lists them. */
  const tree = (paths: string[]) =>
    http.get(`${WORKFLOW_API}/tree`, () =>
      HttpResponse.json(paths.map((path) => savedEntry(path))),
    );
  const uploads = () => {
    let next = 0;
    return [
      http.get(`${WORKFLOW_API}/files/*`, () => problem(404, 'not_found')),
      http.post(`${WORKFLOW_API}/part-uploads`, () =>
        HttpResponse.json(partTransfer(`upload-${String(++next)}`)),
      ),
      http.put('/-/uploads/:id', () => new HttpResponse(null)),
      http.post(`${WORKFLOW_API}/part-uploads/:id/finish`, () =>
        HttpResponse.json(partTransfer('finished', 'stored')),
      ),
    ];
  };
  const openFile = async (user: UserEvent, path: string) => {
    const box = await findPart('[role="group"]', `Workflow file ${path}`);
    await user.click(within(box).getByRole('button', { name: new RegExp(`^${path}`) }));
    return drawer('Workflow file');
  };

  it('makes an input one of the workflow’s files, which moves to its own box', async () => {
    const { user } = openEditor({ handlers: [tree(['data/answer.txt'])] });

    await openInput(user, 'answer');
    const inputs = drawer('Inputs');
    const from = within(inputs).getByRole('combobox', { name: 'Comes from' });
    expect(from).toHaveDisplayValue('The task, on every run');
    await user.selectOptions(from, 'A file of this workflow');
    await user.selectOptions(
      await within(inputs).findByRole('combobox', { name: 'The file' }),
      'data/answer.txt',
    );

    const given = await findPart('[role="group"]', 'Workflow file data/answer.txt');
    expect(given).toHaveTextContent('workflow file');
    expect(given).toHaveTextContent('Read by check');
    expect(screen.queryByRole('group', { name: 'Input answer' })).toBeNull();
    expect(
      within(drawer('Workflow file')).getByRole('combobox', { name: 'The file' }),
    ).toHaveDisplayValue('data/answer.txt');
    const saved = await savedValues(user);
    expect(withOf(saved, 'check').data).toEqual({
      output: '${{ steps.run.output }}',
      answer: '${{ workflow.data/answer.txt }}',
    });
    expect(saved.inputs).not.toHaveProperty('answer');
  });

  it('offers no workflow file for an input that is not a file', async () => {
    const { user } = openEditor();

    await openInput(user, 'time_limit');
    expect(
      within(drawer('Inputs')).queryByRole('combobox', { name: 'Comes from' }),
    ).toBeNull();
  });

  it('uploads the file an input becomes from its drawer, staged for Save', async () => {
    const { user } = openEditor({ handlers: [tree([]), ...uploads()] });

    await openInput(user, 'answer');
    const inputs = drawer('Inputs');
    await user.selectOptions(
      within(inputs).getByRole('combobox', { name: 'Comes from' }),
      'A file of this workflow',
    );
    expect(
      within(inputs).getByRole('combobox', { name: 'The file' }),
    ).toHaveDisplayValue('No file yet');
    await user.upload(within(inputs).getByLabelText('Or upload one'), [
      new File(['42\n'], 'answer.txt'),
    ]);

    expect(
      await findPart('[role="group"]', 'Workflow file answer.txt'),
    ).toHaveTextContent('Read by check');
    expect(
      within(drawer('Workflow file')).getByText(
        'answer.txt: uploaded, waiting for Save',
      ),
    ).toBeInTheDocument();
    expect(withOf(await savedValues(user), 'check').data).toEqual({
      output: '${{ steps.run.output }}',
      answer: '${{ workflow.answer.txt }}',
    });
  });

  it('makes an input feeding a folder port a file of the workflow, which the server takes', async () => {
    const { user } = openEditor({ handlers: [tree(['main.c'])] });

    await openInput(user, 'submission');
    const inputs = drawer('Inputs');
    await user.selectOptions(
      within(inputs).getByRole('combobox', { name: 'Comes from' }),
      'A file of this workflow',
    );
    await user.selectOptions(
      await within(inputs).findByRole('combobox', { name: 'The file' }),
      'main.c',
    );

    expect(withOf(await savedValues(user), 'run').program).toEqual([
      '${{ workflow.main.c }}',
    ]);
  });

  it('offers a workflow file only to an input a step reads', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace('  answer: file\n', '  answer: file\n  spare: file\n'),
    });

    await openInput(user, 'spare');
    const from = within(drawer('Inputs')).getByRole('combobox', { name: 'Comes from' });
    expect(
      within(from).getByRole('option', {
        name: 'A file of this workflow, once a step reads it',
      }),
    ).toBeDisabled();
  });

  it('keeps a file uploaded from a drawer closed before it ended staged, and the draft as it is', async () => {
    let finish: () => void = () => undefined;
    const done = new Promise<void>((resolve) => {
      finish = resolve;
    });
    const { user } = openEditor({
      handlers: [
        tree([]),
        http.post(`${WORKFLOW_API}/part-uploads/:id/finish`, async () => {
          await done;
          return HttpResponse.json(partTransfer('finished', 'stored'));
        }),
        ...uploads(),
      ],
    });

    await openInput(user, 'answer');
    const inputs = drawer('Inputs');
    const from = within(inputs).getByRole('combobox', { name: 'Comes from' });
    await user.selectOptions(from, 'A file of this workflow');
    await user.upload(within(inputs).getByLabelText('Or upload one'), [
      new File(['42\n'], 'answer.txt'),
    ]);
    // One upload at a time on the page, and no Save while it runs.
    await waitFor(() => expect(barButton('Save')).toBeDisabled());
    await user.selectOptions(from, 'The task, on every run');
    finish();

    await waitFor(() => expect(barButton('Save')).toBeEnabled());
    expect(screen.getByRole('group', { name: 'Input answer' })).toBeInTheDocument();
    expect(
      within(await openFiles(user)).getByText('answer.txt: uploaded, waiting for Save'),
    ).toBeInTheDocument();
    expect(withOf(await savedValues(user), 'check').data).toEqual({
      output: '${{ steps.run.output }}',
      answer: '${{ inputs.answer }}',
    });
  });

  it('says on the page that a file was refused after its drawer closed', async () => {
    let finish: () => void = () => undefined;
    const done = new Promise<void>((resolve) => {
      finish = resolve;
    });
    const { user } = openEditor({
      handlers: [
        tree([]),
        http.post(`${WORKFLOW_API}/part-uploads/:id/finish`, async () => {
          await done;
          return problem(422, 'invalid_inputs', { detail: 'It is too large.' });
        }),
        ...uploads(),
      ],
    });
    await openInput(user, 'answer');
    const inputs = drawer('Inputs');
    await user.selectOptions(
      within(inputs).getByRole('combobox', { name: 'Comes from' }),
      'A file of this workflow',
    );
    await user.upload(within(inputs).getByLabelText('Or upload one'), [
      new File(['42\n'], 'answer.txt'),
    ]);
    await user.keyboard('{Escape}');
    expect(noDrawer()).toBe(true);
    finish();

    const lost = await screen.findByRole('alert');
    expect(lost).toHaveTextContent('Couldn’t upload answer.txt');
    expect(lost).toHaveTextContent('It is too large.');
    expect(screen.queryByText('All changes saved.')).toBeNull();
  });

  it('uploads no file of a name the workflow has, and says where to replace it', async () => {
    const { user } = openEditor({ handlers: [tree(['answer.txt']), ...uploads()] });

    await openInput(user, 'answer');
    const inputs = drawer('Inputs');
    await user.selectOptions(
      within(inputs).getByRole('combobox', { name: 'Comes from' }),
      'A file of this workflow',
    );
    await within(inputs).findByRole('option', { name: 'answer.txt' });
    await user.upload(within(inputs).getByLabelText('Or upload one'), [
      new File(['42\n'], 'answer.txt'),
    ]);

    expect(await within(inputs).findByRole('alert')).toHaveTextContent(
      'The workflow already has a file answer.txt. Choose it above, or replace it in Files.',
    );
    expect(
      within(await openFiles(user)).queryByRole('list', { name: 'File changes' }),
    ).toBeNull();
  });

  it('moves a file’s readers to another file, and lets the task supply it again', async () => {
    const text = CLASSIC.replace(
      'input: ${{ inputs.input }}',
      'input: ${{ workflow.data.in }}',
    );
    const { user } = openEditor({
      draft: text,
      handlers: [tree(['data.in', 'other.in'])],
    });

    const panel = await openFile(user, 'data.in');
    expect(panel).toHaveTextContent('Read by');
    expect(panel).toHaveTextContent('run.data');
    await user.selectOptions(
      within(panel).getByRole('combobox', { name: 'The file' }),
      'other.in',
    );
    expect(
      await findPart('[role="group"]', 'Workflow file other.in'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Workflow file data.in' })).toBeNull();

    await user.click(
      within(drawer('Workflow file')).getByRole('button', {
        name: 'Let the task supply it instead',
      }),
    );
    expect(await findPart('[role="group"]', 'Input other')).toHaveTextContent(
      'Read by run',
    );
    expect(within(drawer('Inputs')).getByRole('textbox', { name: 'Key' })).toHaveValue(
      'other',
    );
    const saved = await savedValues(user);
    expect((withOf(saved, 'run').data as Values).input).toBe('${{ inputs.other }}');
    expect(saved.inputs).toMatchObject({ other: 'file' });
    expect(JSON.stringify(saved)).not.toContain('workflow.');
  });

  it('says when a file the steps read is not among the workflow’s files', async () => {
    const text = CLASSIC.replace(
      'input: ${{ inputs.input }}',
      'input: ${{ workflow.gone.in }}',
    );
    const { user } = openEditor({ draft: text, handlers: [tree([])] });

    expect(
      await within(await openFile(user, 'gone.in')).findByText(
        'gone.in is not among this workflow’s files yet. Upload it below, or choose another.',
      ),
    ).toBeInTheDocument();
  });

  it('says nothing of a missing file while the workflow’s files are still being read', async () => {
    const text = CLASSIC.replace(
      'input: ${{ inputs.input }}',
      'input: ${{ workflow.data.in }}',
    );
    const { user } = openEditor({
      draft: text,
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, async () => {
          await delay('infinite');
          return HttpResponse.json([]);
        }),
      ],
    });

    const panel = await openFile(user, 'data.in');
    expect(
      within(panel).getByRole('combobox', { name: 'The file' }),
    ).toHaveDisplayValue('data.in');
    expect(panel).not.toHaveTextContent('is not among');
  });
});

describe('wiring workflow files', () => {
  it('offers saved folders and files from the Files card tree, fetched once', async () => {
    const reads: string[] = [];
    const { user } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, ({ request }) => {
          const path = new URL(request.url).searchParams.get('path') ?? '';
          reads.push(path);
          return HttpResponse.json(
            path === ''
              ? [savedEntry('values.yaml'), savedEntry('checker', 'directory')]
              : [savedEntry('checker/checker.cpp'), savedEntry('checker/program.yaml')],
          );
        }),
      ],
    });
    await waitFor(() => expect(reads).toContain('checker'));
    await user.click(await portButton(user, 'run', 'program'));
    const menu = await openMenu('The port program of run');
    const folder = within(menu).getByRole('menuitem', {
      name: 'the workflow’s checker/',
    });
    expect(folder).not.toBeDisabled();
    // A file fits a folder port too.
    expect(
      within(menu).getByRole('menuitem', {
        name: /^the workflow’s checker\/program.yaml/,
      }),
    ).not.toHaveAttribute('data-disabled', 'true');
    await user.click(folder);
    expect(
      await screen.findByRole('group', { name: 'Workflow file checker/' }),
    ).toHaveTextContent('Read by run');
    expect(reads.filter((path) => path === '')).toHaveLength(1);
    expect(reads.filter((path) => path === 'checker')).toHaveLength(1);
    expect(withOf(await savedValues(user), 'run').program).toEqual([
      '${{ inputs.submission }}',
      '${{ workflow.checker/ }}',
    ]);
  });

  it('builds the islands checker with staged uploads and wires, then saves and publishes it', async () => {
    const draft = `inputs:
  input: file
  output: file
  answer: file
steps:
  - id: check
    use: unicon/exec
    with:
      language: cpp
      data:
        input: \${{ inputs.input }}
        output: \${{ inputs.output }}
        answer: \${{ inputs.answer }}
      cpu_time_limit: 5
      memory_limit: 256
outputs:
  score: \${{ steps.check.score }}
  message: \${{ steps.check.message }}
`;
    let nextUpload = 0;
    let changes: SaveChange[] = [];
    const { user, backend } = openEditor({
      draft,
      handlers: [
        http.get(`${WORKFLOW_API}/files/*`, () => problem(404, 'not_found')),
        http.post(`${WORKFLOW_API}/part-uploads`, () =>
          HttpResponse.json(partTransfer(`upload-${String(++nextUpload)}`)),
        ),
        http.put('/-/uploads/:id', () => new HttpResponse(null)),
        http.post(`${WORKFLOW_API}/part-uploads/:id/finish`, () =>
          HttpResponse.json(partTransfer('finished', 'stored')),
        ),
        http.put(`${WORKFLOW_API}/draft`, async ({ request }) => {
          const body = (await request.json()) as {
            request: Values;
            token: string;
            changes: SaveChange[];
          };
          backend.state.saves.push(body);
          backend.state.values = body.request;
          backend.state.token = 'saved';
          changes = body.changes;
          return HttpResponse.json({
            request: body.request,
            token: 'saved',
            revision: 'checker-files',
          });
        }),
      ],
    });
    const files = await openFiles(user);
    await user.type(
      within(files).getByRole('textbox', { name: 'Into folder (optional)' }),
      'checker',
    );
    await user.upload(within(files).getByLabelText('Add files'), [
      new File(['int main() { return 0; }'], 'checker.cpp'),
      new File(
        [
          'reports:\n  score: {better: higher, at_least: 0, at_most: 1}\n  message: {type: text}\n',
        ],
        'program.yaml',
      ),
    ]);
    await within(files).findByText('checker/program.yaml: uploaded, waiting for Save');
    await user.click(await portButton(user, 'check', 'program'));
    await user.click(
      within(await openMenu('The port program of check')).getByRole('menuitem', {
        name: 'the workflow’s checker/',
      }),
    );
    expect(
      await screen.findByRole('group', { name: 'Workflow file checker/' }),
    ).toHaveTextContent('Read by check');
    await user.selectOptions(
      within(stepPanel('check')).getByRole('combobox', { name: 'manifest (optional)' }),
      'the workflow’s checker/program.yaml',
    );
    expect(
      await screen.findByRole('group', { name: 'Workflow file checker/program.yaml' }),
    ).toHaveTextContent('Read by check');
    await user.click(barButton('Save'));
    await waitFor(() => expect(barButton('Save')).toBeDisabled());
    expect(withOf(backend.state.values, 'check')).toMatchObject({
      program: ['${{ workflow.checker/ }}'],
      manifest: '${{ workflow.checker/program.yaml }}',
    });
    expect(changes.map((change) => change.path)).toEqual([
      'checker/checker.cpp',
      'checker/program.yaml',
    ]);
    await waitFor(() =>
      expect(part('section', 'Problems')).toHaveTextContent('Nothing to fix'),
    );
    await user.click(barButton('Publish version'));
    const publish = within(await findDialog('Publish v1')).getByRole('button', {
      name: 'Publish v1',
    });
    await waitFor(() => expect(publish).toBeEnabled());
    await user.click(publish);
    await waitFor(() => expect(backend.state.versions).toEqual(['v1']));
  });

  it('keeps a removed file wired and shows its refusal at Publish version', async () => {
    const text = CLASSIC.replace(
      'input: ${{ inputs.input }}',
      'input: ${{ workflow.data.in }}',
    );
    let removed = false;
    let sent: Values = {};
    const { user } = openEditor({
      draft: text,
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json(removed ? [] : [savedEntry('data.in')]),
        ),
        http.get(`${WORKFLOW_API}/files/data.in`, () =>
          HttpResponse.json(
            fileContent({
              path: 'data.in',
              content: '1',
              token: 'file-token',
              version: 'files-v1',
            }),
          ),
        ),
        http.put(`${WORKFLOW_API}/draft`, async ({ request }) => {
          const body = (await request.json()) as {
            request: Values;
            changes: SaveChange[];
          };
          expect(body.changes).toEqual([
            { path: 'data.in', token: 'file-token', encoding: 'utf-8', remove: true },
          ]);
          removed = true;
          sent = body.request;
          return HttpResponse.json({
            request: body.request,
            token: 'saved',
            revision: 'removed-file',
          });
        }),
        http.post(`${WORKFLOW_API}/versions`, () =>
          problem(422, 'invalid_definition', {
            errors: [
              {
                path: ['steps', 0, 'with', 'data', 'output'],
                message: 'The workflow has no file data.in.',
              },
            ],
          }),
        ),
      ],
    });
    const files = await openFiles(user);
    await user.click(await within(files).findByRole('button', { name: /^data.in/ }));
    await user.click(within(files).getByRole('button', { name: 'Remove data.in' }));
    await user.click(within(files).getByRole('button', { name: 'Remove it anyway' }));
    await user.click(barButton('Save'));
    await waitFor(() => expect(removed).toBe(true));
    await waitFor(() => expect(barButton('Save')).toBeDisabled());
    expect((withOf(sent, 'run').data as Values).input).toBe('${{ workflow.data.in }}');
    expect(part('section', 'Problems')).toHaveTextContent('Nothing to fix');
    await user.click(barButton('Publish version'));
    const dialog = await findDialog('Publish v1');
    await user.click(within(dialog).getByRole('button', { name: 'Publish v1' }));
    expect(
      await within(dialog).findByText('The workflow has no file data.in.', {
        exact: false,
      }),
    ).toBeVisible();
  });
});

describe('the inputs shown', () => {
  it('hides the inputs and the files the steps read until the browser chooses otherwise', async () => {
    localStorage.removeItem(INPUTS_SHOWN_KEY);
    openEditor({
      draft: CLASSIC.replace('${{ inputs.answer }}', '${{ workflow.answers/1.out }}'),
    });

    await stepBox('run');
    expect(screen.queryByRole('group', { name: 'Input submission' })).toBeNull();
    expect(
      screen.queryByRole('group', { name: 'Workflow file answers/1.out' }),
    ).toBeNull();
    expect(
      within(part('[role="group"]', 'Editing')).getByRole('checkbox', {
        name: 'Show inputs and files',
      }),
    ).not.toBeChecked();
  });
});

describe('the inputs hidden', () => {
  const showInputs = () =>
    within(part('[role="group"]', 'Editing')).getByRole('checkbox', {
      name: 'Show inputs and files',
    });

  beforeEach(() => {
    localStorage.setItem(INPUTS_SHOWN_KEY, 'hidden');
  });

  it('draws an input no step reads, so it can be found', async () => {
    const { user } = openEditor();

    await stepBox('run');
    await user.click(trayButton('Inputs', 'Number'));
    expect(await findPart('[role="group"]', 'Input number')).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Input submission' })).toBeNull();
  });

  it('draws the inputs again on Show inputs and files, which the browser remembers', async () => {
    const { user } = openEditor();

    await stepBox('run');
    await user.click(showInputs());
    expect(
      await screen.findByRole('group', { name: 'Input submission' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /inputs? of Step/ })).toBeNull();
    expect(localStorage.getItem(INPUTS_SHOWN_KEY)).toBe('shown');
  });

  it('pops out a file of the workflow a step reads as its box', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace('${{ inputs.answer }}', '${{ workflow.answers/1.out }}'),
    });

    await user.hover(
      within(await stepBox('check')).getByRole('button', {
        name: '2 inputs of Step check',
      }),
    );
    const given = await findPart('[role="group"]', 'Workflow file answers/1.out');
    expect(screen.getByText('data', { selector: 'text' })).toBeInTheDocument();
    await user.click(within(given).getByRole('button'));
    expect(drawer('Workflow file')).toBeInTheDocument();
  });
});
