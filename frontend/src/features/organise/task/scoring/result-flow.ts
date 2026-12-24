import type { BoxOutput } from '@/api/schema';
import { counted } from '@/lib/counted';
import {
  RESULT_ROW,
  type GraphBox,
  type GraphPort,
  type GraphWire,
} from '../../flow/graph';
import type { FormulaAnswer } from '../../formula/check';
import { sourcesOf } from '../../formula/flow';
import { inParts } from '../input-parts';
import type { TaskValues } from '../task-values';
import { FACTS, type Column } from './formula-scope';
import { inGroup, type RunRow } from './groups';
import { MOMENTS, momentsOf, type Moment, type Show } from './show';
import type { ShowRow } from './ShowPicker';

/** What pages call the fact that a submission compiled. */
const COMPILED = FACTS.find((fact) => fact.name === 'compiled')?.title ?? 'compiled';

/** What the grid has a row for, section by section, from the task and its workflow. */
export function showRows(
  values: TaskValues,
  titles: ReadonlyMap<string, string>,
  box: readonly BoxOutput[] | undefined,
  repeated: readonly string[],
): { values: ShowRow[]; settings: ShowRow[]; outputs: ShowRow[]; fields: ShowRow[] } {
  const contestant = new Set(inParts(values.inputs).map((input) => input.id));
  const output = (each: BoxOutput): ShowRow => ({
    name: each.name,
    label: `${each.title ?? each.name}${each.unit === null ? '' : ` (${each.unit})`}`,
  });
  // With nothing repeated the box cannot be told so, and says null: every
  // step is then done once, as the planner classes them.
  const once = (each: BoxOutput) => each.once ?? repeated.length === 0;
  return {
    values: values.scoreValues
      .filter((value) => value.name.trim() !== '')
      .map((value) => ({ name: value.name, label: value.name })),
    settings: values.inputs
      .filter(
        (input) =>
          input.kind === 'value' &&
          input.give !== 'per-run' &&
          input.give !== 'contestant' &&
          input.value !== '',
      )
      .map((input) => ({
        name: input.id,
        label: titles.get(input.id) ?? input.id,
      })),
    outputs: [
      ...(box ?? []).filter(once).map(output),
      { name: 'compiled', label: COMPILED },
    ],
    fields: [
      ...repeated
        .filter((name) => !contestant.has(name))
        .map((name) => ({ name, label: titles.get(name) ?? name })),
      ...(box ?? []).filter((each) => !once(each)).map(output),
    ],
  };
}

/** When a part is shown, in words, as the grid's columns name the moments. */
function momentWords(moments: readonly Moment[]): string {
  if (moments.includes('always')) return 'Always';
  if (moments.length === 0) return 'Not shown';
  return moments.length === 2
    ? 'After the deadline or release'
    : (MOMENTS.find((moment) => moment.value === moments[0])?.label ?? 'Not shown');
}

function shownHint(moments: readonly Moment[]): GraphPort['shown'] {
  return moments.includes('always') ? 'always' : moments.length > 0 ? 'later' : 'never';
}

function entryMoments(show: Show, of: string): Moment[] {
  return MOMENTS.filter(({ value }) =>
    show[value].runs.some((entry) => entry.of === of && entry.fields.length > 0),
  ).map(({ value }) => value);
}

