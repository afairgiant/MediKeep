import React from 'react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import render from '../../../test-utils/render';
import {
  stubLocation,
  stubWorkingSessionStorage,
} from '../../../test-utils/browserStubs';

vi.mock('../../adapters/ResponsiveModal', () => ({
  ResponsiveModal: ({
    opened,
    title,
    children,
  }: {
    opened: boolean;
    title: string;
    children: React.ReactNode;
  }) =>
    opened ? (
      <div role="dialog" aria-label={title}>
        {children}
      </div>
    ) : null,
}));

vi.mock('../../../services/api/mcpApi', () => ({
  getMcpStatus: vi.fn(),
  getMcpTokens: vi.fn(),
  setMcpEnabled: vi.fn(),
  setMcpAccess: vi.fn(),
  createMcpToken: vi.fn(),
  revokeMcpToken: vi.fn(),
}));

vi.mock('../../../services/api/patientApi', () => ({
  default: { getOwnedPatients: vi.fn() },
}));

vi.mock('../../../services/auth/simpleAuthService', () => ({
  authService: { initiateSSOLogin: vi.fn() },
}));

vi.mock('../../../utils/notifyTranslated', () => ({
  notifySuccess: vi.fn(),
  notifyError: vi.fn(),
}));

const formatDate = vi.fn((d: string) => d);
vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({ formatDate, formatDateTime: (d: string) => d }),
}));

import McpSettings from './McpSettings';
import {
  createMcpToken,
  getMcpStatus,
  getMcpTokens,
  revokeMcpToken,
  setMcpAccess,
  setMcpEnabled,
  type McpScopes,
  type McpStatus,
  type McpToken,
} from '../../../services/api/mcpApi';
import patientApi from '../../../services/api/patientApi';
import { authService } from '../../../services/auth/simpleAuthService';

// Levels beyond what the server offers today, so the controls can be exercised
const CATALOG: McpStatus['catalog'] = [
  { category: 'patient', levels: ['none', 'read', 'write'] },
  { category: 'vitals', levels: ['none', 'read', 'write', 'delete'] },
  { category: 'allergies', levels: ['none'] },
  { category: 'directory', levels: ['none', 'read'] },
  { category: 'documents', levels: ['none', 'read'] },
];

const status = (overrides: Partial<McpStatus> = {}): McpStatus => ({
  instance_enabled: true,
  allowed: true,
  enabled: true,
  access: { patient: 'read', vitals: 'write' },
  catalog: CATALOG,
  reauth: { method: 'password', code_required: false },
  notice: null,
  notice_at: null,
  default_token_days: 1,
  max_token_days: 365,
  ...overrides,
});

const token = (overrides: Partial<McpToken> = {}): McpToken => ({
  id: 7,
  name: 'Laptop',
  token_prefix: 'abc123',
  scopes: { patient: 'read', vitals: 'write' },
  patient_ids: [1],
  created_at: '2026-11-01T10:00:00Z',
  expires_at: '2027-01-30T10:00:00Z',
  last_used_at: null,
  last_client_name: null,
  ...overrides,
});

const PATIENTS = [
  { id: 1, first_name: 'Ann', last_name: 'One' },
  { id: 2, first_name: 'Bo', last_name: 'Two' },
];

const setup = (
  statusValue: McpStatus = status(),
  tokens: McpToken[] = [],
  patients = [PATIENTS[0]]
) => {
  vi.mocked(getMcpStatus).mockResolvedValue(statusValue);
  vi.mocked(getMcpTokens).mockResolvedValue(tokens);
  vi.mocked(patientApi.getOwnedPatients).mockResolvedValue(patients);
  return render(<McpSettings />, { authContextValue: { user: { id: 1 } } });
};

const loaded = () => screen.findByText('mcp.status.title');
const dialog = (name: string) => screen.getByRole('dialog', { name });
const row = (category: string) => screen.getByTestId(`mcp-row-${category}`);
const radio = (category: string, level: string) =>
  within(row(category)).getByRole('radio', {
    name: `settings:mcp.levels.${level}`,
  });
const click = (name: string) =>
  userEvent.click(screen.getByRole('button', { name }));

beforeEach(() => {
  vi.clearAllMocks();
  stubWorkingSessionStorage();
});

