import type { ReactNode } from 'react';
import type { Catalogue } from '@/api/schema';
import { Stack } from '@/ui/layout';
import { counted } from '@/lib/counted';
import { BlockWords, Slot } from './BlockWords';
import { blocksIn } from './catalogue';
import { CHIP } from './chips';
import type { FlowAbout } from './flow';
import type { FormulaScope, PieceKind } from './pieces';
import { columnOf, inputWords, kindWords, shapeOf } from './shapes';
import { SYMBOL, insertFor, type Insert, type Inserter } from './target';
import { TileCard } from './TileCard';
import classes from './formula.module.css';

type Tile = {
  key: string;
  name: string;
  shape: string;
  details: ReactNode;
  kind: PieceKind;
  insert: Insert;
};

/** What a name gives, in the words its tile shows. */
function shapeOfName(name: string, kind: PieceKind, scope: FormulaScope): string {
  const task = scope.where === 'task';
  const text = scope.texts?.includes(name) === true;
  if (kind === 'each')
    return `${text ? 'text' : 'a number'} for each ${task ? 'run' : 'submission'}`;
  if (kind === 'set') {
    if (!task) return "a task's results";
    const runs = scope.members?.[name]?.length;
    if (runs === undefined) return 'a group';
    return `a group · ${counted(runs, 'run')}`;
  }
  if (scope.picks?.includes(name)) return task ? 'one run' : 'one submission';
  return text ? 'text' : 'one number';
}

function Tiles({ tiles, onInsert }: { tiles: Tile[]; onInsert: Inserter }) {
  return (
    <div className={classes.tiles}>
      {tiles.map((tile) => (
        <TileCard
          key={tile.key}
          name={tile.name}
          shape={tile.shape}
          tone={CHIP[tile.kind]}
          insert={tile.insert}
          onInsert={onInsert}
        >
          {tile.details}
        </TileCard>
      ))}
    </div>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className={`${classes.group} ${classes.tray}`}>
      <h2 className={classes.groupTitle}>{title}</h2>
      {children}
    </div>
  );
}

/** Everything a formula can use, one tile per name and per block, plus the symbols. */
export function FormulaTiles({
  scope: given,
  catalogue,
  onInsert,
  target,
  names,
}: {
  scope: FormulaScope;
  catalogue: Catalogue;
  onInsert: Inserter;
  target: string | null;
  names?: ReadonlyMap<string, Omit<FlowAbout, 'name'>>;
}) {
  const scope = {
    ...given,
    names: given.names.filter(
      (name) => name !== target && given.real?.[name] !== target,
    ),
  };
  const task = scope.where === 'task';
  const texts = new Set(scope.texts ?? []);
  const named = (items: readonly string[], kind: PieceKind): Tile[] =>
    items.map((name) => {
      const members = scope.members?.[name];
      return {
        key: name,
        name,
        shape: shapeOfName(name, kind, scope),
        details:
          members === undefined ? (
            <p>{names?.get(name)?.description ?? scope.about?.[name] ?? ''}</p>
          ) : (
            <ul>
              {members.map((member, index) => (
                <li key={index}>{member}</li>
              ))}
            </ul>
          ),
        kind: texts.has(name) ? 'text-value' : kind,
        insert: { text: name },
      };
    });
  const blocks = blocksIn(catalogue, scope.where);
  const tileOf = (block: Catalogue['blocks'][number]): Tile => {
    return {
      key: block.name,
      name: SYMBOL[block.name] ?? `${block.name}(…)`,
      shape: shapeOf(block),
      kind: 'block',
      insert: insertFor(block.name),
      details: (
        <>
          <p>
            <BlockWords words={block.words} />
          </p>
          {block.forms.map((form, index) => (
            <div key={index} className={classes.tileForm}>
              {index > 0 && <div>or</div>}
              <dl>
                <dt>Takes</dt>
                <dd>
                  <ul>
                    {Object.entries(form.inputs).map(([name, input]) => (
                      <li key={name}>
                        <Slot name={name} />
                        {input.optional ? ' (optional)' : ''}:{' '}
                        {inputWords(input, scope.where)}
                      </li>
                    ))}
                  </ul>
                </dd>
                <dt>Gives</dt>
                <dd>
                  {form.gives === 'number' ? 'one number' : kindWords(form.gives)}
                </dd>
              </dl>
            </div>
          ))}
        </>
      ),
    };
  };
  const columns = Object.entries(scope.fields ?? {}).map(([name, kind]): Tile => ({
    key: `.${name}`,
    name: `.${name}`,
    shape: `${task ? 'one run' : 'one submission'} → ${kind === 'text' ? 'text' : 'one number'}`,
    details: (
      <p>
        {task
          ? `Reads ${name} off a picked run`
          : `Reads ${name} off a picked submission`}
      </p>
    ),
    kind: kind === 'text' ? 'text-value' : 'value',
    insert: { text: `.${name}` },
  }));
  const inColumn = (column: ReturnType<typeof columnOf>) =>
    blocks.filter((block) => columnOf(block) === column).map(tileOf);
  const otherColumns = Object.entries(scope.leaderboardColumns ?? {}).flatMap(
    ([leaderboard, columns]) => columns.map((column) => `${leaderboard}.${column}`),
  );
  const programs = inColumn('program');
  return (
    <Stack gap={8}>
      <div className={classes.trayRow}>
        <Group title="Start from">
          <Tiles tiles={named(scope.sets, 'set')} onInsert={onInsert} />
          <Tiles
            tiles={named([...scope.names, ...otherColumns], 'value')}
            onInsert={onInsert}
          />
        </Group>
        <Group title={task ? 'For each run' : 'For each submission'}>
          <Tiles tiles={named(scope.each, 'each')} onInsert={onInsert} />
        </Group>
        <Group title="Many into one">
          <Tiles tiles={inColumn('many')} onInsert={onInsert} />
        </Group>
        <Group
          title={
            task
              ? 'Pick one run, then read from it'
              : 'Pick one submission then read from it'
          }
        >
          <Tiles tiles={inColumn('pick')} onInsert={onInsert} />
          <Tiles tiles={columns} onInsert={onInsert} />
        </Group>
        <Group title="Maths, tests and text">
          <Tiles
            tiles={[
              ...inColumn('maths'),
              {
                key: 'text',
                name: '"…"',
                shape: 'text',
                details: <p>Some text, such as "none"</p>,
                kind: 'text',
                insert: { text: '""', caret: 1 },
              },
            ]}
            onInsert={onInsert}
          />
          {programs.length > 0 && (
            <>
              <h3 className={classes.trayHeading}>Run a program</h3>
              <Tiles tiles={programs} onInsert={onInsert} />
            </>
          )}
        </Group>
      </div>
    </Stack>
  );
}
