import { useTranslation } from 'react-i18next';
import { Text, Tooltip } from '@mantine/core';

/** The actor type of an entry an agent made through an AI access (MCP) token. */
export const ACTOR_MCP = 'mcp';

/** The fields of an activity entry that say an agent made it. */
export interface AgentActivity {
  actor_type?: string | null;
  agent_token_name?: string | null;
  agent_client?: string | null;
}

// Long enough that a list keeps its shape; the full text shows on hover
const CLAMP_CHARS = 40;

interface AgentLabelProps {
  entry: AgentActivity;
  size?: 'xs' | 'sm';
  /** Shows all of it, where there is room, with nothing left for a hover. */
  full?: boolean;
}

/**
 * Who is behind an entry an agent made: "via MCP: token (client)". Shows nothing
 * for a person's entry. The token and client may be missing, because they are only
 * given to the token's owner and to administrators.
 */
const AgentLabel = ({ entry, size = 'xs', full = false }: AgentLabelProps) => {
  const { t } = useTranslation('shared');
  if (entry.actor_type !== ACTOR_MCP) return null;

  const token = entry.agent_token_name;
  const client = entry.agent_client;
  let text: string;
  if (token && client) {
    text = t('agent.viaMcpClient', 'via MCP: {{token}} ({{client}})', {
      token,
      client,
    });
  } else if (token) {
    text = t('agent.viaMcp', 'via MCP: {{token}}', { token });
  } else {
    text = t('agent.viaMcpUnknown', 'via MCP');
  }

  if (full) {
    return (
      <Text size={size} c="dimmed" style={{ wordBreak: 'break-word' }}>
        {text}
      </Text>
    );
  }

  return (
    <Tooltip
      label={text}
      disabled={text.length <= CLAMP_CHARS}
      multiline
      w={300}
    >
      <Text size={size} c="dimmed" lineClamp={2}>
        {text}
      </Text>
    </Tooltip>
  );
};

export default AgentLabel;
