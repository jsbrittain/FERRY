/**
 * Run an async mapper over items with a bounded number in flight.
 *
 * Pages that need per-item data otherwise fire one request per item at once;
 * with a few dozen items that saturates the backend's database connection pool
 * and every request then waits for the pool timeout.
 *
 * Returns results in input order, using PromiseSettledResult so a single failure
 * does not abort the batch (matching Promise.allSettled).
 */
export async function mapWithConcurrency<T, R>(
  items: T[],
  limit: number,
  mapper: (item: T) => Promise<R>,
): Promise<PromiseSettledResult<R>[]> {
  const results: PromiseSettledResult<R>[] = new Array(items.length);
  let next = 0;

  const workers = Array.from(
    { length: Math.max(1, Math.min(limit, items.length)) },
    async () => {
      for (;;) {
        const index = next++;
        if (index >= items.length) return;
        try {
          results[index] = {
            status: "fulfilled",
            value: await mapper(items[index]),
          };
        } catch (reason) {
          results[index] = { status: "rejected", reason };
        }
      }
    },
  );

  await Promise.all(workers);
  return results;
}
