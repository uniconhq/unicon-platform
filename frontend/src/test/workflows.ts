import { http, HttpResponse } from 'msw';
import { parse } from 'yaml';
import type {
  BoxInput,
  BoxOutput,
  DeclaredInput,
  Primitive,
  PrimitivePort,
  WorkflowBox,
  WorkflowDraft,
  WorkflowItem,
} from '@/api/schema';
import { problem } from './server';

/**
 * Run workflows as the editor's tests draw them, and the platform's one
 * primitive, exec, as the backend lists it: its ports, its title and what it
 * and each port do, as its `primitive.yaml` says them.
 *
 * `CLASSIC` is one run of a task judged by comparing output with an answer,
 * in the shape of deploy's unicon/classic@v6 but not a copy of it: its `run`
 * step compiles the submission and runs it on the run's input under the
 * task's limits, and its `check` step runs the task's checker on that
 * output, given the run's answer, where deploy's runs a diff script of the
 * workflow's own.
 */
export const CLASSIC = `# One run of a task judged by comparing output with an answer, in the
# shape of unicon/classic@v6: compile the submission and run it on the
# run's input under the task's limits, then compare its output with the
# run's answer.
inputs:
  submission: file
  language: {type: enum, options: [c, cpp, java, kotlin, python, javascript, typescript, csharp, rust, r, ruby]}
  time_limit: number
  memory_limit: number
  input: file
  answer: file
  checker: folder
steps:
  - id: run
    use: unicon/exec
    with:
      program: ["\${{ inputs.submission }}"]
      language: \${{ inputs.language }}
      data:
        input: \${{ inputs.input }}
      cpu_time_limit: \${{ inputs.time_limit }}
      memory_limit: \${{ inputs.memory_limit }}
  - id: check
    use: unicon/exec
    with:
      program: ["\${{ inputs.checker }}"]
      language: python
      data:
        output: \${{ steps.run.output }}
        answer: \${{ inputs.answer }}
outputs:
  time_ms: {from: "\${{ steps.run.time_ms }}", unit: ms}
  memory_kb: {from: "\${{ steps.run.memory_kb }}", unit: KB}
  log: \${{ steps.run.log }}
`;

type Values = Record<string, unknown>;

/** A workflow request written as YAML, for a test to read. */
export function valuesOf(text: string): Values {
  return (parse(text, { version: '1.2', schema: 'core' }) ?? {}) as Values;
}

/** A version as the server answers it: its request and the inputs it declares. */
export function versionOf(text: string, inputs: DeclaredInput[] = []) {
  return { request: valuesOf(text), inputs };
}

/** The types the server says a wire into an input port of `type` may carry. */
export function acceptsOf(type: string): string[] {
  if (type === 'text') return ['text', 'number', 'boolean', 'enum'];
  if (type === 'folder') return ['file', 'folder'];
  return ['named_files', 'programs', 'links'].includes(type) ? [] : [type];
}

function port(type: string, more: Partial<PrimitivePort> = {}): PrimitivePort {
  return {
    type,
    accepts: acceptsOf(type),
    options: null,
    optional: false,
    runs: null,
    many: false,
    reserved: false,
    description: null,
    outcomes: null,
    at_least: null,
    at_most: null,
    better: null,
    inputs: null,
    outputs: null,
    ...more,
  };
}

/** What exec's every form takes to compile a program. */
const PROGRAM = {
  program: port('folder', {
    runs: true,
    many: true,
    description:
      "The program's code, one file or folder or several, put in one folder, where two may not hold the same name.",
  }),
  language: port('enum', {
    options: [
      'c',
      'cpp',
      'java',
      'kotlin',
      'python',
      'ipynb',
      'javascript',
      'typescript',
      'csharp',
      'rust',
      'r',
      'ruby',
    ],
    description: 'The language the program is written in; ipynb is a Jupyter notebook.',
  }),
  entry: port('text', {
    optional: true,
    description: 'The file the program starts from, when more than one could be.',
  }),
};

