import { Text } from '@mantine/core';
import { useDeviceName } from '../../hooks/useDeviceName';

interface DeviceLabelProps {
  userAgent: string | null | undefined;
  /** The entry was made by an agent, not from a browser. */
  agent?: boolean;
}

/** The browser and system an entry came from, with the raw user agent on hover. */
const DeviceLabel = ({ userAgent, agent = false }: DeviceLabelProps) => {
  const deviceName = useDeviceName();
  // An agent is named even when its client sent no user agent at all
  if (!userAgent && !agent) {
    return (
      <Text size="sm" c="dimmed">
        -
      </Text>
    );
  }
  return (
    <Text
      size="sm"
      title={userAgent ?? undefined}
      style={{ whiteSpace: 'nowrap' }}
    >
      {deviceName(userAgent, agent)}
    </Text>
  );
};

export default DeviceLabel;
