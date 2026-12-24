import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import type { Primitive } from '@/api/schema';
import { renderWithProviders } from '@/test/render';
import { server } from '@/test/server';
import { CLASSIC, PRIMITIVES, valuesOf, workflowBox } from '@/test/workflows';
import type { BoxDecl, Catalogue } from '../catalogue';
import { useCatalogue } from '../use-catalogue';
import { useDrawing } from './drawing';
import { Graph } from './Graph';
import { layoutWorkflow } from './layout';
import { readWorkflow, type Workflow } from '../model';
import { byRef } from '../primitives';

const NO_BOXES = new Map<string, BoxDecl>();

/** A workflow drawn to look at, keeping its own pick, as a level inside a box does. */
function Drawn({
  workflow,
  catalogue,
  selected = null,
}: {
  workflow: Workflow;
  catalogue: Catalogue;
  selected?: string | null;
}) {
  const [picked, setPicked] = useState(selected);
  return (
    <Graph
      drawing={useDrawing(workflow, catalogue, { open: picked })}
      selected={picked}
      onSelect={setPicked}
      onOpenBox={() => undefined}
    />
  );
}

function DrawnGraph({
  primitives,
  boxes,
  ...drawn
}: {
  workflow: Workflow;
  primitives: Primitive[];
  boxes: ReadonlyMap<string, BoxDecl>;
  selected?: string;
}) {
  return <Drawn {...drawn} catalogue={{ primitives: byRef(primitives), boxes }} />;
}

/** The graph with the boxes its steps' run workflows read, as a version page draws it. */
function WithBoxes({ workflow }: { workflow: Workflow }) {
  return <Drawn workflow={workflow} catalogue={useCatalogue(workflow, PRIMITIVES)} />;
}