/** A limit raised from a number input, as `n * scale + add`. */
function raised(
  from: { input: string } | { max: string } | { sum: string },
  scale: string,
  add: string,
) {
  return { input: null, max: null, sum: null, ...from, scale, add };
}

/** What a run takes besides its program, and how long and how much memory it used, as exec gives them. */
const RUN = {
  data: port('named_files', {
    runs: false,
    optional: true,
    description:
      'Files or folders the program reads, read-only, under /data by their names; its standard input is empty.',
  }),
  manifest: port('file', {
    runs: false,
    optional: true,
    description:
      "The values the program writes in its outbox, its program.yaml as JSON, such as a checker's verdict and score.",
  }),
  cpu_time_limit: port('number', {
    optional: true,
    description:
      'Seconds of CPU time the program may use, over all its threads; 1 when no time limit is given.',
  }),
  wall_time_limit: port('number', {
    optional: true,
    description:
      'Seconds of real time the program may take; twice the CPU limit and one more when left out.',
  }),
  memory_limit: port('number', {
    description: 'Megabytes of memory the program may use.',
  }),
};
const TIME_MS = port('number', {
  better: 'lower',
  at_least: '0',
  description: 'The CPU time the program used, in milliseconds.',
});
const WALL_TIME_MS = port('number', {
  better: 'lower',
  at_least: '0',
  description: 'The real time the program took, in milliseconds.',
});
const MEMORY_KB = port('number', {
  better: 'lower',
  at_least: '0',
  description: 'The most memory the program used, in kilobytes.',
});

/**
 * exec as its `primitive.yaml` declares itself, its limits as the backend
 * lists them: a program compiled once and run under limits, programs side by
 * side, or a program compiled and run not at all, which the save uses to
 * check that an organiser's program compiles. The editor draws a step as the
 * first form holding every port it gives (`declared`), so a step given
 * `program` and `language` alone is drawn as the one form.
 */
