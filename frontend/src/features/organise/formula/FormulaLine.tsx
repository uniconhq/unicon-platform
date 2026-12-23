import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  autocompletion,
  closeCompletion,
  startCompletion,
  type Completion,
  type CompletionContext,
  type CompletionResult,
  type CompletionSection,
} from '@codemirror/autocomplete';
import { defaultKeymap, history, historyKeymap } from '@codemirror/commands';
import { linter, type Diagnostic } from '@codemirror/lint';
import {
  Annotation,
  Compartment,
  EditorState,
  RangeSetBuilder,
  StateEffect,
  Transaction,
} from '@codemirror/state';
import {
  Decoration,
  EditorView,
  ViewPlugin,
  keymap,
  placeholder as placeholderText,
  type DecorationSet,
  type ViewUpdate,
} from '@codemirror/view';
import type { Catalogue } from '@/api/schema';
import { Button } from '@/ui/Button';
import { blocksIn } from './catalogue';
import { spanIn, type FormulaAnswer, type LineCheck } from './check';
import {
  contextAt,
  formsFor,
  piecesOf,
  type Context,
  type FormulaScope,
} from './pieces';
import { SYMBOL, insertFor, type Inserter } from './target';
import { BlockWords } from './BlockWords';
import { CHIP } from './chips';
import classes from './formula.module.css';

function signature(
  name: string,
  input: string,
  form: ReturnType<typeof formsFor>[number],
): ReactNode {
  const keys = Object.keys(form.inputs);
  const at = keys.indexOf(input);
  return (
    <>
      {name}(
      {keys.map((key, index) => (
        <span key={key}>
          {index > 0 && ', '}
          {index === at ? <b>{key}</b> : key}
          {form.inputs[key]?.optional === true && '?'}
        </span>
      ))}
      )
    </>
  );
}

const SECTIONS: Record<string, CompletionSection> = {
  set: { name: 'Groups', rank: 0 },
  field: { name: 'Columns', rank: 1 },
  each: { name: 'For each one', rank: 2 },
  value: { name: 'Values', rank: 3 },
  block: { name: 'Work it out', rank: 4 },
};

function completionsFor(
  context: Context,
  scope: FormulaScope,
  catalogue: Catalogue,
): Completion[] {
  const task = scope.where === 'task';
  const texts = new Set(scope.texts ?? []);
  const named = (names: readonly string[], section: string, fallback: string) =>
    names.map((name): Completion => ({
      label: name,
      detail: texts.has(name) ? 'text' : undefined,
      info: scope.about?.[name] ?? fallback,
      section: SECTIONS[section],
    }));
  if (context.want === 'field')
    return Object.entries(scope.fields ?? {}).map(([name, kind]) => ({
      label: name,
      displayLabel: `.${name}`,
      detail: kind,
      section: SECTIONS.field,
    }));
  if (context.want === 'set')
    return named(scope.sets, 'set', task ? 'A group of runs' : 'A task');
  const blocks = blocksIn(catalogue, scope.where)
    .filter((block) => SYMBOL[block.name] === undefined)
    .map((block): Completion => {
      const insert = insertFor(block.name);
      return {
        label: block.name,
        displayLabel: `${block.name}(…)`,
        detail: block.words.replaceAll('`', ''),
        info: block.words.replaceAll('`', ''),
        section: SECTIONS.block,
        apply: (view, _completion, from, to) => {
          view.dispatch({
            changes: { from, to, insert: insert.text },
            selection: { anchor: from + (insert.caret ?? insert.text.length) },
          });
          setTimeout(() => startCompletion(view), 0);
        },
      };
    });
  return [
    ...(context.each
      ? named(scope.each, 'each', task ? 'One for each run' : 'One for each submission')
      : []),
    ...named(scope.names, 'value', task ? 'A value' : 'A column'),
    ...blocks,
  ];
}

const fromValue = Annotation.define<boolean>();
const rescoped = StateEffect.define<null>();

function chipsOf(
  view: EditorView,
  scope: FormulaScope,
  catalogue: Catalogue,
): DecorationSet {
  const builder = new RangeSetBuilder<Decoration>();
  for (const piece of piecesOf(view.state.doc.toString(), scope, catalogue)) {
    const kind =
      piece.kind === 'field' && scope.fields?.[piece.text.slice(1)] === 'text'
        ? 'text-value'
        : piece.kind;
    const chip = CHIP[kind];
    if (chip !== undefined && piece.from < piece.to)
      builder.add(piece.from, piece.to, Decoration.mark({ class: chip }));
  }
  return builder.finish();
}