describe('a workflow drawn', () => {
  it('stands at its actual size, never scaled, with no logo in its corner', async () => {
    const { container } = renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(CLASSIC))}
        primitives={PRIMITIVES}
        boxes={NO_BOXES}
      />,
    );
    await screen.findByRole('group', { name: 'Step run' });
    const layout = layoutWorkflow(
      readWorkflow(valuesOf(CLASSIC)),
      { primitives: byRef(PRIMITIVES), boxes: NO_BOXES },
      {
        open: new Set(),
      },
    );

    const viewport = container.querySelector<HTMLElement>('.react-flow__viewport');
    expect(viewport?.style.transform.replaceAll(' ', '')).toBe(
      'translate(32px,32px)scale(1)',
    );
    const canvas = viewport?.closest('.react-flow')?.parentElement;
    expect(canvas?.style.width).toBe(`${String(layout.width + 64)}px`);
    expect(canvas?.style.height).toBe(`${String(layout.height + 64)}px`);
    expect(container.querySelector('.react-flow__attribution')).toBeNull();
  });

  it('says what each step does: its primitive’s title and what it does', async () => {
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(CLASSIC))}
        primitives={PRIMITIVES}
        boxes={NO_BOXES}
      />,
    );

    const run = await screen.findByRole('group', { name: 'Step run' });
    expect(within(run).getByText('Run programs')).toBeInTheDocument();
    expect(within(run).getByText('unicon/exec')).toBeInTheDocument();
    expect(
      within(run).getByText(
        'Compiles a program once, runs it under limits and records its outbox, time and memory.',
      ),
    ).toBeInTheDocument();
    const check = screen.getByRole('group', { name: 'Step check' });
    expect(within(check).getByText('Run programs')).toBeInTheDocument();
    expect(check).not.toHaveTextContent(/each test/i);
  });

  it('shows a primitive without a title by its name and reference', async () => {
    const plain = PRIMITIVES.map((primitive) => ({
      ...primitive,
      title: null,
      description: null,
    }));
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(CLASSIC))}
        primitives={plain}
        boxes={NO_BOXES}
      />,
    );

    const run = await screen.findByRole('group', { name: 'Step run' });
    expect(within(run).getByText('exec')).toBeInTheDocument();
    expect(within(run).getByText('unicon/exec')).toBeInTheDocument();
  });

  it('marks ports in plain words, and leaves out what the author never acts on', async () => {
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(CLASSIC))}
        primitives={PRIMITIVES}
        selected="step:0"
        boxes={NO_BOXES}
      />,
    );

    const run = await screen.findByRole('group', { name: 'Step run' });
    const row = (port: string) => {
      const name = within(run).getAllByText(port)[0];
      const found = name?.closest<HTMLElement>('[data-side]');
      if (found === null || found === undefined) throw new Error(`no row ${port}`);
      return found;
    };
    expect(row('program')).toHaveTextContent('runs this as a program');
    expect(row('cpu_time_limit')).toHaveTextContent('sets the time limit');
    expect(row('memory_limit')).toHaveTextContent('sets the memory limit');
    expect(row('data')).toHaveTextContent('(optional)');
    expect(within(run).queryByText('manifest')).toBeNull();
    // How the program ended is drawn; the step's own outcome is not.
    expect(row('ended')).toHaveTextContent('outcome');
    expect(
      within(run)
        .queryAllByText('outcome')
        .map((found) => found.closest('[data-side]')),
    ).toEqual([row('ended')]);
    expect(run).not.toHaveTextContent(/batch|raises a limit/);
    const inputs = screen.getByRole('group', { name: 'Input submission' });
    expect(inputs).not.toHaveTextContent('the contestant gives it');
    expect(inputs).toHaveTextContent('Read by run');
    const report = screen.getByRole('group', { name: 'Outputs' });
    expect(report).not.toHaveTextContent('largest over the tests');
  });

  it('says an input no step reads is used by nothing yet', async () => {
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(
          valuesOf('inputs:\n  seed: {type: number}\nsteps: []\n'),
        )}
        primitives={PRIMITIVES}
        boxes={NO_BOXES}
      />,
    );

    expect(await screen.findByRole('group', { name: 'Input seed' })).toHaveTextContent(
      'Read by nothing yet',
    );
  });

  it('draws a file of the workflow a step reads as its own box, wired to the step', async () => {
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(
          valuesOf(
            'steps:\n  - {id: diff, use: unicon/exec, with: {program: ["${{ workflow.diff/ }}"]}}\n',
          ),
        )}
        primitives={PRIMITIVES}
        boxes={NO_BOXES}
      />,
    );

    const file = await screen.findByRole('group', { name: 'Workflow file diff/' });
    expect(file).toHaveTextContent('workflow file');
    expect(file).toHaveTextContent('Folder · the same on every run');
    expect(file).toHaveTextContent('Read by diff');
  });

  it('names each output by its title, by its key only where it has none', async () => {
    const titled = CLASSIC.replace(
      'time_ms: {from:',
      'time_ms: {title: Run time, from:',
    );
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(titled))}
        primitives={PRIMITIVES}
        selected="outputs"
        boxes={NO_BOXES}
      />,
    );

    const report = await screen.findByRole('group', { name: 'Outputs' });
    const rows = [...report.querySelectorAll<HTMLElement>('[data-side="left"]')];
    const names = rows.map(
      (row) => row.firstElementChild?.nextElementSibling?.textContent,
    );
    expect(names).toContain('Run time');
    expect(names).toContain('memory_kb');
    expect(names).toContain('log');
    expect(names).not.toContain('time_ms');
  });

  it('labels a long wire by where its value comes from, in words', async () => {
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(CLASSIC))}
        primitives={PRIMITIVES}
        boxes={NO_BOXES}
      />,
    );

    await screen.findByRole('group', { name: 'Step run' });
    expect(screen.getByText('log from run')).toBeInTheDocument();
  });

  it('opens a box when its head is clicked, with nobody else keeping the pick', async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(CLASSIC))}
        primitives={PRIMITIVES}
        boxes={NO_BOXES}
      />,
    );

    const run = await screen.findByRole('group', { name: 'Step run' });
    const head = within(run).getByRole('button', { expanded: false });
    expect(within(run).queryByText('cpu_time_limit')).toBeNull();
    await user.click(head);

    expect(head).toHaveAttribute('aria-expanded', 'true');
    expect(within(run).getAllByText('cpu_time_limit')[0]).toBeInTheDocument();
  });

  it('says a newer version of a workflow a step uses is out', async () => {
    const text = [
      'inputs: {}',
      'steps:',
      '  - id: build',
      '    use: kenny/inner@v1',
      '    with: {}',
      'outputs: {}',
    ].join('\n');
    const boxes = new Map([
      ['kenny/inner@v1', { newer: 'v2', description: null, inputs: [], outputs: [] }],
    ]);
    renderWithProviders(
      <DrawnGraph
        workflow={readWorkflow(valuesOf(text))}
        primitives={PRIMITIVES}
        boxes={boxes}
      />,
    );

    const build = await screen.findByRole('group', { name: 'Step build' });
    expect(within(build).getByText('v2 is out')).toBeInTheDocument();
  });

  it('reads the boxes of the workflows its steps use, as a version page draws them', async () => {
    server.use(
      http.get('/api/v1/workflows/kenny/inner/versions/v1/box', () =>
        HttpResponse.json(
          workflowBox({
            inputs: [
              {
                name: 'source',
                type: 'folder',
                optional: false,
                options: null,
                title: null,
                unit: null,
                accepts: ['file', 'folder'],
              },
            ],
          }),
        ),
      ),
    );
    renderWithProviders(
      <WithBoxes
        workflow={readWorkflow(
          valuesOf('steps:\n  - {id: build, use: kenny/inner@v1}\n'),
        )}
      />,
    );

    const build = await screen.findByRole('group', { name: 'Step build' });
    expect(await within(build).findByText('workflow')).toBeInTheDocument();
    expect(within(build).getByText('needs source')).toBeInTheDocument();
    expect(
      within(build).getByRole('button', { name: 'Open build' }),
    ).toBeInTheDocument();
  });
});