const EXEC: Primitive = {
  ref: 'unicon/exec',
  name: 'exec',
  title: 'Run programs',
  description:
    'Compiles one program, or several linked by pipes, once, runs them under limits, and records how each ended and what each left in its outbox.',
  forms: {
    one: {
      description:
        'Compiles a program once, runs it under limits and records its outbox, time and memory.',
      outputs_from: 'manifest',
      limits: {
        time_ms: 5000,
        memory_mb: 1136,
        pids: 160,
        output_mb: 64,
        gpus: 0,
        gpu_memory_mb: 0,
      },
      limits_from: {
        time_ms: [
          raised({ input: 'cpu_time_limit' }, '2000', '3000'),
          raised({ input: 'wall_time_limit' }, '1000', '3000'),
        ],
        memory_mb: [raised({ input: 'memory_limit' }, '1', '256')],
      },
      inputs: { ...PROGRAM, ...RUN },
      outputs: {
        output: port('folder', {
          description:
            "The program's outbox, what it left in /box/out, with what it printed on standard output as stdout.",
        }),
        time_ms: TIME_MS,
        wall_time_ms: WALL_TIME_MS,
        memory_kb: MEMORY_KB,
        values_error: port('text', {
          optional: true,
          description:
            'Why the values a program given a manifest declares were not read, when it did not finish or one does not hold.',
        }),
        ended: port('outcome', {
          description: 'How the program ended.',
          outcomes: {
            finished: 'green',
            time_limit: 'amber',
            memory_limit: 'amber',
            output_limit: 'amber',
            crashed: 'red',
          },
        }),
        log: port('text', { description: 'What the compiler printed, up to 64 KB.' }),
        outcome: port('outcome', {
          reserved: true,
          description:
            'Whether the program finished cleanly within its limits, did not (ended says how), or its source did not compile, so nothing ran.',
          outcomes: { finished: 'green', unfinished: 'amber', compile_error: 'purple' },
        }),
      },
    },
    programs: {
      description:
        'Compiles programs once, runs them side by side, linked by pipes, each under its own limits, and records how each one ended.',
      outputs_from: 'programs',
      limits: {
        time_ms: 10000,
        memory_mb: 1136,
        pids: 1056,
        output_mb: 64,
        gpus: 0,
        gpu_memory_mb: 0,
      },
      limits_from: {
        time_ms: [
          raised({ max: 'programs.cpu_time_limit' }, '4000', '6000'),
          raised({ max: 'programs.wall_time_limit' }, '2000', '6000'),
        ],
        memory_mb: [raised({ sum: 'programs.memory_limit' }, '1', '1024')],
      },
      inputs: {
        programs: port('programs', {
          description:
            'The programs to run side by side, one to eight, by the names the step gives them.',
          inputs: {
            ...PROGRAM,
            ...RUN,
            stops_others: port('boolean', {
              optional: true,
              description: 'True to stop every other program when this one ends.',
            }),
          },
          outputs: {
            output: port('folder', {
              description:
                "The program's outbox, what it left in /box/out, with what it printed on standard output as stdout.",
            }),
            time_ms: TIME_MS,
            wall_time_ms: WALL_TIME_MS,
            memory_kb: MEMORY_KB,
            ended: port('outcome', {
              description: 'How the program ended, finished for a clean exit.',
              outcomes: {
                finished: 'green',
                time_limit: 'amber',
                memory_limit: 'amber',
                output_limit: 'amber',
                crashed: 'red',
              },
            }),
            signal: port('text', {
              optional: true,
              description: 'The signal that ended the program, such as SIGPIPE.',
            }),
            ended_at: port('number', {
              at_least: '0',
              description: 'When the program ended, in milliseconds from the start.',
            }),
            stopped_by: port('text', {
              optional: true,
              description:
                'What stopped the program, wall_clock or the name of the program whose ending stopped it.',
            }),
            log: port('text', {
              description: 'What the compiler printed for the program, up to 64 KB.',
            }),
            facts: port('file', {
              description:
                "The program's facts and the values it wrote, as one JSON file, for a verdict script to read.",
            }),
          },
        }),
        links: port('links', {
          optional: true,
          description:
            'The pipes between the programs, each "<from> -> <to>", the writer\'s file /pipes/to_<to> and the reader\'s /pipes/from_<from>.',
        }),
      },
      outputs: {
        outcome: port('outcome', {
          reserved: true,
          description:
            'Whether every program was started and measured, or a source did not compile.',
          outcomes: { finished: 'green', compile_error: 'purple' },
        }),
      },
    },
    build: {
      description:
        'Compiles a program and runs nothing, so saving a task can check that its programs compile.',
      outputs_from: null,
      limits: {
        time_ms: 1000,
        memory_mb: 1136,
        pids: 160,
        output_mb: 64,
        gpus: 0,
        gpu_memory_mb: 0,
      },
      limits_from: {},
      inputs: PROGRAM,
      outputs: {
        log: port('text', { description: 'What the compiler printed, up to 64 KB.' }),
        outcome: port('outcome', {
          reserved: true,
          description: 'Whether the source compiles.',
          outcomes: { finished: 'green', compile_error: 'purple' },
        }),
      },
    },
  },
};

export const PRIMITIVES: Primitive[] = [EXEC];

export const WORKFLOW_API = '/api/v1/workflows/kenny/tuned';

/** A workflow as the lists give it: kenny/tuned at v1, kenny's to edit. */
export function workflowItem(overrides: Partial<WorkflowItem> = {}): WorkflowItem {
  return {
    owner: 'kenny',
    name: 'tuned',
    description: '',
    versions: ['v1'],
    editable: true,
    yanked: {},
    ...overrides,
  };
}

/** A workflow's box as `GET .../versions/<version>/box` answers: no ports, nothing newer. */
export function workflowBox(overrides: Partial<WorkflowBox> = {}): WorkflowBox {
  return {
    inputs: [],
    outputs: [],
    newer_version: null,
    description: null,
    ...overrides,
  };
}

