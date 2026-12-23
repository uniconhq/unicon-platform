import type { InfiniteData, UseInfiniteQueryResult } from '@tanstack/react-query';
import type { FeedEntry } from '@/api/schema';
import { readWhile } from '@/lib/unfinished';
import { isGoing } from './feed';

/** How many gradings a page holds, the backend's own default. */
export const PAGE = 100;

export type Gradings = UseInfiniteQueryResult<FeedEntry[], unknown>;

type Pages = InfiniteData<FeedEntry[]>;

/** A list of gradings read a page at a time, each after the last grading of the one before. */
export const IN_PAGES = {
  pageParamName: 'before',
  initialPageParam: null,
  getNextPageParam: (page: FeedEntry[]) =>
    page.length < PAGE ? undefined : page.at(-1)?.grading.id,
  select: (data: Pages) => data.pages.flat(),
  refetchInterval: ({ state: { data } }: { state: { data?: Pages } }) =>
    readWhile(data?.pages.flat().some(isGoing)),
};
