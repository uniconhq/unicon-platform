import type { Pipe } from '@/api/schema';
import type { Staging } from '../draft/staged-upload';
import type { Ref } from '../model';
import type { Selected } from '../selection';
import { FilePanel } from './FilePanel';
import { InputsPanel } from './InputsPanel';
import { LinkPanel } from './LinkPanel';
import { OutputsPanel } from './OutputsPanel';
import type { PanelProps } from './panel';
import { StepPanel } from './StepPanel';

/** The drawer's panel for the box or link selected. */
export function PanelFor({
  selected,
  pipes,
  fitting,
  onOpenBox,
  reading,
  files,
  listed,
  staging,
  ...given
}: PanelProps & {
  selected: Exclude<Selected, { kind: 'files' }>;
  /** Every pipe the workflow's links make, from the last check. */
  pipes: readonly Pipe[];
  /** The sources a step's port may be wired from, as the graph's wires are checked. */
  fitting: (step: number, port: string) => Ref[];
  /** Opens the inside of the step at `index`. */
  onOpenBox: (index: number) => void;
  /** Whether the workflows the steps use are still being read. */
  reading: boolean;
  /** The workflow's files and folders, saved and staged. */
  files: Ref[];
  /** Whether the saved files are read yet, so `files` holds every one. */
  listed: boolean;
  staging: Staging;
}) {
  switch (selected.kind) {
    case 'step': {
      const { index } = selected;
      return (
        <StepPanel
          key={index}
          {...given}
          index={index}
          reading={reading}
          fitting={(port) => fitting(index, port)}
          onOpen={() => onOpenBox(index)}
        />
      );
    }
    case 'link':
      return <LinkPanel {...given} index={selected.index} pipes={pipes} />;
    case 'input':
      return (
        <InputsPanel {...given} id={selected.id} files={files} staging={staging} />
      );
    case 'file':
      return (
        <FilePanel
          {...given}
          path={selected.path}
          files={files}
          listed={listed}
          staging={staging}
        />
      );
    case 'outputs':
      return <OutputsPanel {...given} />;
  }
}