const look = EditorView.theme({
  '&': {
    fontSize: '14px',
    color: 'var(--unicon-text-primary)',
    backgroundColor: 'var(--unicon-body)',
    border: '1px solid var(--unicon-border-strong)',
    borderRadius: 'var(--mantine-radius-sm)',
  },
  '&.cm-focused': {
    outline: 'none',
    borderColor: 'var(--mantine-primary-color-filled)',
    boxShadow: '0 0 0 1px var(--mantine-primary-color-filled)',
  },
  '.cm-scroller': { fontFamily: 'inherit', lineHeight: '1.8' },
  '.cm-content': { padding: '5px 8px', caretColor: 'var(--unicon-text-primary)' },
  '.cm-line': { padding: '0' },
  '.cm-placeholder': { color: 'var(--unicon-text-meta)' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': {
    backgroundColor: 'var(--unicon-border-strong) !important',
  },
  '.cm-tooltip': {
    border: '1px solid var(--unicon-border)',
    borderRadius: 'var(--mantine-radius-sm)',
    backgroundColor: 'var(--unicon-body)',
    color: 'var(--unicon-text-body)',
    boxShadow: '0 8px 24px rgb(0 0 0 / 16%)',
  },
  '.cm-tooltip.cm-tooltip-autocomplete > ul': {
    fontFamily: 'inherit',
    maxHeight: '18em',
  },
  '.cm-tooltip.cm-tooltip-autocomplete > ul > li': { padding: '3px 10px' },
  '.cm-tooltip-autocomplete ul li[aria-selected]': {
    backgroundColor: 'var(--unicon-hover)',
    color: 'var(--unicon-text-primary)',
  },
  '.cm-completionSection': {
    padding: '6px 10px 2px',
    fontSize: '11px',
    fontWeight: '600',
    color: 'var(--unicon-text-meta)',
    borderBottom: '0',
  },
  '.cm-completionDetail': {
    marginLeft: '10px',
    fontStyle: 'normal',
    fontSize: '12px',
    color: 'var(--unicon-text-secondary)',
  },
  '.cm-completionInfo': { padding: '6px 10px', maxWidth: '280px', fontSize: '12px' },
  '.cm-diagnostic': { fontSize: '12px' },
});

/** The server's problems with the line as it stands, each at its span. */
function diagnosticsOf(doc: string, answer: FormulaAnswer | undefined): Diagnostic[] {
  if (answer?.text !== doc) return [];
  return answer.problems.map((problem) => {
    const span = spanIn(doc, problem.at);
    return {
      from: Math.min(span.from, doc.length),
      to: Math.min(span.to, doc.length),
      severity: 'error',
      message: problem.text,
    };
  });
}

/** The name the cursor is at, which the formula reads something by. */
function nameAt(
  value: string,
  caret: number,
  scope: FormulaScope,
  catalogue: Catalogue,
): string | null {
  const piece = piecesOf(value, scope, catalogue).find(
    ({ from, to, kind }) =>
      from <= caret &&
      caret <= to &&
      ['value', 'text-value', 'each', 'set', 'field'].includes(kind),
  );
  return piece?.text ?? null;
}

/** The first of a line's problems and how many more there are; empty for none. */
function problemWords(
  answer: FormulaAnswer | undefined,
  notes: readonly string[],
): string {
  const found = answer?.problems.map((problem) => problem.text) ?? [];
  const [first, ...more] = [...found, ...notes.filter((note) => !found.includes(note))];
  if (first === undefined) return '';
  return more.length === 0
    ? first
    : `${first} (and ${String(more.length)} more: point at the underlines)`;
}

/** What the block the cursor is in takes, or what the whole line means. */
function Hint({
  value,
  caret,
  scope,
  catalogue,
  answer,
}: {
  value: string;
  caret: number | null;
  scope: FormulaScope;
  catalogue: Catalogue;
  answer: FormulaAnswer | undefined;
}) {
  const call =
    caret === null ? undefined : contextAt(value, caret, scope, catalogue).call;
  if (call !== undefined) {
    const form = formsFor(catalogue, call.block, scope.where).find(({ inputs }) =>
      Object.hasOwn(inputs, call.input),
    );
    const block = catalogue.blocks.find(({ name }) => name === call.block);
    if (form !== undefined && block !== undefined)
      return (
        <div className={classes.formulaHint}>
          <span className={classes.formulaSign}>
            {signature(call.block, call.input, form)}
          </span>{' '}
          <BlockWords words={block.words} />
        </div>
      );
  }
  if (value.trim() === '' || !answer?.words) return null;
  return <div className={classes.formulaHint}>{answer.words}</div>;
}

