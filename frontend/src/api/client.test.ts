import { describe, expect, it, vi } from "vitest";

import { ApiError, request } from "./client";

const reply = (status: number, body: unknown) =>
  vi.fn(async () => new Response(typeof body === "string" ? body : JSON.stringify(body), { status }));

describe("request (Technical Design §10.2, §13.1)", () => {
  it("sends the token only in the Authorization header", async () => {
    const fetchImpl = reply(200, { ok: true });
    await request("GET", "/health", { token: "t0k", fetchImpl, base: "http://x" });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://x/health");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer t0k");
  });
  it("maps the error body to an ApiError", async () => {
    const fetchImpl = reply(409, { error: { code: "STALE_DOSSIER_VERSION", message: "the dossier changed", field: null } });
    await expect(request("POST", "/x", { token: "t", fetchImpl, base: "" }, {})).rejects.toMatchObject({
      status: 409, code: "STALE_DOSSIER_VERSION", message: "the dossier changed" });
  });
  it("ends the session on 401", async () => {
    const onUnauthorized = vi.fn();
    const fetchImpl = reply(401, { error: { code: "UNAUTHENTICATED", message: "no", field: null } });
    await expect(request("GET", "/x", { token: "t", fetchImpl, onUnauthorized, base: "" })).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });
  it("maps a non-JSON failure and a network failure", async () => {
    await expect(request("GET", "/x", { token: null, fetchImpl: reply(502, "bad gateway"), base: "" }))
      .rejects.toMatchObject({ status: 502, code: "HTTP_ERROR" });
    const offline = vi.fn(async () => { throw new TypeError("offline"); });
    await expect(request("GET", "/x", { token: null, fetchImpl: offline, base: "" }))
      .rejects.toMatchObject({ code: "NETWORK_ERROR" });
  });
});
