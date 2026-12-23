import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { IconButton } from '@/ui/IconButton';
import { TextInput } from '@/ui/TextInput';
import { counted } from '@/lib/counted';
import { FieldBox } from '../../shared/FieldBox';
import {
  ONE_RUN,
  inGroup,
  ticksOf,
  withTick,
  type RunRow,
  type ScoreGroup,
} from './groups';
import { freshKey } from '../../shared/values';
import type { TaskValues } from '../task-values';
import { renamedInShow, withoutInShow } from './show';
import { useRenaming } from './use-renaming';
import classes from '../task.module.css';

/** The groups, a column each, with a tick for each run in it. */
export function GroupsTable({
  marked,
  values,
  rows,
  troubles,
  disabled,
  onChange,
}: {
  /** The group picked on the drawn result. */
  marked: string | null;
  values: TaskValues;
  rows: RunRow[];
  /** What the server said of each group, by its key. */
  troubles: ReadonlyMap<string, string>;
  disabled: boolean;
  onChange: (change: Partial<TaskValues>) => void;
}) {
  const renaming = useRenaming();
  const { scoreGroups: groups, scoreValues, show } = values;
  const { inputs } = values.runs;
  const table = { inputs, rows };

  const rename = (key: string, name: string) => {
    const old = groups.find((group) => group.key === key)?.name;
    if (old !== undefined) renaming.start(key, old);
    onChange({
      scoreGroups: groups.map((group) =>
        group.key === key ? { ...group, name } : group,
      ),
    });
  };
  // Its runs' entries in show move once the name is done, to a name nothing
  // else has: one typed through on the way never takes another's.
  const renamed = ({ key, name }: ScoreGroup) => {
    const from = renaming.from(key);
    const taken = [...groups.filter((group) => group.key !== key), ...scoreValues];
    if (from === undefined || name.trim() === '') return;
    if (taken.some((other) => other.name === name)) return;
    renaming.end(key);
    onChange({ show: renamedInShow(show, 'runs', from, name) });
  };
  const remove = ({ key, name }: ScoreGroup) =>
    onChange({
      scoreGroups: groups.filter((group) => group.key !== key),
      show: withoutInShow(show, 'runs', renaming.from(key) ?? name),
    });
  const add = () =>
    onChange({
      scoreGroups: [
        ...groups,
        {
          key: freshKey('g'),
          name: `group_${String(groups.length + 1)}`,
          picks: {},
          none: true,
        },
      ],
    });

  return (
    <>
      <div className={classes.groupFrame}>
        <table className={classes.groupGrid} aria-label="Groups">
          <thead>
            <tr>
              <th>Run</th>
              {groups.map((group) => (
                <th
                  key={group.key}
                  id={`group-${group.name}`}
                  data-marked={marked === group.name || undefined}
                >
                  <div className={classes.groupHead}>
                    <FieldBox name={`group-${group.name}`}>
                      <TextInput
                        label={`Name of ${group.name}`}
                        labelHidden
                        value={group.name}
                        disabled={disabled}
                        onChange={(name) => rename(group.key, name)}
                        onCommit={() => renamed(group)}
                      />
                    </FieldBox>
                    {!disabled && (
                      <IconButton
                        sign="✕"
                        label={`Remove group ${group.name}`}
                        disabled={disabled}
                        onClick={() => remove(group)}
                      />
                    )}
                  </div>
                  {troubles.get(group.key) !== undefined && (
                    <BodyText tone="secondary">{troubles.get(group.key)}</BodyText>
                  )}
                </th>
              ))}
              <th id="group-all" data-marked={marked === 'all' || undefined}>
                all<BodyText size="sm">every run</BodyText>
              </th>
            </tr>
          </thead>
          <tbody>
            {inputs.length === 0 ? (
              <tr>
                <th>{ONE_RUN}</th>
                {groups.map((group) => (
                  <td key={group.key} />
                ))}
                <td aria-label={`${ONE_RUN} in all`}>✓</td>
              </tr>
            ) : (
              rows.map((run, index) => (
                <tr key={run.id}>
                  <th>{run.title}</th>
                  {groups.map((group) => (
                    <td key={group.key}>
                      <Checkbox
                        label={`${run.title} in ${group.name}`}
                        labelHidden
                        checked={ticksOf(group, table)[index] ?? false}
                        disabled={disabled}
                        onChange={(checked) =>
                          onChange({
                            scoreGroups: groups.map((item) =>
                              item.key === group.key
                                ? withTick(item, table, index, checked, rows)
                                : item,
                            ),
                          })
                        }
                      />
                    </td>
                  ))}
                  <td aria-label={`${run.title} in all`}>✓</td>
                </tr>
              ))
            )}
          </tbody>
          <tfoot>
            <tr>
              <th />
              {groups.map((group) => {
                const count = rows.filter((run) => inGroup(run, group)).length;
                return (
                  <td key={group.key} data-empty={count === 0 || undefined}>
                    {count === 0 ? 'No runs' : counted(count, 'run')}
                  </td>
                );
              })}
              <td>{counted(rows.length, 'run')}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <div className={classes.ownWidth}>
        {!disabled && (
          <Button variant="secondary" disabled={disabled} onClick={add}>
            Add a group
          </Button>
        )}
      </div>
    </>
  );
}