/**
 * One formula as a line of text. Names, groups and columns show as coloured
 * blocks as they are typed; what fits at the cursor pops up as you type (or
 * with Ctrl+Space). Once the line has stayed the same for a moment the server
 * checks it: what it finds is underlined where it is, and said under the
 * line once you leave it, so a half-typed word is never called wrong out
 * loud; otherwise it says there what the formula means, in words.
 */
export function FormulaLine({
  label,
  scope: given,
  catalogue,
  value,
  onChange,
  onFocusLine,
  onPoint,
  answer,
  check,
  notes = [],
  placeholder = 'Type, or click a tile above',
  autoFocus = false,
  trouble,
  disabled = false,
}: {
  label: string;
  scope: FormulaScope;
  catalogue: Catalogue;
  value: string;
  onChange: (value: string) => void;
  onFocusLine?: (insert: Inserter) => void;
  onPoint?: (name: string | null) => void;
  /** The server's latest check of the line, which is of an older text while it is written. */
  answer?: FormulaAnswer;
  /** The check of the line as it stands: one that failed is said, with a way to ask again. */
  check?: LineCheck;
  /** What the last save was refused for inside the formula, said under the line. */
  notes?: readonly string[];
  placeholder?: string;
  autoFocus?: boolean;
  trouble?: string;
  disabled?: boolean;
}) {
  const scope = useMemo(
    () => ({ ...given, names: given.names.filter((name) => name !== label) }),
    [given, label],
  );
  const access = useRef(new Compartment());
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const [caret, setCaret] = useState<number | null>(null);

  const latest = useRef({
    scope,
    catalogue,
    onChange,
    onFocusLine,
    onPoint,
    answer,
    disabled,
  });
  useEffect(() => {
    latest.current = {
      scope,
      catalogue,
      onChange,
      onFocusLine,
      onPoint,
      answer,
      disabled,
    };
  });
  const start = useRef({ value, placeholder, label, autoFocus, disabled });

  useEffect(() => {
    if (host.current === null) return;
    const scopeNow = () => latest.current.scope;
    const catalogueNow = () => latest.current.catalogue;
    const insert: Inserter = (piece) => {
      const current = view.current;
      if (current === null || latest.current.disabled) return;
      const doc = current.state.doc.toString();
      const { from: begin, to } = current.state.selection.main;
      const from =
        begin === to && /^[A-Za-z_]/.test(piece.text)
          ? contextAt(doc, to, scopeNow(), catalogueNow()).from
          : begin;
      let text = piece.text;
      let land = piece.caret ?? text.length;
      if (text.startsWith(' ') && (from === 0 || doc[from - 1] === ' ')) {
        text = text.slice(1);
        land -= 1;
      }
      if (text.endsWith(' ') && doc[to] === ' ') text = text.slice(0, -1);
      current.focus();
      current.dispatch({
        changes: { from, to, insert: text },
        selection: { anchor: from + Math.min(land, text.length) },
      });
      if (text.endsWith('()')) setTimeout(() => startCompletion(current), 0);
    };
    const source = (context: CompletionContext): CompletionResult | null => {
      if (latest.current.disabled) return null;
      const doc = context.state.doc.toString();
      const at = contextAt(doc, context.pos, scopeNow(), catalogueNow());
      const quiet =
        !context.explicit &&
        at.typed === '' &&
        at.want === 'value' &&
        !/[(,]\s*$/.test(doc.slice(0, context.pos));
      if (quiet) return null;
      return {
        from: at.from,
        options: completionsFor(at, scopeNow(), catalogueNow()),
        validFor: /^[A-Za-z0-9_.]*$/,
      };
    };
    const chips = ViewPlugin.fromClass(
      class {
        decorations: DecorationSet;
        constructor(editor: EditorView) {
          this.decorations = chipsOf(editor, scopeNow(), catalogueNow());
        }
        update(update: ViewUpdate) {
          if (
            update.docChanged ||
            update.transactions.some((tr) => tr.effects.some((e) => e.is(rescoped)))
          )
            this.decorations = chipsOf(update.view, scopeNow(), catalogueNow());
        }
      },
      { decorations: (plugin) => plugin.decorations },
    );
    const mistakes = linter(
      (editor): Diagnostic[] =>
        diagnosticsOf(editor.state.doc.toString(), latest.current.answer),
      {
        delay: 0,
        // A new answer, or a new scope, is said with an effect, not a change of the text.
        needsRefresh: (update) =>
          update.transactions.some((tr) => tr.effects.some((e) => e.is(rescoped))),
      },
    );
    const initial = start.current;
    const created = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: initial.value,
        extensions: [
          access.current.of([
            EditorState.readOnly.of(initial.disabled),
            EditorView.editable.of(!initial.disabled),
          ]),
          EditorState.changeFilter.of(
            (tr) => !latest.current.disabled || tr.annotation(fromValue) === true,
          ),
          history(),
          autocompletion({ override: [source], icons: false }),
          keymap.of([
            { key: 'Enter', run: () => true },
            ...defaultKeymap,
            ...historyKeymap,
          ]),
          EditorState.transactionFilter.of((tr) =>
            tr.docChanged && tr.newDoc.lines > 1
              ? {
                  changes: {
                    from: 0,
                    to: tr.startState.doc.length,
                    insert: tr.newDoc.toString().replace(/\n/g, ' '),
                  },
                  selection: tr.newSelection,
                }
              : tr,
          ),
          EditorView.lineWrapping,
          placeholderText(initial.placeholder),
          look,
          chips,
          mistakes,
          EditorView.contentAttributes.of({
            'aria-label': initial.label,
            role: 'textbox',
            tabindex: '0',
          }),
          EditorView.updateListener.of((update) => {
            const focused = update.view.hasFocus;
            if (
              !latest.current.disabled &&
              update.docChanged &&
              !update.transactions.some((tr) => tr.annotation(fromValue) === true)
            )
              latest.current.onChange(update.state.doc.toString());
            if (update.focusChanged && focused && !latest.current.disabled)
              latest.current.onFocusLine?.(insert);
            if (update.focusChanged || update.selectionSet || update.docChanged)
              setCaret(focused ? update.state.selection.main.head : null);
          }),
        ],
      }),
    });
    view.current = created;
    if (initial.autoFocus && !initial.disabled) created.focus();
    return () => {
      created.destroy();
      view.current = null;
    };
  }, []);

  useEffect(() => {
    const current = view.current;
    if (current === null) return;
    current.contentDOM.setAttribute('aria-label', label);
    current.contentDOM.setAttribute('aria-readonly', String(disabled));
    if (disabled) closeCompletion(current);
    current.dispatch({
      effects: access.current.reconfigure([
        EditorState.readOnly.of(disabled),
        EditorView.editable.of(!disabled),
      ]),
    });
  }, [label, disabled]);

  useEffect(() => {
    const current = view.current;
    if (current === null) return;
    const text = current.state.doc.toString();
    if (text === value) return;
    current.dispatch({
      changes: { from: 0, to: text.length, insert: value },
      annotations: [fromValue.of(true), Transaction.addToHistory.of(false)],
    });
  }, [value]);

  const scopeKey = JSON.stringify(scope);
  useEffect(() => {
    const current = view.current;
    if (current === null) return;
    current.dispatch({ effects: rescoped.of(null) });
  }, [scopeKey, answer]);

  const pointed = caret === null ? null : nameAt(value, caret, scope, catalogue);
  const said = useRef<string | null>(null);
  useEffect(() => {
    if (said.current === pointed) return;
    said.current = pointed;
    latest.current.onPoint?.(pointed);
  }, [pointed]);

  const current = answer?.text === value ? answer : undefined;
  // The line's problems describe it, and are said as they change. While it is
  // being written the underlines show them, so the words are only heard.
  const told = trouble === undefined ? problemWords(current, notes) : '';
  const problemsId = useId();
  useEffect(() => {
    const line = view.current?.contentDOM;
    if (line === undefined) return;
    if (told === '') {
      line.removeAttribute('aria-invalid');
      line.removeAttribute('aria-describedby');
    } else {
      line.setAttribute('aria-invalid', 'true');
      line.setAttribute('aria-describedby', problemsId);
    }
  }, [told, problemsId]);
  return (
    <div className={classes.formulaBox}>
      <div ref={host} />
      {trouble === undefined ? (
        <Hint
          value={value}
          caret={caret}
          scope={scope}
          catalogue={catalogue}
          answer={current}
        />
      ) : (
        <div className={classes.formulaProblems}>{trouble}</div>
      )}
      {check?.state === 'failed' && (
        <div className={classes.formulaProblems} role="alert">
          The check of this line failed: {check.reason}{' '}
          <Button variant="secondary" size="xs" onClick={check.retry}>
            Check again
          </Button>
        </div>
      )}
      <div
        id={problemsId}
        aria-live="polite"
        className={
          caret === null && told !== '' ? classes.formulaProblems : classes.heardOnly
        }
      >
        {told}
      </div>
    </div>
  );
}
