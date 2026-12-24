import { useState } from 'react';
import type { DefinitionError } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { CardGraph } from '../../flow/CardGraph';
import { TASK_PALETTE, type Shape } from '../../flow/graph';
import { BLOCKS_UNLOADED } from '../../formula/catalogue';
import type { TaskPlace } from '../../shared/place';
import { BuildCard, CardPart } from '../BuildCard';
import type { TaskValues } from '../task-values';
import { GroupsTable } from './GroupsTable';
import { flowBoxes, flowWires, showRows } from './result-flow';
import { SampleResult } from './SampleResult';
import { troublesOf } from './scoring-values';
import { showTroublesOf, type Moment, type Show } from './show';
import { useShowHidden, useShowPreview } from './show-preview';
import { ShowPicker } from './ShowPicker';
import { ShowPreview } from './ShowPreview';
import type { Scoring } from './use-scoring';
import { ValueCards } from './ValueCards';
import classes from '../task.module.css';

const SCORING: Shape = { width: 160, gap: 40 };

const WORKFLOW_UNREAD =
  'The workflow could not be read, so the outputs its runs give are not known and the formulas cannot be shown or checked.';

/** A box of the drawn result opened: its card, or its group's column, brought into view. */
function showBox(id: string) {
  const element = document.getElementById(
    id === 'runs'
      ? 'runs'
      : id.startsWith('v:')
        ? `value-${id.slice(2)}`
        : `group-${id.slice(2)}`,
  );
  element?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  if (id.startsWith('v:'))
    element?.querySelector<HTMLElement>('[contenteditable="true"]')?.focus();
}

/**
 * How a submission is scored: what one run gives, the groups, the result as
 * a flow, and a card per value. Only a run workflow has it.
 */
export function ScoringCard({
  place,
  values,
  titles,
  scoring,
  disabled,
  errors,
  sentShow,
  onChange,
}: {
  place: TaskPlace;
  values: TaskValues;
  titles: ReadonlyMap<string, string>;
  scoring: Scoring;
  disabled: boolean;
  errors: DefinitionError[];
  /** `show` as the last save sent it, which the errors' paths count in. */
  sentShow: Show;
  onChange: (change: Partial<TaskValues>) => void;
}) {
  const { catalogue, scope, answers, rows, outputs, failed } = scoring;
  const [moment, setMoment] = useState<Moment>('always');
  const preview = useShowPreview(place, values.show, moment);
  const hidden = useShowHidden(place, values.show);
  /** The box of the drawn result picked. */
  const [chosen, setChosen] = useState<string | null>(null);
  const troubles = troublesOf(values.scoreGroups, values.scoreValues, errors);
  const shown = showRows(values, titles, scoring.box, values.runs.inputs);
  return (
    <BuildCard
      id="scoring"
      title="Scoring"
      line="How a submission's score is worked out from its runs."
    >
      {failed.blocks && <BodyText>{BLOCKS_UNLOADED}</BodyText>}
      {failed.outputs && <BodyText>{WORKFLOW_UNREAD}</BodyText>}
      <CardPart
        title="A sample result"
        line="Each row is one run, from a row of the Runs table. The numbers are made up."
      >
        <SampleResult scoring={scoring} titles={titles} preview={preview} />
      </CardPart>
      <CardPart
        title="Groups"
        line="Named sets of runs that a value can add up together, such as the small tests. all is every run."
      >
        <GroupsTable
          marked={chosen?.startsWith('g:') ? chosen.slice(2) : null}
          values={values}
          rows={rows}
          troubles={troubles}
          disabled={disabled}
          onChange={onChange}
        />
      </CardPart>
      <CardPart
        title="The whole result"
        line="Every value below, joined up: a wire is a value reading a group or another value. Click a value for its card, or a group for its column."
      >
        {catalogue !== null && scope !== null && (
          <div className={classes.resultFlow}>
            <CardGraph
              boxes={flowBoxes({
                values,
                rows,
                answers,
                troubles,
                columns: outputs,
                shown,
              })}
              wires={flowWires(values, answers)}
              selected={chosen}
              onSelect={(id) => {
                setChosen(id);
                if (id !== null) showBox(id);
              }}
              shape={SCORING}
              palette={TASK_PALETTE}
            />
          </div>
        )}
      </CardPart>
      <CardPart
        title="Values"
        line="Each value is one formula. Add a value to give the submission another result."
      >
        <ValueCards
          values={values}
          scoring={scoring}
          troubles={troubles}
          errors={errors}
          disabled={disabled}
          onChange={onChange}
        />
      </CardPart>
      <CardPart
        title="What contestants see"
        line="Nothing is shown unless it is turned on here. Each part has one moment. Always shows it at both later moments too."
      >
        <ShowPicker
          show={values.show}
          hidden={hidden}
          disabled={disabled}
          values={shown.values}
          settings={shown.settings}
          outputs={shown.outputs}
          fields={shown.fields}
          groups={values.scoreGroups}
          troubles={showTroublesOf(sentShow, errors)}
          onChange={(show) => onChange({ show })}
        />
      </CardPart>
      <CardPart
        title="Preview"
        line="What a contestant sees of the sample result, at each moment."
      >
        <ShowPreview moment={moment} onMoment={setMoment} preview={preview} />
      </CardPart>
    </BuildCard>
  );
}