describe('loading, errors and empty states', () => {
  test('shows a placeholder while loading, then no tokens', async () => {
    setup();
    expect(screen.getByTestId('mcp-loading')).toBeInTheDocument();
    await loaded();
    expect(screen.getByText('settings:mcp.tokens.empty')).toBeInTheDocument();
  });

  test('a load failure can be retried', async () => {
    vi.mocked(getMcpStatus).mockRejectedValueOnce(new Error('down'));
    vi.mocked(getMcpTokens).mockResolvedValue([]);
    vi.mocked(patientApi.getOwnedPatients).mockResolvedValue(PATIENTS);
    vi.mocked(getMcpStatus).mockResolvedValue(status());
    render(<McpSettings />, { authContextValue: { user: { id: 1 } } });

    await userEvent.click(
      await screen.findByRole('button', { name: 'shared:labels.retry' })
    );

    await loaded();
  });
});

describe('switch, explanations and notices', () => {
  test('turns MCP on and off', async () => {
    setup(status({ enabled: false }));
    await loaded();
    vi.mocked(setMcpEnabled).mockResolvedValue(status({ enabled: true }));

    await userEvent.click(
      screen.getByRole('switch', { name: 'mcp.status.switchLabel' })
    );

    expect(setMcpEnabled).toHaveBeenCalledWith(true);
  });

  test.each([
    [
      { allowed: false },
      'mcp.status.notAllowed',
      'settings:mcp.tokens.needsAllowed',
    ],
    [
      { instance_enabled: false },
      'mcp.status.instanceOff',
      'settings:mcp.tokens.needsInstance',
    ],
  ])(
    'when unavailable (%o) it explains and disables',
    async (over, why, tokens) => {
      setup(status({ enabled: false, access: { vitals: 'read' }, ...over }));
      await loaded();

      expect(screen.getByText(why)).toBeInTheDocument();
      expect(screen.getByText(tokens)).toBeInTheDocument();
      expect(
        screen.getByRole('switch', { name: 'mcp.status.switchLabel' })
      ).toBeDisabled();
      expect(
        screen.getByRole('button', { name: 'settings:mcp.tokens.create' })
      ).toBeDisabled();
      // Access can still be narrowed, never widened
      expect(radio('vitals', 'none')).toBeEnabled();
      expect(radio('vitals', 'write')).toBeDisabled();
    }
  );

  test('a server reset or admin action shows a dated notice', async () => {
    setup(status({ notice: 'restore', notice_at: '2026-11-20T10:00:00Z' }));
    await loaded();

    expect(screen.getByTestId('mcp-notice')).toHaveTextContent(
      'mcp.notice.restore'
    );
    expect(formatDate).toHaveBeenCalledWith('2026-11-20T10:00:00Z');
  });

  test('"an administrator turned this off" goes once allowed again', async () => {
    setup(status({ notice: 'admin_disallowed', allowed: true }));
    await loaded();
    expect(screen.queryByTestId('mcp-notice')).not.toBeInTheDocument();
  });
});

