import { useMemo, useState, type ReactNode } from 'react';
import type { Primitive } from '@/api/schema';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import type { Values } from '../../shared/values';
import { useDrawing } from '../graph/drawing';
import { Graph } from '../graph/Graph';
import { useInputsShown } from '../graph/inputs-shown';
import { stepBox } from '../graph/layout';
import { readWorkflow } from '../model';
import { Description } from '../panels/Description';
import { DRAWER_WIDTH } from '../panels/Drawer';
import { selectionOf } from '../selection';
import { useCatalogue } from '../use-catalogue';
import { frameOf, type Frame } from './frames';
import { Inside } from './Inside';
import { VersionDrawer } from './VersionDrawer';

/**
 * A version drawn as the editor draws a draft, with nothing to change. A
 * workflow's page puts Files and the switch on its bar; a task's Workflow
 * card puts them above the graph.
 */
export function VersionGraph({
  owner,
  name,
  version,
  request,
  primitives,
  bar,
}: {
  owner: string;
  name: string;
  version: string;
  request: Values;
  primitives: Primitive[];
  /** What goes above the graph, given Files and the switch. */
  bar: (tools: ReactNode) => ReactNode;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  const [frames, setFrames] = useState<Frame[]>([]);
  const [inputsShown, showInputs] = useInputsShown();
  const selected = selectionOf(picked);
  const workflow = useMemo(() => readWorkflow(request), [request]);
  const catalogue = useCatalogue(workflow, primitives);
  const drawing = useDrawing(workflow, catalogue, {
    open: picked,
    inputs: inputsShown ? 'shown' : 'hidden',
  });

  return (
    <>
      {bar(
        <>
          <Button variant="secondary" onClick={() => setPicked('files')}>
            Files
          </Button>
          <Checkbox
            label="Show inputs and files"
            checked={inputsShown}
            onChange={showInputs}
          />
        </>,
      )}
      {frames.length > 0 ? (
        <Inside
          root={name}
          draft={drawing}
          frames={frames}
          primitives={primitives}
          onCrumb={(depth) => setFrames(frames.slice(0, depth))}
          onGo={(next, box) => {
            setPicked(box?.key ?? null);
            setFrames(next);
          }}
          onDetails={(index) => setPicked(stepBox(index))}
        />
      ) : (
        <>
          <Description text={workflow.description} />
          <Graph
            drawing={drawing}
            selected={picked}
            onSelect={setPicked}
            onOpenBox={(index) => {
              const frame = frameOf(workflow.steps[index], catalogue);
              if (frame === null) return;
              setPicked(null);
              setFrames([frame]);
            }}
            cover={selected === null ? 0 : DRAWER_WIDTH}
          />
        </>
      )}
      <VersionDrawer
        owner={owner}
        name={name}
        version={version}
        request={request}
        workflow={workflow}
        catalogue={catalogue}
        selected={selected}
        onClose={() => setPicked(null)}
      />
    </>
  );
}
