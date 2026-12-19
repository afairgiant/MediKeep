import BaseApiService from './baseApi';
import logger from '../logger';

/**
 * Symptom severity levels matching backend SymptomSeverity enum
 */
export type SymptomSeverity = 'mild' | 'moderate' | 'severe' | 'critical';

/**
 * Symptom status matching backend SymptomStatus enum
 */
export type SymptomStatus = 'active' | 'resolved' | 'recurring';

/**
 * Time of day for symptom occurrence
 */
export type TimeOfDay = 'morning' | 'afternoon' | 'evening' | 'night';

/**
 * Impact level for symptom occurrence
 */
export type ImpactLevel =
  | 'no_impact'
  | 'mild'
  | 'moderate'
  | 'severe'
  | 'debilitating';

// ============================================================================
// Symptom (Parent Definition) Interfaces
// ============================================================================

/**
 * Symptom definition (parent record)
 */
export interface Symptom {
  id: number;
  patient_id: number;
  symptom_name: string;
  category?: string;
  status: SymptomStatus;
  is_chronic: boolean;
  typical_triggers?: string[];
  general_notes?: string;
  tags?: string[];
  first_occurrence_date: string; // ISO date string
  last_occurrence_date?: string; // ISO date string
  resolved_date?: string; // ISO date string
  occurrence_count?: number;
  created_at: string; // ISO datetime string
  updated_at: string; // ISO datetime string
}

/**
 * Data for creating a new symptom definition
 */
export interface SymptomCreate {
  patient_id: number;
  symptom_name: string;
  category?: string;
  status?: SymptomStatus;
  is_chronic?: boolean;
  typical_triggers?: string[];
  general_notes?: string;
  tags?: string[];
  first_occurrence_date: string; // ISO date string
  resolved_date?: string; // ISO date string
}

/**
 * Data for updating a symptom definition
 */
export interface SymptomUpdate {
  symptom_name?: string;
  category?: string;
  status?: SymptomStatus;
  is_chronic?: boolean;
  resolved_date?: string | null; // ISO date string, null to clear
  typical_triggers?: string[];
  general_notes?: string;
  tags?: string[];
}

// ============================================================================
// Symptom Occurrence (Individual Episodes) Interfaces
// ============================================================================

/**
 * Symptom occurrence (individual episode)
 */
export interface SymptomOccurrence {
  id: number;
  symptom_id: number;
  occurrence_date: string; // ISO date string
  severity: SymptomSeverity;
  pain_scale?: number; // 0-10
  duration?: string;
  time_of_day?: TimeOfDay; // Legacy field
  occurrence_time?: string; // HH:MM:SS format
  location?: string;
  triggers?: string[];
  relief_methods?: string[];
  associated_symptoms?: string[];
  impact_level?: ImpactLevel;
  resolved_date?: string; // ISO date string
  resolved_time?: string; // HH:MM:SS format
  resolution_notes?: string;
  notes?: string;
  created_at: string; // ISO datetime string
  updated_at: string; // ISO datetime string
}

/**
 * Data for creating a new symptom occurrence
 */
export interface SymptomOccurrenceCreate {
  symptom_id: number;
  occurrence_date: string;
  severity: SymptomSeverity;
  pain_scale?: number;
  duration?: string;
  time_of_day?: TimeOfDay; // Legacy field
  occurrence_time?: string; // HH:MM:SS format
  location?: string;
  triggers?: string[];
  relief_methods?: string[];
  associated_symptoms?: string[];
  impact_level?: ImpactLevel;
  resolved_date?: string;
  resolved_time?: string;
  resolution_notes?: string;
  notes?: string;
}

/**
 * Data for updating a symptom occurrence
 */
export interface SymptomOccurrenceUpdate {
  occurrence_date?: string;
  severity?: SymptomSeverity;
  pain_scale?: number;
  duration?: string;
  time_of_day?: TimeOfDay; // Legacy field
  occurrence_time?: string; // HH:MM:SS format
  location?: string;
  triggers?: string[];
  relief_methods?: string[];
  associated_symptoms?: string[];
  impact_level?: ImpactLevel;
  resolved_date?: string;
  resolved_time?: string;
  resolution_notes?: string;
  notes?: string;
}

// ============================================================================
// Stats & Timeline Interfaces
// ============================================================================

/**
 * Symptom statistics response
 */
export interface SymptomStats {
  total_symptoms: number;
  active_symptoms: number;
  resolved_symptoms: number;
  chronic_symptoms: number;
  total_occurrences: number;
  most_frequent_symptom?: string;
  most_frequent_count?: number;
}

/**
 * Timeline data point
 */
