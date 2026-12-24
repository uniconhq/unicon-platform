import { formatExact } from '@/lib/exact';
import { listed } from '@/lib/listed';
import { counted } from '@/lib/counted';
import type { Box } from './graph/layout';
import type { Ref, OutputEntry, Workflow } from './model';
import type { SteppedPrimitive } from './primitives';

/**
 * How the workflow editor names what a workflow holds, in words rather than
 * in the file's keys. What the author never acts on (a primitive's outcome)
 * has no word here.
 */

export function primitiveTitle(
  primitive: Pick<SteppedPrimitive, 'title' | 'name'>,
): string {
  return primitive.title ?? primitive.name;
}

const LIMIT_WORDS: Record<string, string> = {
  time_ms: 'time',
  memory_mb: 'memory',
  pids: 'process',
  output_mb: 'output',
  gpus: 'GPU',
  gpu_memory_mb: 'GPU memory',
};

/** "sets the time limit" for a port a primitive raises its time limits from. */
function limitWords(primitive: SteppedPrimitive, port: string): string | null {
  const limits = [
    ...new Set(
      Object.entries(primitive.limits_from)
        .filter(([, sources]) => sources.some((source) => source.input === port))
        .map(([limit]) => LIMIT_WORDS[limit] ?? limit),
    ),
  ];
  if (limits.length === 0) return null;
  if (limits.length === 1) return `sets the ${limits[0] ?? ''} limit`;
  return `sets the ${listed(limits)} limits`;
}

export function portMarks(primitive: SteppedPrimitive, port: string): string[] {
  const decl = primitive.inputs[port];
  return [
    decl?.runs ? 'runs this as a program' : null,
    limitWords(primitive, port),
  ].filter((mark): mark is string => mark !== null);
}

export function entryMarks(entry: OutputEntry): string[] {
  return entry.unit === null ? [] : [entry.unit];
}

/** Where a value comes from, as a wire's label and a menu say it: "time_ms from run". */
export function refWords(ref: Ref): string {
  if (ref.kind === 'steps') return `${ref.output} from ${ref.name}`;
  if (ref.kind === 'inputs') return `${ref.name} from the inputs`;
  return `the workflow’s ${ref.name}`;
}

const TYPE_WORDS: Record<string, string> = {
  text: 'Text',
  number: 'Number',
  boolean: 'Boolean',
  enum: 'Selection',
  file: 'File',
  folder: 'Folder',
};

export function typeWords(type: string): string {
  return TYPE_WORDS[type] ?? type;
}

const TYPE_ARTICLES: Record<string, string> = {
  text: 'text',
  number: 'a number',
  boolean: 'true or false',
  enum: 'one of a list',
  file: 'a file',
  folder: 'a folder',
  outcome: 'an outcome',
  named_files: 'named files',
};

export function typeArticle(type: string): string {
  return TYPE_ARTICLES[type] ?? type;
}

export function fileType(path: string): 'file' | 'folder' {
  return path.endsWith('/') ? 'folder' : 'file';
}

/** What a closed step's box says it needs and gives: "needs source, language · gives program". */
export function needsWords(inputs: string[], outputs: string[]): string {
  return [
    inputs.length === 0 ? null : `needs ${inputs.join(', ')}`,
    outputs.length === 0 ? null : `gives ${outputs.join(', ')}`,
  ]
    .filter((part) => part !== null)
    .join(' · ');
}

export function boxName(box: Box, workflow: Workflow): string {
  if (box.kind === 'step' && box.step !== null)
    return `Step ${workflow.steps[box.step]?.id || '(no name)'}`;
  if (box.kind === 'input') return `Input ${box.right[0] ?? ''}`;
  if (box.kind === 'file') return `Workflow file ${box.right[0] ?? ''}`;
  return 'Outputs';
}

export function readersWords(readers: string[]): string {
  if (readers.length === 0) return 'Read by nothing yet';
  if (readers.length === 1) return `Read by ${readers[0] ?? ''}`;
  return `Read by ${listed(readers)}`;
}

