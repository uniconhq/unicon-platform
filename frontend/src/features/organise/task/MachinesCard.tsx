import { FieldBox } from '../contest/ContestFile';
import { NumberField } from '../forms/fields';
import type { TaskValues } from '../forms/task-values';
import { BuildCard } from './BuildCard';
import classes from './task.module.css';

/** What a machine grading the task has at least. */
export function MachinesCard({
  values,
  disabled,
  onChange,
}: {
  values: TaskValues;
  disabled: boolean;
  onChange: (change: Partial<TaskValues>) => void;
}) {
  return (
    <BuildCard
      id="machines"
      title="Machines"
      line="What a machine grading this task has at least."
    >
      <div className={classes.grid}>
        <FieldBox name="cores">
          <NumberField
            label="Cores"
            value={values.cores}
            onChange={(value) => onChange({ cores: value })}
            disabled={disabled}
          />
        </FieldBox>
        <FieldBox name="disk">
          <NumberField
            label="Disk (GB)"
            value={values.disk}
            onChange={(value) => onChange({ disk: value })}
            disabled={disabled}
          />
        </FieldBox>
      </div>
    </BuildCard>
  );
}
