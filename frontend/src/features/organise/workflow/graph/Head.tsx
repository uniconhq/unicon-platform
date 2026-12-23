import { memo } from 'react';
import flow from '../../flow/box.module.css';
import shared from '../workflow.module.css';
import { useActions } from './actions';
import classes from './graph.module.css';
import type { HeadView } from './view';

export const Head = memo(function Head({
  box,
  head,
  open,
}: {
  box: string;
  head: HeadView;
  open: boolean;
}) {
  const actions = useActions();
  return (
    <button
      type="button"
      className={`${flow.header} ${classes.headButton} nodrag nopan`}
      aria-expanded={open}
      onClick={() => actions.select(box)}
    >
      <span className={flow.titleLine}>
        <span className={flow.title}>{head.title}</span>
        {head.pill !== null && <span className={classes.pill}>{head.pill}</span>}
      </span>
      {(head.what !== null || head.ref !== null) && (
        <span className={flow.titleLine}>
          {head.what !== null && (
            <span className={classes.primitiveTitle}>{head.what}</span>
          )}
          {head.ref !== null && <span className={shared.ref}>{head.ref}</span>}
        </span>
      )}
      {head.description !== null && head.description !== '' && (
        <span className={flow.description} title={head.description}>
          {head.description}
        </span>
      )}
    </button>
  );
});
