import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import AgentLabel, { type AgentActivity } from './AgentLabel';

const show = (entry: AgentActivity) =>
  render(
    <MantineProvider>
      <AgentLabel entry={entry} />
    </MantineProvider>
  );

describe('AgentLabel', () => {
  it('names the token and the client', () => {
    show({
      actor_type: 'mcp',
      agent_token_name: 'Laptop',
      agent_client: 'Claude Desktop',
    });

    expect(
      screen.getByText('via MCP: Laptop (Claude Desktop)')
    ).toBeInTheDocument();
  });

  it('names the token alone when no client was reported', () => {
    show({ actor_type: 'mcp', agent_token_name: 'Laptop', agent_client: null });

    expect(screen.getByText('via MCP: Laptop')).toBeInTheDocument();
  });

  it('still says an agent acted when its names are not given', () => {
    show({ actor_type: 'mcp', agent_token_name: null, agent_client: null });

    expect(screen.getByText('via MCP')).toBeInTheDocument();
  });

  it.each([
    { actor_type: null },
    { actor_type: undefined },
    { actor_type: 'human' },
    // Names alone never make an entry an agent's
    { actor_type: null, agent_token_name: 'Laptop', agent_client: 'Cursor' },
  ])("shows nothing for a person's entry (%o)", entry => {
    show(entry);

    expect(screen.queryByText(/via MCP|Laptop|Cursor/)).not.toBeInTheDocument();
  });
});
