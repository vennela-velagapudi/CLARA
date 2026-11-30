import { ApiError, askPatientQuestion, getPatientDetail, listPatients } from "@/lib/api/client";

describe("CLARA API Client", () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("serializes query parameters cleanly when listing patients", async () => {
    const fetchMock = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({
        items: [],
        pagination: { total: 0, limit: 15, offset: 15, has_more: false },
      }),
    });
    global.fetch = fetchMock as unknown as typeof fetch;

    await listPatients({ limit: 15, offset: 15, gender: "F" });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toContain("/api/v1/patients?limit=15&offset=15&gender=F");
  });

  it("throws typed ApiError with backend detail on HTTP 404", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: false,
      status: 404,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ error: "not_found", detail: "Patient 99999999 was not found." }),
    }) as unknown as typeof fetch;

    await expect(getPatientDetail(99999999)).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      code: "not_found",
      message: "Patient 99999999 was not found.",
    });
  });

  it("throws typed ApiError on HTTP 422 and HTTP 500 responses", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: false,
      status: 422,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ detail: "Question length must be at least 3 characters." }),
    }) as unknown as typeof fetch;

    await expect(askPatientQuestion(1, { question: "hi" })).rejects.toBeInstanceOf(ApiError);

    global.fetch = jest.fn().mockResolvedValue({
      ok: false,
      status: 500,
      headers: new Headers({ "content-type": "text/plain" }),
    }) as unknown as typeof fetch;

    await expect(getPatientDetail(1)).rejects.toMatchObject({
      status: 500,
      code: "http_500",
    });
  });

  it("handles network outages with a clear ApiError", async () => {
    global.fetch = jest.fn().mockRejectedValue(new TypeError("Failed to fetch")) as unknown as typeof fetch;

    await expect(listPatients()).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });

  it("surfaces backend dev_detail and hint in development mode on HTTP 503 database errors", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: false,
      status: 503,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({
        error: "database_error",
        detail: "A local database error occurred while serving this request.",
        dev_detail: "OperationalError: Unable to connect to PostgreSQL at 127.0.0.1:5433/clara_db (user=clara_user).",
        hint: "Verify the CLARA PostgreSQL cluster is running on 127.0.0.1:5433.",
      }),
    }) as unknown as typeof fetch;

    await expect(listPatients()).rejects.toMatchObject({
      status: 503,
      code: "database_error",
      devDetail:
        "OperationalError: Unable to connect to PostgreSQL at 127.0.0.1:5433/clara_db (user=clara_user).",
      hint: "Verify the CLARA PostgreSQL cluster is running on 127.0.0.1:5433.",
    });

    try {
      await listPatients();
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect((err as ApiError).message).toContain("127.0.0.1:5433/clara_db");
      expect((err as ApiError).message).toContain("Verify the CLARA PostgreSQL cluster");
    }
  });
});
