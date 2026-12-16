/**
 * API service for the deployment's optional-feature flags
 */
import { apiService } from './index';

export interface FeatureFlags {
  mcp: boolean;
}

export const getFeatureFlags = (signal?: AbortSignal): Promise<FeatureFlags> =>
  apiService.get('/features', { signal });