describe('access matrix', () => {
  test('up and down move between rows without changing a level', async () => {
    setup();
    await loaded();
    const chosen = screen
      .getAllByRole<HTMLInputElement>('radio')
      .filter(input => input.checked && input.closest('.mcp-access-row'));

    chosen[0].focus();
    await userEvent.keyboard('{ArrowDown}');
    expect(chosen[1]).toHaveFocus();
    await userEvent.keyboard('{ArrowUp}{ArrowUp}');
    expect(chosen[0]).toHaveFocus();

    for (const input of chosen) expect(input).toBeChecked();
  });

  test('marks only the rows that differ from the saved access', async () => {
    setup();
    await loaded();
    const note = 'settings:mcp.matrix.savedLevel';
    expect(screen.queryByText(note)).not.toBeInTheDocument();

    await userEvent.click(radio('vitals', 'read'));
    expect(screen.getAllByText(note)).toHaveLength(1);
    expect(within(row('vitals')).getByText(note)).toBeInTheDocument();

    await click('mcp.matrix.discard');
    expect(screen.queryByText(note)).not.toBeInTheDocument();
  });

  test('offers only the catalog levels', async () => {
    setup();
    await loaded();

    expect(within(row('patient')).getAllByRole('radio')).toHaveLength(3);
    expect(within(row('vitals')).getAllByRole('radio')).toHaveLength(4);
    expect(
      within(row('allergies')).getByText('settings:mcp.matrix.notAvailable')
    ).toBeInTheDocument();
    expect(
      within(row('documents')).getByText('settings:mcp.matrix.readOnly')
    ).toBeInTheDocument();
    expect(
      within(row('patient')).queryByText('settings:mcp.matrix.readOnly')
    ).not.toBeInTheDocument();
  });

  test('"set all" then saving a wider matrix asks for the password', async () => {
    setup(status({ access: {} }));
    await loaded();
    vi.mocked(setMcpAccess).mockResolvedValue(status());

    await click('mcp.levels.delete');
    await click('mcp.matrix.save');
    const reauth = dialog('mcp.reauth.title');
    expect(setMcpAccess).not.toHaveBeenCalled();
    await userEvent.type(
      within(reauth).getByLabelText(/security.password.currentPassword/),
      'pw'
    );
    await userEvent.click(
      within(reauth).getByRole('button', { name: 'mcp.matrix.save' })
    );

    expect(setMcpAccess).toHaveBeenCalledWith(
      {
        patient: 'write',
        vitals: 'delete',
        directory: 'read',
        documents: 'read',
      },
      { current_password: 'pw' }
    );
  });

  test('narrowing saves without asking', async () => {
    setup(status({ access: { vitals: 'write' } }));
    await loaded();
    vi.mocked(setMcpAccess).mockResolvedValue(status({ access: {} }));

    await userEvent.click(radio('vitals', 'none'));
    await click('mcp.matrix.save');

    expect(setMcpAccess).toHaveBeenCalledWith({}, {});
    expect(
      screen.queryByRole('dialog', { name: 'mcp.reauth.title' })
    ).not.toBeInTheDocument();
  });

  test('warns before a change that would stop a multi-patient token', async () => {
    setup(status(), [token({ name: 'Family agent', patient_ids: [1, 2] })]);
    await loaded();
    vi.mocked(setMcpAccess).mockResolvedValue(status());

    await userEvent.click(radio('patient', 'none'));
    await click('mcp.matrix.save');
    const warning = dialog('mcp.matrix.warnTitle');
    expect(within(warning).getByText('Family agent')).toBeInTheDocument();
    expect(setMcpAccess).not.toHaveBeenCalled();
    await click('mcp.matrix.saveAnyway');

    expect(setMcpAccess).toHaveBeenCalledWith({ vitals: 'write' }, {});
  });
});

