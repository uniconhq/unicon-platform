import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react';
import { useQuery } from '@tanstack/react-query';
import type { Primitive } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Group } from '@/ui/layout';
import { WORKFLOW_PALETTE } from '../../flow/graph';
import { useDrawing, type Drawing } from '../graph/drawing';
import { Graph } from '../graph/Graph';
import { OUTPUTS_BOX, boxOf, stepBox, type Box } from '../graph/layout';
import { readWorkflow, refsOf, type Workflow } from '../model';
import { Description } from '../panels/Description';
import { Drawer } from '../panels/Drawer';
import { StepSummary } from './StepSummary';
import { formatUse, versionOptions, type UseRef } from '../queries';
import { useCatalogue } from '../use-catalogue';
import shared from '../workflow.module.css';
import { frameOf, type Frame } from './frames';
import classes from './inside.module.css';

const NOWHERE: UseRef = { owner: '', name: '', version: '' };

/** A version read and drawn, every box open; null until it is read. */
function useLevel(use: UseRef | undefined, primitives: Primitive[]) {
  const read = useQuery({
    ...versionOptions(use ?? NOWHERE),
    enabled: use !== undefined,
    retry: false,
  });
  const request = read.data?.request;
  const workflow = useMemo(() => readWorkflow(request ?? {}), [request]);
  const catalogue = useCatalogue(workflow, primitives);
  const drawing = useDrawing(workflow, catalogue, { allOpen: true });
  return { read, drawing: request === undefined ? null : drawing };
}

/**
 * The boxes the step at `index` reads and those that read it, each once, in
 * the order the file names them.
 */
function neighbours({ workflow, layout }: Drawing, index: number) {
  const step = workflow.steps[index];
  if (step === undefined) return { into: [], out: [] };
  const boxes = (keys: string[]) =>
    [...new Set(keys)].flatMap(
      (key) => layout.boxes.find((box) => box.key === key) ?? [],
    );
  const readers = workflow.steps.flatMap((other, at) =>
    Object.values(other.with)
      .flatMap(refsOf)
      .some((ref) => ref.kind === 'steps' && ref.name === step.id)
      ? [stepBox(at)]
      : [],
  );
  const given = workflow.outputs.some(
    ({ from }) => from?.kind === 'steps' && from.name === step.id,
  );
  return {
    into: boxes(
      Object.values(step.with)
        .flatMap(refsOf)
        .map((ref) => boxOf(ref, workflow)),
    ),
    out: boxes([...readers, ...(given ? [OUTPUTS_BOX] : [])]),
  };
}

function neighbourWords(box: Box, workflow: Workflow): { name: string; line: string } {
  switch (box.kind) {
    case 'step': {
      const step = workflow.steps[box.step ?? -1];
      return { name: step?.id ?? '', line: step?.use ?? '' };
    }
    case 'input':
      return { name: box.right[0] ?? '', line: 'input' };
    case 'file':
      return { name: box.right[0] ?? '', line: 'workflow file' };
    case 'outputs':
      return { name: 'Outputs', line: 'what each run gives' };
  }
}

/** What feeds the box, or what it feeds, down one side of it. */
function Neighbours({
  side,
  boxes,
  workflow,
  onVisit,
}: {
  side: 'in' | 'out';
  boxes: Box[];
  workflow: Workflow;
  onVisit: (box: Box) => void;
}) {
  if (boxes.length === 0) return null;
  return (
    <section
      className={classes.side}
      data-side={side}
      aria-label={side === 'in' ? 'What feeds it' : 'What it feeds'}
    >
      {boxes.map((box) => {
        const { name, line } = neighbourWords(box, workflow);
        return (
          <button
            key={box.key}
            type="button"
            className={classes.neighbour}
            style={{
              borderColor:
                side === 'in' ? WORKFLOW_PALETTE.input : WORKFLOW_PALETTE.middle[1],
            }}
            title={`${name}: ${line}`}
            onClick={() => onVisit(box)}
          >
            <span className={classes.neighbourName}>{name}</span>
            <span className={classes.neighbourLine}>{line}</span>
          </button>
        );
      })}
    </section>
  );
}