function seconds(ms: number): string {
  const taken = Math.round(ms) / 1000;
  return `${formatExact(String(taken))} ${taken === 1 ? 'second' : 'seconds'}`;
}

function megabytes(mb: number): string {
  return mb >= 1024 && mb % 1024 === 0 ? `${String(mb / 1024)} GB` : `${String(mb)} MB`;
}

/** What each limit a primitive takes is, after "up to". */
function limitParts(limits: Record<string, number>): string[] {
  const {
    time_ms: time,
    memory_mb,
    pids,
    output_mb,
    gpus,
    gpu_memory_mb,
    ...rest
  } = limits;
  return [
    time === undefined ? null : `up to ${seconds(time)}`,
    memory_mb === undefined ? null : `${megabytes(memory_mb)} of memory`,
    pids === undefined ? null : counted(pids, 'process', 'processes'),
    output_mb === undefined ? null : `${megabytes(output_mb)} of output`,
    gpus === undefined || gpus === 0 ? null : counted(gpus, 'GPU'),
    gpu_memory_mb === undefined || gpu_memory_mb === 0
      ? null
      : `${megabytes(gpu_memory_mb)} of GPU memory`,
    ...Object.entries(rest).map(([limit, amount]) => `${String(amount)} ${limit}`),
  ].filter((part): part is string => part !== null);
}

/**
 * Where a port a limit grows from takes its value: "the Time limit input"
 * for a workflow input, named by its title; "what its time_limit is given"
 * otherwise. Whether the task or the contestant fills the input is the task's
 * to say, so the workflow's words name only the input.
 */
function sourceWords(
  step: Workflow['steps'][number] | undefined,
  workflow: Workflow,
  port: string,
): string {
  const value = step?.with[port];
  if (value?.kind === 'wire' && value.ref.kind === 'inputs') {
    const name = value.ref.name;
    const input = workflow.inputs.find((found) => found.id === name);
    return `the ${input?.title ?? name} input`;
  }
  return `what its ${port} is given`;
}

/**
 * What a step's container gets each time it runs, in plain words; null when
 * the primitive gives no limits. A step runs the contestant's program when
 * its primitive runs what arrives at a port (`runs`) and raises its limits
 * from what it is given (`limits_from`), as Run program does to fit the
 * Time limit input: the program then runs inside it within those. Compile
 * runs what arrives too, but takes nothing from the task, so its limits are
 * its own.
 */
export function limitsWords(
  primitive: SteppedPrimitive,
  step: Workflow['steps'][number] | undefined,
  workflow: Workflow,
): { gets: string; whose: string } | null {
  const parts = limitParts(primitive.limits);
  if (parts.length === 0) return null;
  const raised = new Map<string, Set<string>>();
  for (const [limit, sources] of Object.entries(primitive.limits_from)) {
    const word = LIMIT_WORDS[limit] ?? limit;
    for (const source of sources) {
      if (source.input === null) continue;
      const from = raised.get(word) ?? new Set();
      raised.set(word, from.add(sourceWords(step, workflow, source.input)));
    }
  }
  const grows = [...raised].map(([word, from], at) =>
    at === 0
      ? `its ${word} grows with ${listed([...from])}`
      : `its ${word} with ${listed([...from])}`,
  );
  const gets = `What this step gets each time it runs: ${parts.join(', ')}${
    grows.length === 0 ? '' : `; ${listed(grows)}`
  }.`;
  const runsProgram =
    raised.size > 0 &&
    Object.values(primitive.inputs).some((port) => port.runs === true);
  const sources = [...new Set([...raised.values()].flatMap((from) => [...from]))];
  return {
    gets,
    whose: runsProgram
      ? `The contestant’s program runs inside it, within ${listed(sources)}.`
      : 'These are the step’s own limits, not the contestant’s program’s.',
  };
}
