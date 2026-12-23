import type { Catalogue } from '@/api/schema';
import { blocksIn } from './catalogue';

/**
 * A formula's line as the editor colours it and offers what fits at the
 * cursor: cut into pieces, never failing on a half-typed line. Reading the
 * line into its tree, checking it and saying it in words is the server's
 * (`POST /formulas/check`); this only looks at the letters.
 */

/** Where a piece sits in the line, as string offsets. */
export type Span = { from: number; to: number };

/** A task's values, or a leaderboard's columns. */
export type Where = 'task' | 'leaderboard';

export type FormulaScope = {
  where: Where;
  /** Names read as they are: a task's values, a leaderboard's columns. */
  names: readonly string[];
  /** `group.column` or `task.value`, read inside a fold or a pick. */
  each: readonly string[];
  /** A task's groups, or a leaderboard's tasks. */
  sets: readonly string[];
  /** The actual run names in each group, for its tile's count and explanation. */
  members?: Readonly<Record<string, readonly string[]>>;
  /** Names that hold a picked run or submission rather than a number. */
  picks?: readonly string[];
  /** Other leaderboards a column may read. */
  leaderboards?: readonly string[];
  /** The columns of each of `leaderboards`, when known. */
  leaderboardColumns?: Readonly<Record<string, readonly string[]>>;
  /** The names among `names` and `each` that are text. */
  texts?: readonly string[];
  /** What `.` reads on a pick. */
  fields?: Readonly<Record<string, 'number' | 'text'>>;
  /** What each name is, in words. */
  about?: Readonly<Record<string, string>>;
  /**
   * The real name of each name above that a formula writes otherwise, each
   * `-` as `_`. A pair `a.b` is keyed whole.
   */
  real?: Readonly<Record<string, string>>;
};

type BlockForm = Catalogue['blocks'][number]['forms'][number];

function idStart(char: string): boolean {
  return (char >= 'A' && char <= 'Z') || (char >= 'a' && char <= 'z') || char === '_';
}

function idPart(char: string): boolean {
  return idStart(char) || digit(char);
}

function digit(char: string): boolean {
  return char >= '0' && char <= '9';
}

/**
 * Where the text opened by the `"` at `open` closes, past each `\"` and
 * `\\` in it, which stand for a `"` and a `\`; -1 when it never does.
 */
function textEnd(source: string, open: number): number {
  for (let i = open + 1; i < source.length; i += 1) {
    if (source[i] === '\\' && (source[i + 1] === '"' || source[i + 1] === '\\')) i += 1;
    else if (source[i] === '"') return i;
  }
  return -1;
}

/** Where the text that closes at the `"` at `close` opens, read back past each `\"`. */
function textStart(source: string, close: number): number {
  let i = close - 1;
  while (i >= 0 && !(source[i] === '"' && source[i - 1] !== '\\')) i -= 1;
  return i;
}

/** Where the characters from `start` stop being ones that `belong`. */
function endOf(source: string, start: number, belong: (char: string) => boolean) {
  let end = start;
  for (let char = source[end]; char !== undefined && belong(char); char = source[end])
    end += 1;
  return end;
}

function blank(char: string): boolean {
  return char === ' ' || char === '\t';
}

function nameEnd(source: string, start: number): number {
  let end = endOf(source, start, idPart);
  while (source[end] === '.' && idStart(source[end + 1] ?? ''))
    end = endOf(source, end + 1, idPart);
  return end;
}

function fieldAt(source: string, i: number): boolean {
  return source[i] === '.' && source[i - 1] === ')' && idStart(source[i + 1] ?? '');
}

/** The forms of the block `name` a formula at `where` may use. */
export function formsFor(
  catalogue: Catalogue,
  name: string,
  where: Where,
): BlockForm[] {
  return blocksIn(catalogue, where).find((block) => block.name === name)?.forms ?? [];
}

export type PieceKind =
  | 'value'
  | 'text-value'
  | 'each'
  | 'set'
  | 'block'
  | 'field'
  | 'number'
  | 'text'
  | 'hole'
  | 'symbol'
  | 'unknown'
  | 'space';

export type Piece = Span & { kind: PieceKind; text: string };

