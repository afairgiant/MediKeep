import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import { apiService } from '../index';

const { handleUnauthorized } = vi.hoisted(() => ({
  handleUnauthorized: vi.fn(),
}));

vi.mock('../../../utils/loginRedirect', () => ({ handleUnauthorized }));

class FakeXhr {
  static last: FakeXhr;
  static all: FakeXhr[] = [];
  method = '';
  url = '';
  withCredentials = false;
  headers: Record<string, string> = {};
  body: unknown = null;
  status = 0;
  responseText = '';
  aborted = false;
  upload: { onprogress: ((_e: ProgressEvent) => void) | null } = {
    onprogress: null,
  };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;

  constructor() {
    FakeXhr.last = this;
    FakeXhr.all.push(this);
  }

  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }

  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }

  send(body: unknown) {
    this.body = body;
  }

  abort() {
    this.aborted = true;
    this.onabort?.();
  }

  fail(loaded = 0) {
    if (loaded) {
      this.upload.onprogress?.({
        lengthComputable: true,
        loaded,
        total: 100,
      } as ProgressEvent);
    }
    this.onerror?.();
  }

  respond(status: number, body: unknown) {
    this.status = status;
    this.responseText = JSON.stringify(body);
    this.onload?.();
  }
}

interface ImportApi {
  importImagingFile: (
    _file: File,
    _patientId: number | undefined,
    _options?: {
      onProgress?: (_loaded: number, _total: number) => void;
      signal?: AbortSignal;
    }
  ) => Promise<unknown>;
}

const api = apiService as unknown as ImportApi;
const urls = apiService as unknown as { baseURL: string; fallbackURL: string };
const file = new File(['dicom'], 'scan of chest.zip');

describe('apiService.importImagingFile', () => {
  let savedFallback: string;

  beforeEach(() => {
    vi.clearAllMocks();
    FakeXhr.all = [];
    savedFallback = urls.fallbackURL;
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
  });
  afterEach(() => {
    urls.fallbackURL = savedFallback;
    vi.unstubAllGlobals();
  });

  const flush = () => new Promise(resolve => setTimeout(resolve, 0));

  it('sends the file as the raw body with its name and patient as query parameters', async () => {
    const result = api.importImagingFile(file, 3);
    const xhr = FakeXhr.last;

    expect(xhr.method).toBe('POST');
    expect(xhr.url).toMatch(
      /\/imaging-studies\/import\?filename=scan\+of\+chest\.zip&patient_id=3$/
    );
    expect(xhr.withCredentials).toBe(true);
    expect(xhr.headers['Content-Type']).toBe('application/octet-stream');
    expect(xhr.body).toBe(file);

    xhr.respond(202, { job_id: 'job-1', status: 'queued' });
    await expect(result).resolves.toEqual({
      job_id: 'job-1',
      status: 'queued',
    });
  });

  it('reports upload progress', () => {
    const onProgress = vi.fn();
    api.importImagingFile(file, 3, { onProgress });

    FakeXhr.last.upload.onprogress?.({
      lengthComputable: true,
      loaded: 40,
      total: 100,
    } as ProgressEvent);

    expect(onProgress).toHaveBeenCalledWith(40, 100);
  });

  it("rejects with the server's message", async () => {
    const result = api.importImagingFile(file, 3);

    FakeXhr.last.respond(413, {
      detail: 'The upload exceeds the 2048 MB imaging upload limit',
    });

    await expect(result).rejects.toMatchObject({
      status: 413,
      message: 'The upload exceeds the 2048 MB imaging upload limit',
    });
  });

  it('sends an expired session to the login page', async () => {
    const result = api.importImagingFile(file, 3);

    FakeXhr.last.respond(401, { detail: 'Not authenticated' });

    await expect(result).rejects.toMatchObject({ status: 401 });
    expect(handleUnauthorized).toHaveBeenCalled();
  });

  it('retries on the fallback URL when the first cannot be reached', async () => {
    urls.fallbackURL = 'https://fallback.test/api/v1';
    const result = api.importImagingFile(file, 3);

    FakeXhr.last.fail();
    await flush();

    expect(FakeXhr.all).toHaveLength(2);
    expect(FakeXhr.last.url).toMatch(/^https:\/\/fallback\.test\/api\/v1\//);
    FakeXhr.last.respond(202, { job_id: 'job-1', status: 'queued' });
    await expect(result).resolves.toEqual({
      job_id: 'job-1',
      status: 'queued',
    });
  });

  it('rejects a success response that carries no import job', async () => {
    const result = api.importImagingFile(file, 3);

    FakeXhr.last.status = 200;
    FakeXhr.last.responseText = '<html>proxy page</html>';
    FakeXhr.last.onload?.();

    await expect(result).rejects.toMatchObject({
      status: 200,
      malformed: true,
    });
  });

  it('does not resend an upload that failed part way', async () => {
    urls.fallbackURL = 'https://fallback.test/api/v1';
    const result = api.importImagingFile(file, 3);

    FakeXhr.last.fail(40);

    await expect(result).rejects.toMatchObject({ status: 0 });
    expect(FakeXhr.all).toHaveLength(1);
  });

  it('stops listening to the signal once the upload settles', async () => {
    const controller = new AbortController();
    const removed = vi.spyOn(controller.signal, 'removeEventListener');
    const result = api.importImagingFile(file, 3, {
      signal: controller.signal,
    });

    FakeXhr.last.respond(202, { job_id: 'job-1', status: 'queued' });
    await result;

    expect(removed).toHaveBeenCalledWith('abort', expect.any(Function));
  });

  it('aborts the request when the signal fires', async () => {
    const controller = new AbortController();
    const result = api.importImagingFile(file, 3, {
      signal: controller.signal,
    });

    controller.abort();

    await expect(result).rejects.toMatchObject({ name: 'AbortError' });
    expect(FakeXhr.last.aborted).toBe(true);
  });
});

describe('apiService.getImagingInstanceFileUrl', () => {
  const bases = apiService as unknown as {
    baseURL: string;
    fallbackURL: string;
    reachableBaseURL: string;
  };
  let saved: typeof bases;

  beforeEach(() => {
    saved = { ...bases };
  });
  afterEach(() => {
    Object.assign(bases, {
      baseURL: saved.baseURL,
      fallbackURL: saved.fallbackURL,
      reachableBaseURL: saved.reachableBaseURL,
    });
    vi.unstubAllGlobals();
  });

  it('points images at the API base that answered, not one that was unreachable', async () => {
    bases.baseURL = 'https://unreachable.test/api/v1';
    bases.fallbackURL = '/api/v1';
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) =>
        url.startsWith('https://unreachable.test')
          ? Promise.reject(new TypeError('Failed to fetch'))
          : Promise.resolve(
              new Response(JSON.stringify({ id: 4 }), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
              })
            )
      )
    );

    await apiService.getImagingStudy(4);

    expect(apiService.getImagingInstanceFileUrl(4, 9)).toBe(
      '/api/v1/imaging-studies/4/instances/9/file'
    );
  });
});