export interface TimelineDataPoint {
  date: string;
  symptom_name: string;
  severity: SymptomSeverity;
  pain_scale?: number;
  occurrence_id: number;
  symptom_id: number;
  duration?: string | null;
  location?: string | null;
  time_of_day?: TimeOfDay | null; // Legacy field
  occurrence_time?: string | null; // HH:MM:SS format
  impact_level?: ImpactLevel | null;
  triggers?: string[] | null;
  relief_methods?: string[] | null;
  associated_symptoms?: string[] | null;
  notes?: string | null;
  resolved_date?: string | null;
  resolved_time?: string | null; // HH:MM:SS format
  resolution_notes?: string | null;
  created_at?: string;
  updated_at?: string;
  symptom_status: SymptomStatus;
}

/**
 * Filter parameters for symptom queries
 */
export interface SymptomFilters {
  patient_id?: number;
  status?: SymptomStatus;
  search?: string;
  skip?: number;
  limit?: number;
}

/**
 * Symptom API Service
 * Handles all API calls related to symptom tracking with two-level hierarchy:
 * - Symptom (parent definition)
 * - SymptomOccurrence (individual episodes)
 */
class SymptomApiService extends BaseApiService {
  constructor() {
    super('/symptoms');
  }

  // ============================================================================
  // Symptom Definition (Parent) Methods
  // ============================================================================

