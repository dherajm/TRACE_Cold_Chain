// Per-key request counter (Technical Design §10.2; EC-WS-04): a response is applied only if no newer request
// for the same key (a variant) was started after it, so a slow, superseded run never overwrites a newer one.

export class LatestRequest {
  private readonly counters = new Map<string, number>();

  /** Start a request for `key`; returns a check that is true only while this is still the latest one. */
  start(key: string): () => boolean {
    const ticket = (this.counters.get(key) ?? 0) + 1;
    this.counters.set(key, ticket);
    return () => this.counters.get(key) === ticket;
  }
}