describe('apiService.importImagingAttachment', () => {
  const bases = apiService as unknown as {
    baseURL: string;
    fallbackURL: string;
    reachableBaseURL: string;
  };
  let saved: typeof bases;

  beforeEach(() => {
    saved = { ...bases };
  });
  afterEach(() => {
    Object.assign(bases, {
      baseURL: saved.baseURL,
      fallbackURL: saved.fallbackURL,
      reachableBaseURL: saved.reachableBaseURL,
    });
    vi.unstubAllGlobals();
  });

  it('keeps using the base that answered after a single-attempt request', async () => {
    bases.baseURL = 'https://unreachable.test/api/v1';
    bases.fallbackURL = '/api/v1';
    bases.reachableBaseURL = '/api/v1';
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Response(JSON.stringify({ job_id: 'job-1', status: 'queued' }), {
            status: 202,
            headers: { 'Content-Type': 'application/json' },
          })
      )
    );
    const api = apiService as unknown as {
      importImagingAttachment: (_fileId: number) => Promise<unknown>;
    };

    await api.importImagingAttachment(7);

    expect(bases.reachableBaseURL).toBe('/api/v1');
  });

  it('is sent once, so a lost response cannot start a second import', async () => {
    bases.reachableBaseURL = 'https://first.test/api/v1';
    bases.fallbackURL = 'https://fallback.test/api/v1';
    const fetchMock = vi.fn((_url: string, _init?: unknown) =>
      Promise.reject(new TypeError('Failed to fetch'))
    );
    vi.stubGlobal('fetch', fetchMock);
    const api = apiService as unknown as {
      importImagingAttachment: (_fileId: number) => Promise<unknown>;
    };

    await expect(api.importImagingAttachment(7)).rejects.toThrow(
      'Failed to fetch'
    );

    const imports = fetchMock.mock.calls.filter(([url]) =>
      String(url).includes('/from-attachment/')
    );
    expect(imports).toEqual([
      [
        'https://first.test/api/v1/imaging-studies/from-attachment/7',
        expect.objectContaining({ method: 'POST' }),
      ],
    ]);
  });
});

describe('apiService.getImagingAttachmentCandidates', () => {
  const candidateApi = apiService as unknown as {
    getImagingAttachmentCandidates: (
      _patientId: number | undefined
    ) => Promise<unknown>;
  };
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn(
      (_url: string, _init?: unknown) =>
        new Response('[]', {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
    );
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  const requestedUrl = () =>
    String(
      fetchMock.mock.calls.find(([url]) =>
        String(url).includes('/attachment-candidates')
      )?.[0]
    );

  it('asks for the given patient', async () => {
    await candidateApi.getImagingAttachmentCandidates(3);

    expect(requestedUrl()).toMatch(/\/attachment-candidates\?patient_id=3$/);
  });

  it('leaves the patient out when there is none, so the server uses your own', async () => {
    await candidateApi.getImagingAttachmentCandidates(undefined);

    expect(requestedUrl()).toMatch(/\/attachment-candidates$/);
  });
});