export function piecesOf(
  source: string,
  scope: FormulaScope,
  catalogue: Catalogue,
): Piece[] {
  const out: Piece[] = [];
  const texts = new Set(scope.texts ?? []);
  const blocks = new Set(blocksIn(catalogue, scope.where).map((block) => block.name));
  const kindOf = (name: string, call: boolean): PieceKind => {
    if (name === 'and' || name === 'or' || name === 'not') return 'symbol';
    if (call) return blocks.has(name) ? 'block' : 'unknown';
    if (scope.sets.includes(name)) return 'set';
    const known = scope.each.includes(name)
      ? 'each'
      : scope.names.includes(name)
        ? 'value'
        : 'unknown';
    return known !== 'unknown' && texts.has(name) ? 'text-value' : known;
  };
  let i = 0;
  const push = (to: number, kind: PieceKind) => {
    out.push({ from: i, to, kind, text: source.slice(i, to) });
    i = to;
  };
  while (i < source.length) {
    const char = source[i] ?? '';
    if (blank(char)) push(endOf(source, i, blank), 'space');
    else if (char === '"') {
      const close = textEnd(source, i);
      push(close < 0 ? source.length : close + 1, 'text');
    } else if (digit(char))
      push(
        endOf(source, i, (next) => digit(next) || next === '.'),
        'number',
      );
    else if (char === '?') push(i + 1, 'hole');
    else if (fieldAt(source, i)) push(nameEnd(source, i + 1), 'field');
    else if (idStart(char)) {
      const end = nameEnd(source, i);
      const after = source[endOf(source, end, blank)];
      push(end, kindOf(source.slice(i, end), after === '('));
    } else push(i + 1, 'symbol');
  }
  return out;
}

export type Context = {
  from: number;
  typed: string;
  want: 'set' | 'field' | 'value';
  each: boolean;
  /** The block the cursor sits in, and which input, when it is inside a call. */
  call?: { block: string; input: string };
};

/**
 * What the block whose `(` is at `open` takes as its input number `index`;
 * null for a bracket of no block, or for one input too many.
 */
function inputAt(
  source: string,
  open: number,
  index: number,
  where: Where,
  catalogue: Catalogue,
) {
  const block = /([A-Za-z_][A-Za-z0-9_]*)\s*$/.exec(source.slice(0, open))?.[1] ?? '';
  const form = formsFor(catalogue, block, where).find(
    (item) => Object.keys(item.inputs).length > index,
  );
  const [name, input] = Object.entries(form?.inputs ?? {})[index] ?? [];
  if (name === undefined || input === undefined) return null;
  // `sum(small.score)` leaves the runs out, so its first input is `of`.
  if (index === 0 && form?.inputs.of?.per_run === true)
    return { call: { block, input: 'of' }, set: false, each: true };
  return {
    call: { block, input: name },
    set: input.kind === 'runs' || input.kind === 'results',
    each: input.per_run,
  };
}

/** What fits where the cursor is, read back from it through each bracket still open. */
export function contextAt(
  source: string,
  cursor: number,
  scope: FormulaScope,
  catalogue: Catalogue,
): Context {
  const typed = /[A-Za-z_][A-Za-z0-9_.]*$/.exec(source.slice(0, cursor))?.[0] ?? '';
  const from = cursor - typed.length;
  if (source[from - 1] === '.' && source[from - 2] === ')')
    return { from, typed, want: 'field', each: false };
  const inputs: ReturnType<typeof inputAt>[] = [];
  let depth = 0;
  let index = 0;
  for (let i = from - 1; i >= 0; i -= 1) {
    const char = source[i];
    if (char === '"') i = Math.max(0, textStart(source, i));
    else if (char === ')') depth += 1;
    else if (char === ',' && depth === 0) index += 1;
    else if (char === '(') {
      if (depth > 0) {
        depth -= 1;
        continue;
      }
      inputs.push(inputAt(source, i, index, scope.where, catalogue));
      index = 0;
    }
  }
  const innermost = inputs[0];
  return {
    from,
    typed,
    want: innermost?.set === true ? 'set' : 'value',
    each: inputs.some((input) => input?.each === true),
    call: innermost?.call,
  };
}

/**
 * The line with each piece that names the value `from` written `to`, as
 * when the value is renamed: a group's column, a pick's field or a text
 * that happen to read `from` are left as they are.
 */
export function renamedLine(
  source: string,
  from: string,
  to: string,
  where: Where,
  catalogue: Catalogue,
): string {
  const scope: FormulaScope = { where, names: [from], each: [], sets: [] };
  return piecesOf(source, scope, catalogue)
    .map((piece) =>
      (piece.kind === 'value' || piece.kind === 'text-value') && piece.text === from
        ? to
        : piece.text,
    )
    .join('');
}
