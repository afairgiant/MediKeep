import { useEffect, useState } from 'react';
import {
  getFeatureFlags,
  type FeatureFlags,
} from '../services/api/featuresApi';
import logger from '../services/logger';

const ALL_OFF: FeatureFlags = { mcp: false };

// Flags only change when the server restarts, so one successful load serves
// every component for the life of the page.
let cached: FeatureFlags | null = null;
let pending: Promise<FeatureFlags> | null = null;

/** Forget the loaded flags. For tests. */
export const resetFeatureFlagsCache = (): void => {
  cached = null;
  pending = null;
};

const loadFlags = (): Promise<FeatureFlags> => {
  if (!pending) {
    pending = getFeatureFlags()
      .then(flags => {
        cached = { ...ALL_OFF, ...flags };
        return cached;
      })
      .catch(error => {
        // Not cached, so the next mount retries (e.g. after signing in)
        pending = null;
        logger.error('feature_flags_load_failed', {
          component: 'useFeatureFlags',
          error: (error as Error)?.message,
        });
        return ALL_OFF;
      });
  }
  return pending;
};

interface UseFeatureFlags {
  flags: FeatureFlags;
  loading: boolean;
}

/**
 * The deployment's optional-feature flags. Every flag reads false until loaded,
 * and stays false if loading fails, so a feature is hidden rather than shown by
 * mistake.
 */
export function useFeatureFlags(): UseFeatureFlags {
  const [flags, setFlags] = useState<FeatureFlags>(cached ?? ALL_OFF);
  const [loading, setLoading] = useState(cached === null);

  useEffect(() => {
    if (cached) return undefined;
    let active = true;
    void loadFlags().then(result => {
      if (!active) return;
      setFlags(result);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  return { flags, loading };
}
