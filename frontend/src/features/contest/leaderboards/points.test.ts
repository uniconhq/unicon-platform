import { describe, expect, it } from 'vitest';
import { cell, header, leaderboard, row } from '@/test/leaderboard';
import { taskPoints } from './points';

describe('a task’s points', () => {
  it('reads the cell that counted this task alone, not a total over several', () => {
    const standing = [
      leaderboard({
        headers: [
          header('total', { at_most: '200' }),
          header('points', { at_most: '100', decimals: 1 }),
        ],
        rows: [
          row('ada', {
            cells: [
              cell('total', {
                number: '90',
                counted: [
                  { task: 'sum', number: 1 },
                  { task: 'other', number: 2 },
                ],
              }),
              cell('points', {
                number: '62.25',
                counted: [{ task: 'sum', number: 1 }],
              }),
            ],
          }),
        ],
      }),
    ];
    expect(taskPoints('sum', standing)).toEqual([
      { leaderboard: 'gradebook', number: '62.25', decimals: 1, most: '100' },
    ]);
    expect(taskPoints('other', standing)).toEqual([]);
  });
});
