import { isRecord } from '../forms/values';

/**
 * A workflow as the editor reads its request (SIMPLER-CORE.md
 * section 7): the inputs it declares, the steps in order with what each port
 * is given, the links between steps, and what one run gives, its outputs. The reading is
 * forgiving, since the page draws a draft with problems as well as a good
 * one: a key of the wrong shape is skipped and the check says why, never the
 * reader.
 */

export type ValueType = 'text' | 'number' | 'boolean' | 'enum' | 'file' | 'folder';

export const VALUE_TYPES: ValueType[] = [
  'text',
  'number',
  'boolean',
  'enum',
  'file',
  'folder',
];

/** One `${{ ... }}`: an input, a file of the workflow, or a step's output. */
export type Ref =
  | { kind: 'inputs'; name: string }
  | { kind: 'workflow'; name: string }
  | { kind: 'steps'; name: string; output: string };

/**
 * What a port is given. `wire` is a whole reference, drawn as a wire;
 * `literal` a number, a boolean or a string; `mapping` a set of named values,
 * such as `named_files`; `list` an ordered set of values; `invalid` anything
 * else.
 */
export type WithValue =
  | { kind: 'wire'; ref: Ref }
  | { kind: 'literal'; value: string | number | boolean }
  | { kind: 'mapping'; entries: { name: string; value: WithValue }[] }
  | { kind: 'list'; items: WithValue[] }
  | { kind: 'invalid'; raw: unknown };

export type InputDecl = {
  id: string;
  type: string;
  options: string[] | null;
  optional: boolean;
  /** What the task's form names it, a line of help and its unit (#434); null when not given. */
  title: string | null;
  help: string | null;
  unit: string | null;
};

type Step = {
  id: string;
  use: string;
  with: Record<string, WithValue>;
  /** Named in one of the workflow's links. */
  linked: boolean;
};

/** One of `links:`, `from -> to`, or both ways; null when it does not read as one. */
export type Link = { from: string; to: string; both: boolean } | null;

export type OutputEntry = {
  name: string;
  /** The output it reads, or null when `from` is not one reference. */
  from: Ref | null;
  /**
   * What pages name the value, "Run time", and what it is counted in, "ms"
   * (M58); null when not given, and the value is then named by its key.
   */
  title: string | null;
  unit: string | null;
  /** Written as a bare reference rather than a mapping. */
  short: boolean;
};

export type Workflow = {
  /** What the workflow says it does, or null when it says nothing. */
  description: string | null;
  inputs: InputDecl[];
  steps: Step[];
  /** In the order of `links:`, so an edit lands on the one drawn. */
  links: Link[];
  outputs: OutputEntry[];
};

const WHOLE = /^\s*\$\{\{\s*([^{}]*?)\s*\}\}\s*$/;
const LINK = /^(\S+) (->|<->) (\S+)$/;

/** A link as the request writes it. */
export function linkText(link: NonNullable<Link>): string {
  return `${link.from} ${link.both ? '<->' : '->'} ${link.to}`;
}

function linkOf(raw: unknown): Link {
  const found = typeof raw === 'string' ? LINK.exec(raw) : null;
  if (found === null) return null;
  const [, from = '', arrow, to = ''] = found;
  return { from, to, both: arrow === '<->' };
}

/** The reference inside `${{ ... }}`, or null when it is not one. */
function parseRef(expression: string): Ref | null {
  const parts = expression.split('.');
  const [head, name, output] = parts;
  if (head === 'inputs' && name && parts.length === 2) return { kind: 'inputs', name };
  if (head === 'workflow' && parts.length >= 2)
    return { kind: 'workflow', name: parts.slice(1).join('.') };
  if (head === 'steps' && name && output)
    return { kind: 'steps', name, output: parts.slice(2).join('.') };
  return null;
}

/** A reference as the request writes it. */
export function refText(ref: Ref): string {
  if (ref.kind === 'steps') return `\${{ steps.${ref.name}.${ref.output} }}`;
  if (ref.kind === 'workflow') return `\${{ workflow.${ref.name} }}`;
  return `\${{ inputs.${ref.name} }}`;
}

/** A reference as the page names it, without the braces. */
export function refLabel(ref: Ref): string {
  if (ref.kind === 'steps') return `${ref.name}.${ref.output}`;
  if (ref.kind === 'workflow') return ref.name;
  return `inputs.${ref.name}`;
}

export function sameRef(a: Ref, b: Ref): boolean {
  return refText(a) === refText(b);
}

