import type { PieceKind } from './pieces';
import classes from './formula.module.css';

/** The look of each kind of piece, in a line and on its tile. */
export const CHIP: Partial<Record<PieceKind, string | undefined>> = {
  value: classes.chipValue,
  'text-value': classes.chipText,
  each: classes.chipEach,
  set: classes.chipSet,
  field: classes.chipValue,
  block: classes.chipBlock,
  number: classes.chipNumber,
  text: classes.chipString,
  hole: classes.chipHole,
};
