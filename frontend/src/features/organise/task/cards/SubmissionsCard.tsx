import { FieldBox } from '../../shared/FieldBox';
import { NumberField } from '../../shared/fields';
import type { WorkflowForm } from '@/api/schema';
import type { TaskValues } from '../task-values';
import { BuildCard } from '../BuildCard';
import classes from '../task.module.css';

export function SubmissionsCard({
  values,
  limits,
  admin,
  disabled,
  onChange,
}: {
  values: TaskValues;
  /** What the task allows when it sets nothing, as the server answers; null until read. */
  limits: WorkflowForm['limits'] | null;
  admin: boolean;
  disabled: boolean;
  onChange: (change: Partial<TaskValues>) => void;
}) {
  return (
    <BuildCard
      id="submissions"
      title="Submissions"
      line="How many times each contestant may submit, and how often."
    >
      <div className={classes.grid}>
        <FieldBox name="max">
          <NumberField
            label="Most submissions"
            value={values.max}
            onChange={(value) => onChange({ max: value })}
            placeholder={limits === null ? undefined : String(limits.max)}
            disabled={disabled || !admin}
          />
        </FieldBox>
        <FieldBox name="count">
          <NumberField
            label="Submissions in a window"
            value={values.rateCount}
            onChange={(value) => onChange({ rateCount: value })}
            placeholder={limits === null ? undefined : String(limits.count)}
            disabled={disabled || !admin}
          />
        </FieldBox>
        <FieldBox name="per">
          <NumberField
            label="Length of the window (seconds)"
            value={values.ratePer}
            onChange={(value) => onChange({ ratePer: value })}
            placeholder={limits === null ? undefined : String(limits.per)}
            disabled={disabled || !admin}
          />
        </FieldBox>
      </div>
    </BuildCard>
  );
}
