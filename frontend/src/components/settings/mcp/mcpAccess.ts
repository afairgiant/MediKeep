/**
 * Rules for MCP access levels shared by the Settings MCP components.
 */
import type {
  McpCatalogEntry,
  McpLevel,
  McpScopes,
  McpToken,
} from '../../../services/api/mcpApi';

export const LEVELS: readonly McpLevel[] = ['none', 'read', 'write', 'delete'];

export const rank = (level: McpLevel | undefined): number =>
  LEVELS.indexOf(level ?? 'none');

export const levelOf = (scopes: McpScopes, category: string): McpLevel =>
  scopes[category] ?? 'none';

/** The highest level the server offers for a record type. */
export const maxLevel = (entry: McpCatalogEntry): McpLevel =>
  entry.levels.reduce<McpLevel>(
    (highest, level) => (rank(level) > rank(highest) ? level : highest),
    'none'
  );

/** Scopes without their "none" entries. */
export const normalize = (scopes: McpScopes): McpScopes =>
  Object.fromEntries(
    Object.entries(scopes).filter(([, level]) => level !== 'none')
  );

export const sameScopes = (a: McpScopes, b: McpScopes): boolean => {
  const left = normalize(a);
  const right = normalize(b);
  const keys = Object.keys(left);
  return (
    keys.length === Object.keys(right).length &&
    keys.every(key => left[key] === right[key])
  );
};

/** Whether `next` gives any record type more than `previous` does. */
export const widens = (next: McpScopes, previous: McpScopes): boolean =>
  Object.keys(next).some(
    category => rank(next[category]) > rank(previous[category])
  );

/** The lower of the two levels for every record type. */
export const intersect = (a: McpScopes, b: McpScopes): McpScopes =>
  normalize(
    Object.fromEntries(
      Object.keys(a).map(category => [
        category,
        rank(a[category]) <= rank(b[category])
          ? levelOf(a, category)
          : levelOf(b, category),
      ])
    )
  );

/** Each record type set to `level`, or to the highest it allows below that. */
export const setAll = (
  catalog: McpCatalogEntry[],
  level: McpLevel,
  ceiling?: McpScopes
): McpScopes =>
  normalize(
    Object.fromEntries(
      catalog.map(entry => {
        const limit = ceiling
          ? levelOf(ceiling, entry.category)
          : maxLevel(entry);
        return [entry.category, rank(level) < rank(limit) ? level : limit];
      })
    )
  );

/**
 * Tokens that stop working if the access matrix changes from `current` to `next`:
 * with several patients and no read access to patient details, an agent cannot
 * tell them apart, so it reaches none of them.
 */
export const tokensLosingPatients = (
  tokens: McpToken[],
  current: McpScopes,
  next: McpScopes
): McpToken[] =>
  tokens.filter(
    token =>
      token.patient_ids.length > 1 &&
      rank(intersect(token.scopes, current).patient) >= rank('read') &&
      rank(intersect(token.scopes, next).patient) < rank('read')
  );

export interface TokenAccess {
  /** What the token can do now: its own scopes within today's access settings. */
  effective: McpScopes;
  kind: 'nothing' | 'same' | 'restricted';
  /** Record types the token reaches, and how many the server can grant at all. */
  count: number;
  total: number;
  /** Record types the token was given that the access settings now block. */
  blocked: string[];
}

export const tokenAccess = (
  token: McpToken,
  access: McpScopes,
  catalog: McpCatalogEntry[]
): TokenAccess => {
  const effective = intersect(token.scopes, access);
  const count = Object.keys(effective).length;
  const kind =
    count === 0
      ? 'nothing'
      : sameScopes(effective, access)
        ? 'same'
        : 'restricted';
  return {
    effective,
    kind,
    count,
    total: catalog.filter(entry => maxLevel(entry) !== 'none').length,
    blocked: Object.keys(normalize(token.scopes)).filter(
      category => rank(token.scopes[category]) > rank(effective[category])
    ),
  };
};

const GROUPS: Record<string, string[]> = {
  patient: ['patient'],
  other: ['insurance', 'emergency_contacts', 'documents', 'directory'],
};

export const CATEGORY_GROUPS = ['patient', 'records', 'other'] as const;

export type CategoryGroup = (typeof CATEGORY_GROUPS)[number];

export const groupOf = (category: string): CategoryGroup => {
  if (GROUPS.patient.includes(category)) return 'patient';
  return GROUPS.other.includes(category) ? 'other' : 'records';
};

// Record types that already have a translated name elsewhere
const SHARED_LABELS: Record<string, string> = {
  allergies: 'allergies',
  conditions: 'conditions',
  medications: 'medications',
  lab_results: 'lab_results',
  immunizations: 'immunizations',
  procedures: 'procedures',
  injuries: 'injuries',
  symptoms: 'symptoms',
  vitals: 'vitals',
  encounters: 'visit_history',
  treatments: 'treatments',
  medical_equipment: 'medical_equipment',
  insurance: 'insurance',
  emergency_contacts: 'emergency_contacts',
  family_history: 'family_history',
  blood_donations: 'blood_donations',
};

export const categoryLabelKey = (category: string): string =>
  SHARED_LABELS[category]
    ? `shared:categories.${SHARED_LABELS[category]}`
    : `settings:mcp.categories.${category}`;

/** Plain HTTP to anything but this machine sends tokens and records unencrypted. */
export const isInsecurePage = (): boolean => {
  const { protocol, hostname } = window.location;
  return (
    protocol === 'http:' &&
    !['localhost', '127.0.0.1', '[::1]'].includes(hostname)
  );
};
