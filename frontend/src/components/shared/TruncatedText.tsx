import { useState, type MouseEvent } from 'react';
import { Text, Tooltip } from '@mantine/core';

/** One line of text, with all of it on hover only when some of it is cut off. */
const TruncatedText = ({ text }: { text: string }) => {
  const [cutOff, setCutOff] = useState(false);

  // Measured on hover, so it follows the width the column has at that moment
  const measure = (event: MouseEvent<HTMLParagraphElement>) => {
    const element = event.currentTarget;
    // A wrapped line is cut off below, a single long word at the side. The
    // spare pixel absorbs rounding at fractional zoom levels
    setCutOff(
      element.scrollHeight > element.clientHeight + 1 ||
        element.scrollWidth > element.clientWidth + 1
    );
  };

  return (
    <Tooltip label={text} disabled={!cutOff} multiline w={300}>
      <Text size="sm" lineClamp={1} onMouseEnter={measure}>
        {text}
      </Text>
    </Tooltip>
  );
};

export default TruncatedText;