describe('tokens', () => {
  test('shows each token as one compact row and revokes it from there', async () => {
    setup(status({ access: { patient: 'read' } }), [
      token({ last_used_at: '2026-11-02T10:00:00Z', last_client_name: 'cli' }),
    ]);
    await loaded();
    vi.mocked(revokeMcpToken).mockResolvedValue({});
    vi.mocked(getMcpTokens).mockResolvedValue([]);

    const item = screen.getByTestId('mcp-token-7');
    expect(item).toHaveTextContent('mkp_abc123');
    expect(item).toHaveTextContent('settings:mcp.tokens.accessSame');
    expect(item).toHaveTextContent('settings:mcp.tokens.patientCount');
    expect(item).toHaveTextContent('settings:mcp.tokens.lastUsedBy');

    await click('settings:mcp.tokens.revokeNamed');
    await userEvent.click(
      within(dialog('settings:mcp.tokens.revokeTitle')).getByRole('button', {
        name: 'settings:mcp.tokens.revoke',
      })
    );

    expect(revokeMcpToken).toHaveBeenCalledWith(7);
    await screen.findByText('settings:mcp.tokens.empty');
  });

  const SUMMARIES: [string, McpScopes, McpScopes, string][] = [
    [
      'the same as the access settings',
      { patient: 'read' },
      { patient: 'read' },
      'accessSame',
    ],
    [
      'narrower than them',
      { patient: 'read', vitals: 'write' },
      { patient: 'read' },
      'accessRestricted',
    ],
    [
      'blocked entirely by them',
      { patient: 'read' },
      { vitals: 'read' },
      'accessNothing',
    ],
  ];

  test.each(SUMMARIES)(
    'summarises a token that is %s',
    async (_label, access, scopes, expected) => {
      setup(status({ access }), [token({ scopes })]);
      await loaded();

      expect(screen.getByTestId('mcp-token-7')).toHaveTextContent(
        `settings:mcp.tokens.${expected}`
      );
    }
  );

  describe('details', () => {
    const openDetails = async () => {
      await loaded();
      await click('settings:mcp.tokens.detailsNamed');
      return screen.findByRole('dialog', { name: 'Laptop' });
    };

    test('the overview names the patients, dates and client', async () => {
      setup(
        status(),
        [
          token({
            patient_ids: [1, 2],
            last_used_at: '2026-11-02T10:00:00Z',
            last_client_name: 'Some Client',
          }),
        ],
        PATIENTS
      );
      const details = await openDetails();

      expect(within(details).getByText('mkp_abc123…')).toBeInTheDocument();
      expect(within(details).getByText('Ann One')).toBeInTheDocument();
      expect(within(details).getByText('Bo Two')).toBeInTheDocument();
      expect(within(details).getByText('Some Client')).toBeInTheDocument();
      expect(
        within(details).getByText('settings:mcp.tokenDetails.clientNote')
      ).toBeInTheDocument();
    });

    test('a token that never connected has no client to show', async () => {
      setup(status(), [token()]);
      const details = await openDetails();

      expect(
        within(details).getByText('settings:mcp.tokens.neverUsed')
      ).toBeInTheDocument();
      expect(
        within(details).queryByText('settings:mcp.tokenDetails.clientNote')
      ).not.toBeInTheDocument();
    });

    test('the access tab lists record types by what the token can do', async () => {
      setup(status(), [token()]);
      const details = await openDetails();
      await userEvent.click(
        within(details).getByRole('tab', {
          name: /settings:mcp.tokenDetails.tabs.access/,
        })
      );

      const panel = within(details).getByRole('tabpanel');
      // A token that matches the user's access needs no explanation
      expect(
        within(panel).queryByText(/settings:mcp.tokenDetails.intro/)
      ).not.toBeInTheDocument();
      expect(
        within(panel).getByText('settings:mcp.levels.write')
      ).toBeInTheDocument();
      expect(
        within(panel).getByText('settings:mcp.levels.read')
      ).toBeInTheDocument();
      // Directory could be granted but is not; allergies cannot be granted at all
      expect(
        within(panel).getByText('settings:mcp.tokenDetails.noAccess')
      ).toBeInTheDocument();
      expect(within(panel).getByText(/directory/)).toBeInTheDocument();
      expect(within(panel).queryByText(/allergies/)).not.toBeInTheDocument();
    });

    test.each([
      ['narrower than the access settings', { patient: 'read' }, 'restricted'],
      ['blocked entirely by them', { allergies: 'read' }, 'nothing'],
    ] as [string, McpScopes, string][])(
      'a token that is %s says so on the access tab',
      async (_label, scopes, kind) => {
        setup(status({ access: { patient: 'read', vitals: 'write' } }), [
          token({ scopes }),
        ]);
        const details = await openDetails();
        await userEvent.click(
          within(details).getByRole('tab', {
            name: /settings:mcp.tokenDetails.tabs.access/,
          })
        );

        expect(
          within(details).getByText(`settings:mcp.tokenDetails.intro.${kind}`)
        ).toBeInTheDocument();
      }
    );

    test('it says which access the settings now block, apart from what it was given', async () => {
      setup(status({ access: { patient: 'read', vitals: 'read' } }), [token()]);
      const details = await openDetails();
      await userEvent.click(
        within(details).getByRole('tab', {
          name: /settings:mcp.tokenDetails.tabs.access/,
        })
      );

      expect(
        within(details).getByText('settings:mcp.tokenDetails.blocked')
      ).toBeInTheDocument();
    });

    test('revoking asks inside the dialog, and cancelling changes nothing', async () => {
      setup(status(), [token()]);
      const details = await openDetails();

      await userEvent.click(
        within(details).getByRole('button', {
          name: 'settings:mcp.tokens.revoke',
        })
      );
      const confirm = within(details).getByRole('group', {
        name: 'settings:mcp.tokens.revokeTitle',
      });
      await userEvent.click(
        within(confirm).getByRole('button', { name: 'shared:fields.cancel' })
      );

      expect(revokeMcpToken).not.toHaveBeenCalled();
      expect(
        within(details).queryByRole('group', {
          name: 'settings:mcp.tokens.revokeTitle',
        })
      ).not.toBeInTheDocument();
    });

    test('confirming revokes the token, closes the dialog and refreshes the list', async () => {
      setup(status(), [token()]);
      const details = await openDetails();
      vi.mocked(revokeMcpToken).mockResolvedValue({});
      vi.mocked(getMcpTokens).mockResolvedValue([]);

      await userEvent.click(
        within(details).getByRole('button', {
          name: 'settings:mcp.tokens.revoke',
        })
      );
      await userEvent.click(
        within(
          within(details).getByRole('group', {
            name: 'settings:mcp.tokens.revokeTitle',
          })
        ).getByRole('button', { name: 'settings:mcp.tokens.revoke' })
      );

      expect(revokeMcpToken).toHaveBeenCalledWith(7);
      await screen.findByText('settings:mcp.tokens.empty');
      await waitFor(() =>
        expect(
          screen.queryByRole('dialog', { name: 'Laptop' })
        ).not.toBeInTheDocument()
      );
    });
  });

  test('shows a token whose expiry has passed since loading as expired', async () => {
    setup(status(), [
      token({ id: 7, expires_at: '2020-01-01T00:00:00Z' }),
      token({ id: 8, expires_at: '2099-01-01T00:00:00Z' }),
    ]);
    await loaded();

    expect(screen.getByTestId('mcp-token-7')).toHaveTextContent(
      'settings:mcp.tokens.expired'
    );
    expect(screen.getByTestId('mcp-token-8')).toHaveTextContent(
      'settings:mcp.tokens.expires'
    );
  });

  test('none can be created until agents have some access', async () => {
    setup(status({ access: {} }));
    await loaded();

    expect(
      screen.getByText('settings:mcp.tokens.needsAccess')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'settings:mcp.tokens.create' })
    ).toBeDisabled();
  });
});