/** A box's port that takes or gives a file, nothing more said of it. */
export function filePort(name: string): BoxInput & BoxOutput {
  return {
    name,
    type: 'file',
    title: null,
    unit: null,
    at_least: null,
    at_most: null,
    better: null,
    optional: false,
    options: null,
    accepts: ['file'],
    kind: 'text',
    once: null,
    outcomes: null,
  };
}

/** What a save of the draft sends. */
type DraftSave = {
  request: Values;
  token: string | null;
  changes?: unknown[];
};

/**
 * The backend of a workflow page for kenny/tuned, which kenny may edit: its
 * draft's request, given as YAML, written by each save, the version check
 * answering with `problems` for whatever request it is sent, and every save
 * and version asked for kept for the test to read.
 */
export function workflowBackend(
  draft: string,
  options: {
    problems?: (
      values: Values,
    ) => { path: (string | number)[]; message: string; step?: string | null }[];
    /** What the check warns of when there are no problems. */
    warnings?: { path: (string | number)[]; message: string; step: string | null }[];
    /** The pipes the check says the links make. */
    pipes?: (values: Values) => {
      link: number;
      writer: string;
      reader: string;
      written: string;
      read: string;
    }[];
    versions?: string[];
    /** Making a version writes the draft's file again, which gives it a new token. */
    writtenAgain?: boolean;
  } = {},
) {
  const state = {
    values: valuesOf(draft),
    token: 'token-1',
    saves: [] as DraftSave[],
    versions: [...(options.versions ?? [])],
    /** How many times the version check has answered. */
    checks: 0,
  };
  const answer = (): WorkflowDraft => ({
    request: state.values,
    token: state.token,
    revision: null,
  });
  const page = () => workflowItem({ versions: state.versions });
  const handlers = [
    http.get(`${WORKFLOW_API}/tree`, () => HttpResponse.json([])),
    http.get(WORKFLOW_API, () => HttpResponse.json(page())),
    http.get(`${WORKFLOW_API}/draft`, () => HttpResponse.json(answer())),
    http.get('/api/v1/workflows', () =>
      HttpResponse.json([
        workflowItem({ versions: state.versions }),
        workflowItem({
          owner: 'unicon',
          name: 'classic',
          versions: ['v6'],
          editable: false,
        }),
      ]),
    ),
    http.get('/api/v1/primitives', () => HttpResponse.json(PRIMITIVES)),
    http.get('/api/v1/workflows/:owner/:name/versions/:version/box', () =>
      HttpResponse.json(workflowBox()),
    ),
    http.post('/api/v1/workflows/check', async ({ request }) => {
      const body = (await request.json()) as { request: Values };
      state.checks += 1;
      return HttpResponse.json({
        problems: options.problems?.(body.request) ?? [],
        warnings: options.warnings ?? [],
        pipes: options.pipes?.(body.request) ?? [],
      });
    }),
    http.put(`${WORKFLOW_API}/draft`, async ({ request }) => {
      const body = (await request.json()) as DraftSave;
      state.saves.push(body);
      if (body.token !== state.token)
        return problem(409, 'conflict', {
          detail:
            'The workflow kenny/tuned has changed since you opened it. Reload it, then make your changes again.',
        });
      state.values = body.request;
      state.token = `token-${String(state.saves.length + 1)}`;
      return HttpResponse.json(answer());
    }),
    http.post(`${WORKFLOW_API}/versions`, async ({ request }) => {
      const { version } = (await request.json()) as { version: string };
      if (!/^v[1-9][0-9]*$/.test(version))
        return problem(422, 'invalid_name', {
          detail: `'${version}' cannot name a version: a version is v and a whole number from 1, with no leading zero, such as v1, v2 or v10`,
        });
      const found = options.problems?.(state.values) ?? [];
      if (found.length > 0)
        return problem(422, 'invalid_definition', { errors: found });
      if (state.versions.includes(version))
        return problem(409, 'conflict', {
          detail: `kenny/tuned already has a version ${version}. Choose another version.`,
        });
      state.versions.push(version);
      if (options.writtenAgain === true) state.token = `token-of-${version}`;
      return HttpResponse.json({ version }, { status: 201 });
    }),
  ];
  return { state, handlers };
}