  /**
   * Get all symptom definitions with optional filters
   */
  async getAll(
    filters: SymptomFilters = {},
    signal?: AbortSignal
  ): Promise<Symptom[]> {
    try {
      logger.debug('symptom_api_get_all', {
        filters,
        component: 'SymptomApiService',
      });

      const params: Record<string, string> = {};

      if (filters.patient_id !== undefined)
        params.patient_id = String(filters.patient_id);
      if (filters.status) params.status = filters.status;
      if (filters.search) params.search = filters.search;
      if (filters.skip !== undefined) params.skip = String(filters.skip);
      if (filters.limit !== undefined) params.limit = String(filters.limit);

      const response = await this.get('/', { params, signal });

      logger.info('symptom_api_get_all_success', {
        count: response?.length || 0,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_get_all_error', {
        error: error.message,
        filters,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Get a single symptom definition by ID
   */
  async getById(id: number, signal?: AbortSignal): Promise<Symptom> {
    try {
      logger.debug('symptom_api_get_by_id', {
        id,
        component: 'SymptomApiService',
      });

      const response = await this.get(`/${id}`, { signal });

      logger.info('symptom_api_get_by_id_success', {
        id,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_get_by_id_error', {
        id,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Create a new symptom definition
   */
  async create(data: SymptomCreate, signal?: AbortSignal): Promise<Symptom> {
    try {
      logger.info('symptom_api_create', {
        symptomName: data.symptom_name,
        isChronic: data.is_chronic,
        component: 'SymptomApiService',
      });

      const response = await this.post('/', data, { signal });

      logger.info('symptom_api_create_success', {
        id: response?.id,
        symptomName: data.symptom_name,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_create_error', {
        symptomName: data.symptom_name,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Update an existing symptom definition
   */
  async update(
    id: number,
    data: SymptomUpdate,
    signal?: AbortSignal
  ): Promise<Symptom> {
    try {
      logger.info('symptom_api_update', {
        id,
        updates: Object.keys(data),
        component: 'SymptomApiService',
      });

      const response = await this.put(`/${id}`, data, { signal });

      logger.info('symptom_api_update_success', {
        id,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_update_error', {
        id,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Delete a symptom definition (and all its occurrences via cascade)
   */
  async delete(id: number, signal?: AbortSignal): Promise<void> {
    try {
      logger.info('symptom_api_delete', {
        id,
        component: 'SymptomApiService',
      });

      await super.delete(`/${id}`, { signal });

      logger.info('symptom_api_delete_success', {
        id,
        component: 'SymptomApiService',
      });
    } catch (error: any) {
      logger.error('symptom_api_delete_error', {
        id,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  // ============================================================================
  // Symptom Occurrence (Individual Episodes) Methods
  // ============================================================================

  /**
   * Log a new occurrence/episode of a symptom
   */
  async createOccurrence(
    symptomId: number,
    data: Omit<SymptomOccurrenceCreate, 'symptom_id'>,
    signal?: AbortSignal
  ): Promise<SymptomOccurrence> {
    try {
      logger.info('symptom_api_create_occurrence', {
        symptomId,
        severity: data.severity,
        component: 'SymptomApiService',
      });

      const response = await this.post(`/${symptomId}/occurrences`, data, {
        signal,
      });

      logger.info('symptom_api_create_occurrence_success', {
        symptomId,
        occurrenceId: response?.id,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_create_occurrence_error', {
        symptomId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Get all occurrences for a specific symptom
   */
  async getOccurrences(
    symptomId: number,
    skip: number = 0,
    limit?: number,
    signal?: AbortSignal
  ): Promise<SymptomOccurrence[]> {
    try {
      logger.debug('symptom_api_get_occurrences', {
        symptomId,
        skip,
        limit,
        component: 'SymptomApiService',
      });

      const params: Record<string, string> = { skip: String(skip) };
      // Without a limit the endpoint returns every occurrence
      if (limit !== undefined) params.limit = String(limit);

      const response = await this.get(`/${symptomId}/occurrences`, {
        params,
        signal,
      });

      logger.info('symptom_api_get_occurrences_success', {
        symptomId,
        count: response?.length || 0,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_get_occurrences_error', {
        symptomId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Get a specific symptom occurrence by ID
   */
  async getOccurrence(
    symptomId: number,
    occurrenceId: number,
    signal?: AbortSignal
  ): Promise<SymptomOccurrence> {
    try {
      logger.debug('symptom_api_get_occurrence', {
        symptomId,
        occurrenceId,
        component: 'SymptomApiService',
      });

      const response = await this.get(
        `/${symptomId}/occurrences/${occurrenceId}`,
        { signal }
      );

      logger.info('symptom_api_get_occurrence_success', {
        symptomId,
        occurrenceId,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_get_occurrence_error', {
        symptomId,
        occurrenceId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Update a symptom occurrence
   */
  async updateOccurrence(
    symptomId: number,
    occurrenceId: number,
    data: SymptomOccurrenceUpdate,
    signal?: AbortSignal
  ): Promise<SymptomOccurrence> {
    try {
      logger.info('symptom_api_update_occurrence', {
        symptomId,
        occurrenceId,
        updates: Object.keys(data),
        component: 'SymptomApiService',
      });

      const response = await this.put(
        `/${symptomId}/occurrences/${occurrenceId}`,
        data,
        { signal }
      );

      logger.info('symptom_api_update_occurrence_success', {
        symptomId,
        occurrenceId,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_update_occurrence_error', {
        symptomId,
        occurrenceId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Delete a symptom occurrence
   */
  async deleteOccurrence(
    symptomId: number,
    occurrenceId: number,
    signal?: AbortSignal
  ): Promise<void> {
    try {
      logger.info('symptom_api_delete_occurrence', {
        symptomId,
        occurrenceId,
        component: 'SymptomApiService',
      });

      await super.delete(`/${symptomId}/occurrences/${occurrenceId}`, {
        signal,
      });

      logger.info('symptom_api_delete_occurrence_success', {
        symptomId,
        occurrenceId,
        component: 'SymptomApiService',
      });
    } catch (error: any) {
      logger.error('symptom_api_delete_occurrence_error', {
        symptomId,
        occurrenceId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  // ============================================================================
  // Stats & Timeline Methods
  // ============================================================================

  /**
   * Get symptom statistics for a patient
   */
  async getStats(
    patientId?: number,
    signal?: AbortSignal
  ): Promise<SymptomStats> {
    try {
      logger.debug('symptom_api_get_stats', {
        patientId,
        component: 'SymptomApiService',
      });

      const params: Record<string, string> = {};
      if (patientId !== undefined) params.patient_id = String(patientId);

      const response = await this.get('/stats', { params, signal });

      logger.info('symptom_api_get_stats_success', {
        totalSymptoms: response?.total_symptoms,
        activeSymptoms: response?.active_symptoms,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_get_stats_error', {
        patientId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  /**
   * Get symptom timeline data for visualization
   */
  async getTimeline(
    patientId?: number,
    startDate?: string,
    endDate?: string,
    signal?: AbortSignal
  ): Promise<TimelineDataPoint[]> {
    try {
      logger.debug('symptom_api_get_timeline', {
        patientId,
        startDate,
        endDate,
        component: 'SymptomApiService',
      });

      const params: Record<string, string> = {};
      if (patientId !== undefined) params.patient_id = String(patientId);
      if (startDate) params.start_date = startDate;
      if (endDate) params.end_date = endDate;

      const response = await this.get('/timeline', { params, signal });

      logger.info('symptom_api_get_timeline_success', {
        patientId,
        dataPointCount: response?.length || 0,
        component: 'SymptomApiService',
      });

      return response;
    } catch (error: any) {
      logger.error('symptom_api_get_timeline_error', {
        patientId,
        error: error.message,
        component: 'SymptomApiService',
      });
      throw error;
    }
  }

  // ============================================================================
  // Links to conditions, medications and treatments. `kind` is the route segment
  // ("conditions"); a link is addressed by the linked record's id.
  // ============================================================================

  getLinks(symptomId: number, kind: string, signal?: AbortSignal) {
    return this.get(`/${symptomId}/${kind}`, { signal });
  }

  createLink(symptomId: number, kind: string, data: object) {
    // The create route names one record: link-condition, link-medication, ...
    return this.post(`/${symptomId}/link-${kind.slice(0, -1)}`, data);
  }

  updateLink(symptomId: number, kind: string, targetId: number, data: object) {
    return this.put(`/${symptomId}/${kind}/${targetId}`, data);
  }

  async deleteLink(symptomId: number, kind: string, targetId: number) {
    // super: this class's own delete() removes a symptom
    await super.delete(`/${symptomId}/unlink-${kind.slice(0, -1)}/${targetId}`);
  }
}

// Export singleton instance
export const symptomApi = new SymptomApiService();
export default symptomApi;
