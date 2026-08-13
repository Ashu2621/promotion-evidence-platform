import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

afterEach(() => vi.restoreAllMocks());

describe("App", () => {
  it("renders the evidence workflow and provider-safe status", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request
        ? input.url
        : input instanceof URL
          ? input.href
          : input;
      if (url.endsWith("/auth/me")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              error: {
                code: "AUTHENTICATION_REQUIRED",
                message: "Authentication is required.",
              },
            }),
            { status: 401, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      const body = url.endsWith("/health")
        ? { status: "ok", version: "0.1.0", time: "2026-08-13T00:00:00Z" }
        : { provider: "superdocs", configured: false, mode: "backend_only" };
      return Promise.resolve(
        new Response(JSON.stringify(body), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <QueryClientProvider client={client}>
        <App />
      </QueryClientProvider>,
    );

    expect(screen.getByRole("heading", { name: /build a case/i })).not.toBeNull();
    expect(await screen.findByText("Key needed")).not.toBeNull();
    expect(
      await screen.findByRole(
        "button",
        { name: "Start employee session" },
        { timeout: 15_000 },
      ),
    ).not.toBeNull();
    expect(screen.queryByText(/sk_/i)).toBeNull();
  });
});