/** The way back out: each level opened, the last the one shown, which takes the focus. */
function Crumbs({
  parts,
  onCrumb,
}: {
  parts: string[];
  onCrumb: (at: number) => void;
}) {
  const here = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    here.current?.focus();
  }, []);
  return (
    <nav className={classes.crumb} aria-label="Inside the workflow">
      {parts.map((part, at) => (
        <span key={`${part}-${String(at)}`} className={classes.crumbPart}>
          {at > 0 && (
            <span className={classes.caret} aria-hidden>
              ›
            </span>
          )}
          {at === parts.length - 1 ? (
            <span
              ref={here}
              tabIndex={-1}
              className={classes.crumbButton}
              data-here
              aria-current="page"
              title={part}
            >
              {part}
            </span>
          ) : (
            <button
              type="button"
              className={classes.crumbButton}
              title={part}
              onClick={() => onCrumb(at)}
            >
              {part}
            </button>
          )}
        </span>
      ))}
    </nav>
  );
}

/** Its content growing out of the box at `index` it was opened from. */
function Zoom({
  from,
  index,
  plays,
  children,
}: {
  from: Drawing | null;
  index: number;
  plays: boolean;
  children: ReactNode;
}) {
  const box = from?.layout.boxes.find(({ step }) => step === index);
  const { width, height } = from?.layout ?? { width: 0, height: 0 };
  const [x, y] =
    box === undefined
      ? [50, 40]
      : [
          ((box.x + box.width / 2) / Math.max(width, 1)) * 100,
          ((box.y + box.height / 2) / Math.max(height, 1)) * 100,
        ];
  return (
    <div
      className={classes.zoom}
      data-zooms={plays || undefined}
      style={
        { '--zoom-x': `${String(x)}%`, '--zoom-y': `${String(y)}%` } as CSSProperties
      }
    >
      {children}
    </div>
  );
}

/** A level's graph, which keeps its own pick, from the box marked. */
function LevelGraph({
  drawing,
  marked,
  onOpenBox,
}: {
  drawing: Drawing;
  marked: string | null;
  onOpenBox: (index: number) => void;
}) {
  const [picked, setPicked] = useState(marked);
  return (
    <Graph
      drawing={drawing}
      selected={picked}
      onSelect={setPicked}
      onOpenBox={onOpenBox}
    />
  );
}

type Going = {
  /** The levels opened, the last the one shown. */
  frames: Frame[];
  /** Goes to `next`; at the draft with `box` selected there, when it is given. */
  onGo: (next: Frame[], box: Box | null) => void;
  /** Opens the drawer on the step at `index` of the workflow being edited. */
  onDetails: (index: number) => void;
};

/** The step's box at the level above, between what feeds it and what it feeds. */
function Well({
  above,
  index,
  onVisit,
  children,
}: {
  above: Drawing | null;
  index: number;
  onVisit: (box: Box) => void;
  children: ReactNode;
}) {
  const { into, out } =
    above === null ? { into: [], out: [] } : neighbours(above, index);
  const side = (at: 'in' | 'out', boxes: Box[]) =>
    above !== null && (
      <Neighbours side={at} boxes={boxes} workflow={above.workflow} onVisit={onVisit} />
    );
  return (
    <div
      className={classes.well}
      data-in={into.length > 0 || undefined}
      data-out={out.length > 0 || undefined}
    >
      {side('in', into)}
      <div className={classes.wellCentre}>{children}</div>
      {side('out', out)}
    </div>
  );
}

/** The box a level opens marked: the one asked for, or the problem's step in it. */
function markIn({ mark, rest }: Frame, drawing: Drawing | null): string | null {
  // The last step of a problem's path is marked in the box it is in.
  const at =
    rest.length === 1
      ? (drawing?.workflow.steps.findIndex((step) => step.id === rest[0]) ?? -1)
      : -1;
  return mark ?? (at < 0 ? null : stepBox(at));
}

