import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider, useNavigate } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/providers";
import { makeProjectResponse, PROJECT_ALPHA_ID } from "../../test/factories";
import { CreateSessionForm } from "./CreateSessionForm";

function CreatedPage() {
  const navigate = useNavigate();
  return (
    <section>
      <h1>Project created</h1>
      <button onClick={() => void navigate(-1)} type="button">Start another session</button>
    </section>
  );
}

function createFetchMock(responses: Array<Response | Error>) {
  const operations: Array<{ key: string | null; body: string | undefined }> = [];
  const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    operations.push({ key: headers.get("Idempotency-Key"), body: init?.body?.toString() });
    const response = responses[operations.length - 1];
    if (response instanceof Error) throw response;
    if (!response) throw new Error("No response configured for this creation operation.");
    return response;
  });
  return { fetchMock, operations };
}

function renderForm(fetchMock: ReturnType<typeof createFetchMock>["fetchMock"]) {
  const router = createMemoryRouter(
    [
      { path: "/", element: <CreateSessionForm /> },
      { path: "/p/:pid", element: <CreatedPage /> },
    ],
    { initialEntries: ["/"] },
  );
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return router;
}

function createdResponse(id = PROJECT_ALPHA_ID) {
  return new Response(JSON.stringify(makeProjectResponse({ id, name: "Retryable" })), {
    status: 201,
    headers: { "content-type": "application/json" },
  });
}

describe("CreateSessionForm idempotency", () => {
  it("keeps the name field, error, and submit action in a responsive vertical form flow", () => {
    const { fetchMock } = createFetchMock([]);
    renderForm(fetchMock);

    const name = screen.getByRole("textbox", { name: "Session name" });
    const submit = screen.getByRole("button", { name: "Create session" });
    const form = submit.closest("form");

    expect(form).toHaveClass("create-session-form");
    expect(form?.firstElementChild).toContainElement(name);
    expect(form?.lastElementChild).toBe(submit);
  });

  it("disables the form controls while creation is pending", async () => {
    let resolveResponse: (response: Response) => void = () => undefined;
    const pendingResponse = new Promise<Response>((resolve) => {
      resolveResponse = resolve;
    });
    const fetchMock = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) => pendingResponse);
    renderForm(fetchMock);
    const user = userEvent.setup();
    const name = screen.getByRole("textbox", { name: "Session name" });
    const submit = screen.getByRole("button", { name: "Create session" });

    await user.type(name, "Pending session");
    await user.click(submit);

    expect(name).toBeDisabled();
    expect(submit).toBeDisabled();
    resolveResponse(createdResponse());
    expect(await screen.findByRole("heading", { name: "Project created" })).toBeInTheDocument();
  });

  it("associates an active-name conflict with the session name field", async () => {
    const { fetchMock } = createFetchMock([
      new Response(
        JSON.stringify({
          type: "urn:xadb:error:PROJECT_NAME_TAKEN",
          title: "Project name is taken",
          status: 409,
          code: "PROJECT_NAME_TAKEN",
          detail: "An active Project already uses this name.",
          instance: "/api/v1/projects",
          request_id: "01JTESTREQUEST0000000000000",
          retryable: false,
        }),
        { status: 409, headers: { "content-type": "application/problem+json" } },
      ),
    ]);
    renderForm(fetchMock);
    const user = userEvent.setup();
    const name = screen.getByRole("textbox", { name: "Session name" });
    const form = screen.getByRole("button", { name: "Create session" }).closest("form");

    await user.type(name, "Already active");
    await user.click(screen.getByRole("button", { name: "Create session" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "An active Project already uses this name.",
    );
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveAttribute("aria-describedby", "session-name-error");
    expect(form?.lastElementChild).toHaveTextContent("Create session");
  });

  it("reuses one key when retrying the same failed creation operation", async () => {
    const firstKey = "11111111-1111-4111-8111-111111111111";
    const uuid = vi.spyOn(window.crypto, "randomUUID").mockReturnValue(firstKey);
    const { fetchMock, operations } = createFetchMock([
      new TypeError("Network disconnected"),
      createdResponse(),
    ]);
    renderForm(fetchMock);
    const user = userEvent.setup();
    const name = screen.getByRole("textbox", { name: "Session name" });
    await user.type(name, "Retryable");
    await user.click(screen.getByRole("button", { name: "Create session" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("backend could not be reached");

    await user.click(screen.getByRole("button", { name: "Create session" }));
    expect(await screen.findByRole("heading", { name: "Project created" })).toBeInTheDocument();
    expect(uuid).toHaveBeenCalledOnce();
    expect(operations).toEqual([
      { key: firstKey, body: JSON.stringify({ name: "Retryable" }) },
      { key: firstKey, body: JSON.stringify({ name: "Retryable" }) },
    ]);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get("X-XADB-Client")).toBe("web");
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get("Content-Type")).toBe(
      "application/json",
    );
    uuid.mockRestore();
  });

  it("generates a new key after navigation starts a separate creation operation", async () => {
    const uuid = vi
      .spyOn(window.crypto, "randomUUID")
      .mockReturnValueOnce("11111111-1111-4111-8111-111111111111")
      .mockReturnValueOnce("22222222-2222-4222-8222-222222222222");
    const { fetchMock, operations } = createFetchMock([
      createdResponse(PROJECT_ALPHA_ID),
      createdResponse("01ARZ3NDEKTSV4RRFFQ69G5FAW"),
    ]);
    renderForm(fetchMock);
    const user = userEvent.setup();

    await user.type(screen.getByRole("textbox", { name: "Session name" }), "Retryable");
    await user.click(screen.getByRole("button", { name: "Create session" }));
    expect(await screen.findByRole("heading", { name: "Project created" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Start another session" }));
    await user.type(screen.getByRole("textbox", { name: "Session name" }), "Retryable");
    await user.click(screen.getByRole("button", { name: "Create session" }));
    expect(await screen.findAllByRole("heading", { name: "Project created" })).toHaveLength(1);

    expect(uuid).toHaveBeenCalledTimes(2);
    expect(operations.map((operation) => operation.key)).toEqual([
      "11111111-1111-4111-8111-111111111111",
      "22222222-2222-4222-8222-222222222222",
    ]);
    uuid.mockRestore();
  });
});