describe('creating a token', () => {
  const openWizard = async () => {
    await click('settings:mcp.tokens.create');
    return dialog('settings:mcp.wizard.title');
  };
  const nameAndNext = async () => {
    await userEvent.type(
      screen.getByLabelText(/settings:mcp.wizard.name(?!Help)/),
      'Laptop'
    );
    await click('settings:mcp.wizard.next');
  };
  const confirmWithPassword = async () => {
    await userEvent.type(
      screen.getByLabelText(/security.password.currentPassword/),
      'pw'
    );
    await click('settings:mcp.wizard.create');
  };
  const created = { token: token(), secret: 'mkp_the-secret' };

  test('defaults to the whole access and shows the secret once', async () => {
    setup();
    await loaded();
    vi.mocked(createMcpToken).mockResolvedValue(created);

    await openWizard();
    await nameAndNext();
    await click('settings:mcp.wizard.next'); // the only patient is preselected
    await click('settings:mcp.wizard.next'); // not restricted
    await confirmWithPassword();

    expect(createMcpToken).toHaveBeenCalledWith({
      name: 'Laptop',
      expires_in_days: 1,
      patient_ids: [1],
      current_password: 'pw',
    });
    expect(await screen.findByTestId('mcp-secret')).toHaveTextContent(
      'mkp_the-secret'
    );
    await click('settings:mcp.wizard.done');
    expect(screen.queryByText('mkp_the-secret')).not.toBeInTheDocument();
    await openWizard();
    expect(screen.queryByText('mkp_the-secret')).not.toBeInTheDocument();
  });

  test('creating a token clears the revoked notice without a reload', async () => {
    setup(
      status({ notice: 'admin_revoked', notice_at: '2026-11-20T10:00:00Z' })
    );
    await loaded();
    expect(screen.getByTestId('mcp-notice')).toBeInTheDocument();
    vi.mocked(createMcpToken).mockResolvedValue(created);
    vi.mocked(getMcpStatus).mockResolvedValue(status());

    await openWizard();
    await nameAndNext();
    await click('settings:mcp.wizard.next');
    await click('settings:mcp.wizard.next');
    await confirmWithPassword();

    await waitFor(() =>
      expect(screen.queryByTestId('mcp-notice')).not.toBeInTheDocument()
    );
  });

  test('a failed refresh keeps the secret on screen', async () => {
    setup();
    await loaded();
    vi.mocked(createMcpToken).mockResolvedValue(created);

    await openWizard();
    await nameAndNext();
    await click('settings:mcp.wizard.next');
    await click('settings:mcp.wizard.next');
    vi.mocked(getMcpStatus).mockRejectedValue(new Error('down'));
    await confirmWithPassword();

    expect(await screen.findByTestId('mcp-secret')).toBeInTheDocument();
  });

  test('restricting can only go down from the access settings', async () => {
    setup();
    await loaded();
    vi.mocked(createMcpToken).mockResolvedValue(created);

    const wizard = await openWizard();
    await nameAndNext();
    await click('settings:mcp.wizard.next');
    await userEvent.click(
      within(wizard).getByRole('switch', {
        name: 'settings:mcp.wizard.restrict',
      })
    );
    const vitals = within(wizard).getByTestId('mcp-row-vitals');
    // Access is read & write, so "full" is not offered
    expect(within(vitals).getAllByRole('radio')).toHaveLength(3);
    expect(
      within(wizard).queryByTestId('mcp-row-directory')
    ).not.toBeInTheDocument();
    await userEvent.click(
      within(vitals).getByRole('radio', { name: 'settings:mcp.levels.read' })
    );
    await click('settings:mcp.wizard.next');
    await confirmWithPassword();

    expect(createMcpToken).toHaveBeenCalledWith(
      expect.objectContaining({ scopes: { patient: 'read', vitals: 'read' } })
    );
  });

  test('several patients force read access to patient details', async () => {
    setup(status(), [], PATIENTS);
    await loaded();
    vi.mocked(createMcpToken).mockResolvedValue(created);

    const wizard = await openWizard();
    await nameAndNext();
    await userEvent.click(within(wizard).getByLabelText('Ann One'));
    await userEvent.click(within(wizard).getByLabelText('Bo Two'));
    await click('settings:mcp.wizard.next');
    await userEvent.click(
      within(wizard).getByRole('switch', {
        name: 'settings:mcp.wizard.restrict',
      })
    );
    for (const option of within(
      within(wizard).getByTestId('mcp-row-patient')
    ).getAllByRole('radio')) {
      expect(option).toBeDisabled();
    }
    await click('settings:mcp.wizard.next');
    await confirmWithPassword();

    expect(createMcpToken).toHaveBeenCalledWith(
      expect.objectContaining({
        patient_ids: [1, 2],
        scopes: { patient: 'read', vitals: 'write' },
      })
    );
  });

  test('several patients are refused without patient access', async () => {
    setup(status({ access: { vitals: 'read' } }), [], PATIENTS);
    await loaded();

    const wizard = await openWizard();
    await nameAndNext();
    await userEvent.click(within(wizard).getByLabelText('Ann One'));
    await userEvent.click(within(wizard).getByLabelText('Bo Two'));

    expect(
      screen.getByText('settings:mcp.errors.patient_read_required')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'settings:mcp.wizard.next' })
    ).toBeDisabled();
  });

  test('an SSO account signs in again and comes back to the confirm step', async () => {
    const assign = stubLocation('/settings', '?tab=mcp');
    const ssoStatus = status({
      reauth: { method: 'recent_sign_in', code_required: false },
    });
    const first = setup(ssoStatus);
    await loaded();
    vi.mocked(createMcpToken).mockRejectedValueOnce(
      Object.assign(new Error('x'), { errorCode: 'reauth_required' })
    );
    vi.mocked(authService.initiateSSOLogin).mockResolvedValue({
      auth_url: 'https://idp.example/auth',
      state: 'state-1',
    });

    await openWizard();
    await nameAndNext();
    await click('settings:mcp.wizard.next');
    await click('settings:mcp.wizard.next');
    await click('settings:mcp.wizard.create');
    await userEvent.click(
      await screen.findByRole('button', { name: 'mcp.reauth.signInAgain' })
    );

    expect(authService.initiateSSOLogin).toHaveBeenCalledWith(
      '/settings?tab=mcp'
    );
    await waitFor(() =>
      expect(assign).toHaveBeenCalledWith('https://idp.example/auth')
    );

    expect(sessionStorage.getItem('medikeep_sso_reauth_state')).toBe('state-1');

    // Back from the provider: the page loads afresh
    first.unmount();
    vi.mocked(createMcpToken).mockResolvedValue(created);
    setup(ssoStatus);
    await screen.findByRole('dialog', { name: 'settings:mcp.wizard.title' });
    expect(screen.getByText('settings:mcp.wizard.summary')).toBeInTheDocument();
    await click('settings:mcp.wizard.create');
    expect(createMcpToken).toHaveBeenLastCalledWith({
      name: 'Laptop',
      expires_in_days: 1,
      patient_ids: [1],
    });
  });

  test("another user's saved draft is ignored", async () => {
    sessionStorage.setItem(
      'medikeep_mcp_draft',
      JSON.stringify({
        userId: 99,
        savedAt: Date.now(),
        draft: { kind: 'token', token: {} },
      })
    );
    setup();
    await loaded();

    expect(
      screen.queryByRole('dialog', { name: 'settings:mcp.wizard.title' })
    ).not.toBeInTheDocument();
  });
});
