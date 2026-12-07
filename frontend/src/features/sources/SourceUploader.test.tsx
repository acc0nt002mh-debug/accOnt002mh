import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createAppQueryClient } from "../../app/queryClient";
import { SourceUploader } from "./SourceUploader";

class FakeXhr {
  static instances: FakeXhr[] = [];
  upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
  status = 201;
  statusText = "Created";
  responseText = "";
  headers: Record<string, string> = { "content-type": "application/json" };
  onload: ((event: ProgressEvent) => void) | null = null;
  onerror: ((event: ProgressEvent) => void) | null = null;
  onabort: ((event: ProgressEvent) => void) | null = null;
  method = "";
  url = "";
  sentBody: Document | XMLHttpRequestBodyInit | null = null;
  requestHeaders = new Map<string, string>();

  constructor() {
    FakeXhr.instances.push(this);
  }

  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }

  setRequestHeader(name: string, value: string) {
    this.requestHeaders.set(name, value);
  }

  send(body: Document | XMLHttpRequestBodyInit | null) {
    this.sentBody = body;
  }

  abort() {
    this.onabort?.(new ProgressEvent("abort"));
  }

  getResponseHeader(name: string) {
    return this.headers[name.toLowerCase()] ?? null;
  }

  reportProgress(loaded: number, total: number) {
    this.upload.onprogress?.(
      { loaded, total, lengthComputable: true } as ProgressEvent,
    );
  }

  respond(status: number, body: unknown, contentType = "application/json") {
    this.status = status;
    this.responseText = JSON.stringify(body);
    this.headers["content-type"] = contentType;
    this.onload?.(new ProgressEvent("load"));
  }
}

const source = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
  project_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
  original_name: "upload.csv",
  size_bytes: 12,
  sha256: "b".repeat(64),
  detected_format: "csv",
  imported_via: "upload",
  status: "stored",
  integrity_status: "unverified",
  verified_at: null,
  duplicate_of: null,
  created_at: "2026-12-04T00:00:00Z",
};

function renderUploader() {
  return render(
    <QueryClientProvider client={createAppQueryClient()}>
      <SourceUploader pid="01ARZ3NDEKTSV4RRFFQ69G5FAW" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  FakeXhr.instances = [];
  vi.stubGlobal("XMLHttpRequest", FakeXhr as unknown as typeof XMLHttpRequest);
});

describe("SourceUploader", () => {
  it("does not announce an upload while the idle button is disabled", () => {
    renderUploader();
    const uploadButton = screen.getByRole("button", { name: "Upload source" });
    expect(uploadButton).toBeDisabled();
    expect(uploadButton).toHaveAttribute("aria-busy", "false");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows upload progress and the persisted response", async () => {
    const user = userEvent.setup();
    renderUploader();
    await user.upload(screen.getByLabelText("Choose a source file"), new File(["a,b"], "upload.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));

    const xhr = FakeXhr.instances[0];
    expect(xhr).toBeDefined();
    expect(xhr.method).toBe("POST");
    expect(xhr.url).toContain("/api/v1/projects/");
    expect(xhr.requestHeaders.get("X-XADB-Client")).toBe("web");
    expect(xhr.sentBody).toBeInstanceOf(FormData);
    expect(screen.getByRole("button", { name: "Uploading..." })).toHaveAttribute(
      "aria-busy",
      "true",
    );

    act(() => xhr.reportProgress(50, 100));
    expect(screen.getByLabelText("Upload progress: 50%")).toHaveAttribute("value", "50");
    act(() => xhr.respond(201, source));
    expect(await screen.findByText("upload.csv was added to Sources.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload source" })).toHaveAttribute(
      "aria-busy",
      "false",
    );
  });

  it("aborts the active XHR and reports cancellation without treating it as an API error", async () => {
    const user = userEvent.setup();
    renderUploader();
    await user.upload(screen.getByLabelText("Choose a source file"), new File(["a,b"], "upload.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));

    await user.click(screen.getByRole("button", { name: "Cancel upload" }));

    expect(await screen.findByText(/Upload cancelled/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders a structured 413 Problem+JSON response", async () => {
    const user = userEvent.setup();
    renderUploader();
    await user.upload(screen.getByLabelText("Choose a source file"), new File(["large"], "large.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));
    const xhr = FakeXhr.instances[0];

    act(() =>
      xhr.respond(
        413,
        {
          type: "urn:xadb:error:PAYLOAD_TOO_LARGE",
          title: "Payload too large",
          status: 413,
          code: "PAYLOAD_TOO_LARGE",
          detail: "The uploaded file exceeds the configured limit.",
          instance: "/api/v1/projects/01ARZ3NDEKTSV4RRFFQ69G5FAW/sources",
          request_id: "01JTESTREQUEST0000000000000",
          retryable: false,
        },
        "application/problem+json",
      ),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The uploaded file exceeds the configured limit.",
    );
  });
});