export function flowBoxes({
  values,
  rows,
  answers,
  troubles,
  columns,
  shown: grid,
}: {
  values: TaskValues;
  rows: RunRow[];
  answers: ReadonlyMap<string, FormulaAnswer>;
  troubles: Map<string, string>;
  columns: Column[];
  shown: ReturnType<typeof showRows>;
}): GraphBox[] {
  const boxes: GraphBox[] = [
    {
      id: 'runs',
      title: 'Runs',
      role: 'input',
      kind: counted(rows.length, 'run'),
      stacked: true,
      ports: [{ name: 'runs', side: 'out' }],
    },
  ];
  const groups = [...values.scoreGroups.map((group) => group.name), 'all'];
  for (const name of groups) {
    boxes.push({
      id: `g:${name}`,
      title: name,
      kind: 'group',
      stacked: true,
      ports: [
        { name: 'runs', side: 'in' },
        { name, side: 'out' },
      ],
    });
  }
  const known = new Set([
    ...values.scoreGroups.map((group) => group.name),
    'all',
    ...values.scoreValues.map((value) => value.name),
    ...FACTS.map((fact) => fact.name),
  ]);
  for (const value of values.scoreValues) {
    const answer = answers.get(value.key);
    const problem = troubles.get(value.key) ?? answer?.problems[0]?.text;
    const sources = sourcesOf(answer?.names ?? [], known).filter(
      (name) => name !== value.name,
    );
    boxes.push({
      id: `v:${value.key}`,
      title: value.name,
      least: 2,
      // Nothing is said of what it gives until the server has checked it.
      kind: valueKind(answer, problem),
      description: answer?.words ?? (value.text || 'No formula yet'),
      warn: problem,
      ports: [
        ...sources.map((name) => ({ name, side: 'in' as const })),
        { name: value.name, side: 'out' as const },
      ],
    });
  }
  const { show } = values;
  const named = (kind: 'values' | 'inputs' | 'outputs', name: string) => {
    const moments = momentsOf(show, kind, name);
    return { when: momentWords(moments), shown: shownHint(moments) };
  };
  // What each run reports, which every group's runs give.
  const parts = columns.map(
    (column) =>
      `${column.title ?? column.name}${column.unit === null ? '' : ` (${column.unit})`}`,
  );
  const entry = (of: string, label: string, kind: string): GraphPort => {
    const moments = entryMoments(show, of);
    return {
      name: `group:${of}`,
      label,
      side: 'in',
      kind,
      when: momentWords(moments),
      shown: shownHint(moments),
      rows: tagRows(parts),
      parts,
    };
  };
  // Each kind of part under its heading, a heading only over parts there
  // are; the first names the columns.
  const sections: { key: string; label: string; parts: GraphPort[] }[] = [
    {
      key: 'values',
      label: 'Values',
      parts: values.scoreValues.map((value) => ({
        name: `value:${value.name}`,
        label: value.name,
        side: 'in' as const,
        kind: valueKind(answers.get(value.key), troubles.get(value.key)),
        ...named('values', value.name),
      })),
    },
    {
      key: 'groups',
      label: 'Groups',
      parts: [
        ...[
          ...values.scoreGroups,
          { key: 'all', name: 'all', picks: {}, none: false },
        ].map((group) =>
          entry(
            group.name,
            group.name,
            counted(rows.filter((row) => inGroup(row, group)).length, 'run'),
          ),
        ),
      ],
    },
    {
      key: 'inputs',
      label: 'Shared inputs',
      parts: grid.settings.map((setting) => ({
        name: `input:${setting.name}`,
        label: setting.label,
        side: 'in' as const,
        pin: false,
        ...named('inputs', setting.name),
      })),
    },
    {
      key: 'once',
      label: 'Once outputs',
      parts: grid.outputs.map((output) => ({
        name: `output:${output.name}`,
        label: output.label,
        side: 'in' as const,
        pin: false,
        kind: columns.find((column) => column.name === output.name)?.kind,
        ...named('outputs', output.name),
      })),
    },
  ];
  const ports: GraphPort[] = [
    ...sections
      .filter((section) => section.parts.length > 0)
      .flatMap((section, index): GraphPort[] => [
        {
          name: `heading:${section.key}`,
          label: section.label,
          side: 'in',
          heading: true,
          ...(index === 0 ? { kind: 'Kind', when: 'Shown' } : {}),
        },
        ...section.parts,
      ]),
    {
      name: 'footer',
      label: '',
      detail: 'Organisers and leaderboards can still read parts marked Not shown.',
      side: 'in',
      pin: false,
      rows: 2,
    },
  ];
  boxes.push({
    id: 'result',
    title: 'Result',
    role: 'output',
    kind: 'what the contestant gets',
    description: 'Each part of the result, and when the contestant sees it.',
    wide: 320,
    open: true,
    rowHeight: RESULT_ROW,
    ports,
  });
  return boxes;
}

/** What a value gives on the graph: blank until the server has checked its line. */
function valueKind(
  answer: FormulaAnswer | undefined,
  problem: string | undefined,
): string {
  if (problem === undefined && answer === undefined) return '';
  return problem === undefined &&
    answer?.problems.length === 0 &&
    (answer.kind === 'number' || answer.kind === 'text')
    ? answer.kind
    : 'to fix';
}

/**
 * How many Result rows a row with these tags takes: its line, then the tags
 * packed into lines across the box, about 5.6 px a letter at their size,
 * at most three lines: past that the tags scroll inside the row.
 */
function tagRows(parts: string[]): number {
  const room = 320 - 2 - 20;
  let lines = parts.length > 0 ? 1 : 0;
  let used = 0;
  for (const part of parts) {
    const width = part.length * 5.6 + 12;
    if (used > 0 && used + 4 + width > room) {
      lines += 1;
      used = width;
    } else used += (used > 0 ? 4 : 0) + width;
  }
  lines = Math.min(lines, 3);
  const height = 8 + 20 + (lines > 0 ? 4 + lines * 16 + (lines - 1) * 4 : 0);
  return Math.max(1, Math.ceil(height / RESULT_ROW));
}

export function flowWires(
  values: TaskValues,
  answers: ReadonlyMap<string, FormulaAnswer>,
): GraphWire[] {
  const wires: GraphWire[] = [];
  for (const group of [...values.scoreGroups.map((item) => item.name), 'all']) {
    wires.push({ from: 'runs', fromPort: 'runs', to: `g:${group}`, toPort: 'runs' });
  }
  const names = new Set([
    ...values.scoreGroups.map((group) => group.name),
    'all',
    ...values.scoreValues.map((item) => item.name),
    ...FACTS.map((fact) => fact.name),
  ]);
  for (const value of values.scoreValues) {
    for (const name of sourcesOf(answers.get(value.key)?.names ?? [], names)) {
      if (name === value.name) continue;
      const owned = values.scoreValues.find((item) => item.name === name);
      const from =
        owned !== undefined
          ? `v:${owned.key}`
          : values.scoreGroups.some((group) => group.name === name) || name === 'all'
            ? `g:${name}`
            : null;
      if (from !== null)
        wires.push({ from, fromPort: name, to: `v:${value.key}`, toPort: name });
    }
    wires.push({
      from: `v:${value.key}`,
      fromPort: value.name,
      to: 'result',
      toPort: `value:${value.name}`,
    });
  }
  for (const group of [...values.scoreGroups.map((group) => group.name), 'all']) {
    wires.push({
      from: `g:${group}`,
      fromPort: group,
      to: 'result',
      toPort: `group:${group}`,
    });
  }
  return wires;
}
