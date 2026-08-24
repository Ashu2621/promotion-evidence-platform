import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PacketWorkspace from "./PacketWorkspace";

afterEach(() => vi.restoreAllMocks());

describe("PacketWorkspace role switching", () => {
  it("turns the reviewer-only dead action into an employee session switch", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(["current-session"], {
      persona: "reviewer",
      display_name: "Riley Reviewer",
      scopes: ["reviews:write"],
      expires_in_seconds: 3600,
    });
    client.setQueryData(["packets", undefined], {
      items: [],
      page: { next_cursor: null, has_more: false },
    });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = input instanceof Request
        ? input.url
        : input instanceof URL
          ? input.href
          : input;
      if (url.endsWith("/auth/demo/session")) {
        expect(init?.method).toBe("POST");
        expect(init?.body).toBe(JSON.stringify({ persona: "employee" }));
        return Promise.resolve(new Response(JSON.stringify({
          persona: "employee",
          display_name: "Avery Employee",
          scopes: ["packets:write", "artifacts:write"],
          expires_in_seconds: 3600,
        }), { status: 200, headers: { "Content-Type": "application/json" } }));
      }
      if (url.includes("/packets?")) {
        return Promise.resolve(new Response(JSON.stringify({
          items: [],
          page: { next_cursor: null, has_more: false },
        }), { status: 200, headers: { "Content-Type": "application/json" } }));
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    render(
      <QueryClientProvider client={client}>
        <PacketWorkspace />
      </QueryClientProvider>,
    );

    const switchFromCreate = screen.getByRole("button", {
      name: "Switch to employee to create packet",
    });
    expect(switchFromCreate.hasAttribute("disabled")).toBe(false);
    fireEvent.click(switchFromCreate);

    expect(await screen.findByText("Avery Employee · employee")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Create packet" }).hasAttribute("disabled")).toBe(false);
    expect(fetchMock).toHaveBeenCalled();
  });
});
