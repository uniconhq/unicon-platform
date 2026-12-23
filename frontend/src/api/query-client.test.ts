import { QueryObserver } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './problem';
import { createQueryClient } from './query-client';

describe('a read that fails', () => {
  it.each([
    [404, 1],
    [429, 1],
    [503, 3],
    [0, 3],
  ])('with a %i is asked for %i times in all', async (status, times) => {
    vi.useFakeTimers();
    try {
      const read = vi
        .fn()
        .mockRejectedValue(new ApiError({ code: 'x', status, title: 'x' }));
      const client = createQueryClient();
      const leave = new QueryObserver(client, {
        queryKey: ['x'],
        queryFn: read,
      }).subscribe(() => {});
      await vi.advanceTimersByTimeAsync(10_000);
      leave();
      expect(read).toHaveBeenCalledTimes(times);
    } finally {
      vi.useRealTimers();
    }
  });
});
