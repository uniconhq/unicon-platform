/** The item at `index`, negative from the end, failing the test when there is none. */
export function nth<Item>(items: readonly Item[], index: number): Item {
  const item = items.at(index);
  if (item === undefined)
    throw new Error(`no item ${String(index)} among ${String(items.length)}`);
  return item;
}