/** One level: the box opened, between what feeds it and what it feeds. */
function Level({
  frame,
  above,
  here,
  plays,
  frames,
  onGo,
  onDetails,
}: Going & {
  frame: Frame;
  /** The workflow the box is a step of, once read. */
  above: Drawing | null;
  here: ReturnType<typeof useLevel>;
  plays: boolean;
}) {
  const [details, setDetails] = useState(false);
  const { read, drawing } = here;
  const outer = frames.slice(0, -1);
  const use = formatUse(frame.use);
  const index =
    above?.workflow.steps.findIndex((step) => step.id === frame.title) ?? -1;
  const newer = above?.catalogue.boxes.get(use)?.newer ?? null;

  const mark = markIn(frame, drawing);

  /** A neighbour's workflow box is opened in this one's place; any other box is shown selected at the level above. */
  const visit = (box: Box) => {
    const step = above?.workflow.steps[box.step ?? -1];
    const opened = above && frameOf(step, above.catalogue);
    const last = outer.at(-1);
    if (opened !== null) onGo([...outer, opened], null);
    else if (last === undefined) onGo([], box);
    else onGo([...outer.slice(0, -1), { ...last, rest: [], mark: box.key }], null);
  };

  return (
    <>
      <Zoom from={above} index={index} plays={plays}>
        <Well above={above} index={index} onVisit={visit}>
          <Group gap={8} justify="space-between">
            <BodyText size="sm" tone="secondary">
              <span className={shared.ref}>{use}</span>
              {newer !== null && ` · ${newer} is out`}
            </BodyText>
            {index >= 0 && (
              <Button
                size="xs"
                variant="secondary"
                onClick={() => {
                  if (outer.length === 0) onDetails(index);
                  else setDetails(true);
                }}
              >
                Details
              </Button>
            )}
          </Group>
          {read.isPending && <BodyText>Opening {frame.title}…</BodyText>}
          {read.isError && <BodyText>{use} cannot be read.</BodyText>}
          {drawing !== null && (
            <>
              <Description text={drawing.workflow.description} />
              <LevelGraph
                // A new mark is picked in place of what was.
                key={mark}
                drawing={drawing}
                marked={mark}
                onOpenBox={(at) => {
                  const step = drawing.workflow.steps[at];
                  const opened = frameOf(step, drawing.catalogue);
                  if (opened !== null) onGo([...frames, opened], null);
                }}
              />
            </>
          )}
        </Well>
      </Zoom>
      <Drawer
        title={details && index >= 0 ? `Step ${frame.title}` : null}
        onClose={() => setDetails(false)}
      >
        {above !== null && (
          <StepSummary
            workflow={above.workflow}
            index={index}
            catalogue={above.catalogue}
          />
        )}
      </Drawer>
    </>
  );
}

/**
 * Inside a box opened from the workflow being edited, or from a version
 * shown read only, as deep as it goes. Details opens the drawer on the box's
 * step at the level above, through `onDetails` when that is the draft, where
 * it can be changed, and read only here deeper down.
 */
export function Inside({
  root,
  draft,
  primitives,
  onCrumb,
  ...going
}: Going & {
  root: string;
  /** The draft as the editor draws it, the level the first box is opened from. */
  draft: Drawing;
  primitives: Primitive[];
  /** Back to the draft at 0, or to the level that many boxes in. */
  onCrumb: (depth: number) => void;
}) {
  const { frames } = going;
  const frame = frames.at(-1);
  const here = useLevel(frame?.use, primitives);
  const parent = useLevel(frames.at(-2)?.use, primitives);

  // The zoom plays when a box is opened, not when going back up.
  const path = frames.map((item) => item.title).join('/');
  const [shown, setShown] = useState({ path, depth: frames.length, plays: true });
  if (shown.path !== path)
    setShown({ path, depth: frames.length, plays: frames.length >= shown.depth });

  if (frame === undefined) return null;
  return (
    <div className={shared.stack} key={path}>
      <Crumbs parts={[root, ...frames.map((item) => item.title)]} onCrumb={onCrumb} />
      <Level
        {...going}
        frame={frame}
        above={frames.length === 1 ? draft : parent.drawing}
        here={here}
        plays={shown.plays}
      />
    </div>
  );
}