/** The one reference `text` is exactly, or null when it is anything else. */
export function wholeRef(text: string): Ref | null {
  const found = WHOLE.exec(text);
  return found?.[1] !== undefined ? parseRef(found[1]) : null;
}

/** What a port is given, read from its value in the request. */
function withValue(raw: unknown): WithValue {
  if (typeof raw === 'number' || typeof raw === 'boolean')
    return { kind: 'literal', value: raw };
  if (Array.isArray(raw))
    return { kind: 'list', items: raw.map((item) => withValue(item)) };
  if (isRecord(raw))
    return {
      kind: 'mapping',
      entries: Object.entries(raw).map(([name, value]) => ({
        name,
        value: withValue(value),
      })),
    };
  if (typeof raw !== 'string') return { kind: 'invalid', raw };
  const whole = wholeRef(raw);
  return whole !== null
    ? { kind: 'wire', ref: whole }
    : { kind: 'literal', value: raw };
}

/** The references a port's value reads, including those inside a mapping or a list. */
export function refsOf(value: WithValue): Ref[] {
  if (value.kind === 'wire') return [value.ref];
  if (value.kind === 'mapping')
    return value.entries.flatMap((entry) => refsOf(entry.value));
  if (value.kind === 'list') return value.items.flatMap((item) => refsOf(item));
  return [];
}

/** The references drawn as wires: a whole reference, including inside a mapping or a list. */
export function wireRefs(value: WithValue): Ref[] {
  if (value.kind === 'wire') return [value.ref];
  if (value.kind === 'mapping')
    return value.entries.flatMap((entry) => wireRefs(entry.value));
  if (value.kind === 'list') return value.items.flatMap((item) => wireRefs(item));
  return [];
}

function text(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function strings(value: unknown): string[] | null {
  return Array.isArray(value) && value.every((item) => typeof item === 'string')
    ? value
    : null;
}

/** A declaration written short (`time_limit: number`) or as a mapping. */
function declaration(raw: unknown): Record<string, unknown> {
  if (typeof raw === 'string') return { type: raw };
  return isRecord(raw) ? raw : {};
}

function inputOf(id: string, raw: unknown): InputDecl {
  const found = declaration(raw);
  return {
    id,
    type: text(found.type) ?? '',
    options: strings(found.options),
    optional: found.optional === true,
    title: text(found.title),
    help: text(found.help),
    unit: text(found.unit),
  };
}

function entryOf(name: string, raw: unknown): OutputEntry {
  if (typeof raw === 'string') {
    return {
      name,
      from: wholeRef(raw),
      title: null,
      unit: null,
      short: true,
    };
  }
  const found = isRecord(raw) ? raw : {};
  const from = text(found.from);
  return {
    name,
    from: from !== null ? wholeRef(from) : null,
    title: text(found.title),
    unit: text(found.unit),
    short: false,
  };
}

/**
 * A step as the request holds it. One that is not a mapping, or has no id, is
 * kept with an empty id, so every step stands at its own place in `steps:`
 * and an edit or a problem at `steps[n]` lands on the box drawn for it.
 */
function stepOf(raw: unknown, linked: ReadonlySet<string>): Step {
  if (!isRecord(raw)) return { id: '', use: '', with: {}, linked: false };
  const id = text(raw.id) ?? '';
  const given = isRecord(raw.with) ? raw.with : {};
  return {
    id,
    use: text(raw.use) ?? '',
    with: Object.fromEntries(
      Object.entries(given).map(([port, value]) => [port, withValue(value)]),
    ),
    linked: id !== '' && linked.has(id),
  };
}

/** The workflow a request holds, as far as it can be read. */
export function readWorkflow(file: unknown): Workflow {
  const top = isRecord(file) ? file : {};
  const inputs = isRecord(top.inputs) ? top.inputs : {};
  const listed = isRecord(top.outputs) ? top.outputs : {};
  const said = typeof top.description === 'string' ? top.description.trim() : '';
  const links = (Array.isArray(top.links) ? top.links : []).map(linkOf);
  const linked = new Set(
    links.flatMap((link) => (link === null ? [] : [link.from, link.to])),
  );
  return {
    description: said === '' ? null : said,
    inputs: Object.entries(inputs).map(([id, raw]) => inputOf(id, raw)),
    steps: (Array.isArray(top.steps) ? top.steps : []).map((step) =>
      stepOf(step, linked),
    ),
    links,
    outputs: Object.entries(listed).map(([name, raw]) => entryOf(name, raw)),
  };
}
