import type { TFunction } from 'i18next';

export const ROLE_COLORS: Record<string, string> = {
  admin: 'red',
  user: 'blue',
  guest: 'gray',
  doctor: 'green',
  nurse: 'teal',
  staff: 'orange',
};

const ROLE_LABEL_KEYS = {
  admin: 'shared:labels.admin',
  user: 'shared:labels.user',
} as const;

const hasLabel = (role: string): role is keyof typeof ROLE_LABEL_KEYS =>
  Object.prototype.hasOwnProperty.call(ROLE_LABEL_KEYS, role);

/** The translated name of a role; roles without one are shown as stored. */
export const roleLabel = (t: TFunction<any>, role: string): string =>
  hasLabel(role) ? String(t(ROLE_LABEL_KEYS[role])) : role;
