import { useState, useMemo, useCallback } from 'react';
import { useTranslation } from 'react-i18next';

/**
 * Universal filtering hook for medical data
 * @param {Array} data - Array of items to filter
 * @param {Object} config - Filtering configuration
 * @returns {Object} - Filtered data and filter controls
 */
export const useFiltering = (data = [], config = {}) => {
  const { t } = useTranslation('common');
  const [filters, setFilters] = useState({
    search: '',
    status: 'all',
    category: 'all',
    dateRange: 'all',
    orderedDate: 'all',
    completedDate: 'all',
    result: 'all',
    type: 'all',
    files: 'all',
    medicationType: 'all',
    practitioner: 'all',
    pharmacy: 'all',
    ...config.initialFilters,
  });

  // Search fields configuration - memoized to prevent dependency changes
  const searchFields = useMemo(() => {
    return config.searchFields || ['name'];
  }, [config.searchFields]);

  // Status options — page-specific statusOptions are supplied as translation
  // keys already (see medicalPageConfigs/*.js); this fallback covers pages
  // that don't override it, so it's translated directly here.
  const statusOptions = config.statusOptions || [
    { value: 'all', label: t('filters.defaults.status.all', 'All Statuses') },
    { value: 'active', label: t('filters.defaults.status.active', 'Active') },
    {
      value: 'inactive',
      label: t('filters.defaults.status.inactive', 'Inactive'),
    },
  ];

  // Category options (dynamic from data or static config)
  const categoryOptions = useMemo(() => {
    if (config.categoryOptions) {
      return config.categoryOptions;
    }

    if (config.categoryField && Array.isArray(data) && data.length > 0) {
      const uniqueCategories = [
        ...new Set(
          data.map(item => item[config.categoryField]).filter(Boolean)
        ),
      ].sort();

      return [
        {
          value: 'all',
          label: config.categoryLabel
            ? t(config.categoryLabel, `All ${config.categoryLabel}`)
            : t('filters.defaults.all', 'All'),
        },
        ...uniqueCategories.map(cat => ({ value: cat, label: cat })),
      ];
    }

    return [{ value: 'all', label: t('filters.defaults.all', 'All') }];
  }, [
    data,
    config.categoryField,
    config.categoryOptions,
    config.categoryLabel,
    t,
  ]);

  // Practitioner options (dynamic from data, mirrors categoryOptions)
  const practitionerOptions = useMemo(() => {
    if (config.practitionerOptions) {
      return config.practitionerOptions;
    }

    if (config.practitionerField && Array.isArray(data) && data.length > 0) {
      const uniquePractitioners = [
        ...new Set(
          data.map(item => item[config.practitionerField]).filter(Boolean)
        ),
      ].sort();

      return [
        {
          value: 'all',
          label: config.practitionerLabel
            ? t(config.practitionerLabel, `All ${config.practitionerLabel}`)
            : t('filters.defaults.all', 'All'),
        },
        ...uniquePractitioners.map(name => ({ value: name, label: name })),
      ];
    }

    return [{ value: 'all', label: t('filters.defaults.all', 'All') }];
  }, [
    data,
    config.practitionerField,
    config.practitionerOptions,
    config.practitionerLabel,
    t,
  ]);

  // Pharmacy options (dynamic from data, mirrors categoryOptions)
  const pharmacyOptions = useMemo(() => {
    if (config.pharmacyOptions) {
      return config.pharmacyOptions;
    }

    if (config.pharmacyField && Array.isArray(data) && data.length > 0) {
      const uniquePharmacies = [
        ...new Set(
          data.map(item => item[config.pharmacyField]).filter(Boolean)
        ),
      ].sort();

      return [
        {
          value: 'all',
          label: config.pharmacyLabel
            ? t(config.pharmacyLabel, `All ${config.pharmacyLabel}`)
            : t('filters.defaults.all', 'All'),
        },
        ...uniquePharmacies.map(name => ({ value: name, label: name })),
      ];
    }

    return [{ value: 'all', label: t('filters.defaults.all', 'All') }];
  }, [
    data,
    config.pharmacyField,
    config.pharmacyOptions,
    config.pharmacyLabel,
    t,
  ]);

  // Date range options
  const dateRangeOptions = config.dateRangeOptions || [
    { value: 'all', label: t('filters.defaults.dateRange.all', 'All Time') },
    { value: 'today', label: t('filters.defaults.dateRange.today', 'Today') },
    {
      value: 'week',
      label: t('filters.defaults.dateRange.week', 'This Week'),
    },
    {
      value: 'month',
      label: t('filters.defaults.dateRange.month', 'This Month'),
    },
    { value: 'year', label: t('filters.defaults.dateRange.year', 'This Year') },
    {
      value: 'past_year',
      label: t('filters.defaults.dateRange.pastYear', 'Past 12 Months'),
    },
    {
      value: 'last_year',
      label: t('filters.defaults.dateRange.lastYear', 'Last Year'),
    },
  ];

  // Result options (for lab results)
  const resultOptions = config.resultOptions || [
    { value: 'all', label: t('filters.defaults.result.all', 'All Results') },
  ];

  // Type options (for test types/priorities)
  const typeOptions = config.typeOptions || [
    { value: 'all', label: t('filters.defaults.type.all', 'All Types') },
  ];

  // Files options (for file attachments)
  const filesOptions = config.filesOptions || [
    { value: 'all', label: t('filters.defaults.files.all', 'All Records') },
  ];

  // Medication type options
  const medicationTypeOptions = config.medicationTypeOptions || [
    {
      value: 'all',
      label: t('filters.defaults.medicationType.all', 'All Types'),
    },
  ];

  // Ordered date options
  const orderedDateOptions = config.orderedDateOptions || [
    {
      value: 'all',
      label: t('filters.defaults.orderedDate.all', 'All Ordered Dates'),
    },
  ];

  // Completed date options
  const completedDateOptions = config.completedDateOptions || [
    {
      value: 'all',
      label: t('filters.defaults.completedDate.all', 'All Completed Dates'),
    },
  ];

  // Helper function to get nested object values
  const getNestedValue = useCallback((obj, path) => {
    return path.split('.').reduce((current, key) => current?.[key], obj);
  }, []);

  // Helper function for date range filtering
  const matchesDateRange = useCallback(
    (dateValue, range, item = null) => {
      if (!dateValue) return false;

      const itemDate = new Date(dateValue);
      const now = new Date();

      switch (range) {
        case 'today':
          // If item has both start and end dates, check for overlap with today
          if (item && config.startDateField && config.endDateField) {
            const startDate = getNestedValue(item, config.startDateField);
            const endDate = getNestedValue(item, config.endDateField);

            if (startDate) {
              const itemStartDate = new Date(startDate);
              // If no end date, treat as ongoing (ending today)
              const itemEndDate = endDate ? new Date(endDate) : now;
              const todayStart = new Date(
                now.getFullYear(),
                now.getMonth(),
                now.getDate()
              );
              const todayEnd = new Date(
                now.getFullYear(),
                now.getMonth(),
                now.getDate(),
                23,
                59,
                59
              );

              // Check if the item's date range overlaps with today
              return itemStartDate <= todayEnd && itemEndDate >= todayStart;
            }
          }
          // Fallback to single date check
          return itemDate.toDateString() === now.toDateString();
        case 'week': {
          const weekAgo = new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000);

          // If item has both start and end dates, check for overlap with this week
          if (item && config.startDateField && config.endDateField) {
            const startDate = getNestedValue(item, config.startDateField);
            const endDate = getNestedValue(item, config.endDateField);

            if (startDate) {
              const itemStartDate = new Date(startDate);
              // If no end date, treat as ongoing (ending today)
              const itemEndDate = endDate ? new Date(endDate) : now;

              // Check if the item's date range overlaps with this week
              return itemStartDate <= now && itemEndDate >= weekAgo;
            }
          }
          // Fallback to single date check
          return itemDate >= weekAgo;
        }
        case 'current_month':
        case 'month': {
          // For current calendar month - check if date range overlaps with current month
          const currentMonthStart = new Date(
            now.getFullYear(),
            now.getMonth(),
            1
          );
          const currentMonthEnd = new Date(
            now.getFullYear(),
            now.getMonth() + 1,
            0,
            23,
            59,
            59,
            999
          );

          // If item has both start and end dates, check for overlap
          if (item && config.startDateField && config.endDateField) {
            const startDate = getNestedValue(item, config.startDateField);
            const endDate = getNestedValue(item, config.endDateField);

            if (startDate) {
              const itemStartDate = new Date(startDate);
              // If no end date, treat as ongoing (ending today)
              const itemEndDate = endDate ? new Date(endDate) : now;

              // Check if the item's date range overlaps with current month
              return (
                itemStartDate <= currentMonthEnd &&
                itemEndDate >= currentMonthStart
              );
            }
          }

          // Fallback to single date check
          return itemDate >= currentMonthStart && itemDate <= currentMonthEnd;
        }
        case 'quarter': {
          const quarterAgo = new Date(
            now.getFullYear(),
            now.getMonth() - 3,
            now.getDate()
          );
          return itemDate >= quarterAgo;
        }
        case 'year': {
          // Filter by current calendar year (Jan 1 - Dec 31)
          const currentYearStart = new Date(now.getFullYear(), 0, 1);
          const currentYearEnd = new Date(
            now.getFullYear(),
            11,
            31,
            23,
            59,
            59
          );
          return itemDate >= currentYearStart && itemDate <= currentYearEnd;
        }
        case 'past_year': {
          // Filter by past 12 months from today
          const yearAgo = new Date(
            now.getFullYear() - 1,
            now.getMonth(),
            now.getDate()
          );
          return itemDate >= yearAgo;
        }
        case 'last_year': {
          // Filter by previous calendar year (e.g., 2025 if now is 2026)
          const lastYearStart = new Date(now.getFullYear() - 1, 0, 1);
          const lastYearEnd = new Date(
            now.getFullYear() - 1,
            11,
            31,
            23,
            59,
            59
          );
          return itemDate >= lastYearStart && itemDate <= lastYearEnd;
        }

        case 'past_month': {
          // For previous calendar month
          const lastMonthStart = new Date(
            now.getFullYear(),
            now.getMonth() - 1,
            1
          );
          const lastMonthEnd = new Date(now.getFullYear(), now.getMonth(), 0);
          return itemDate >= lastMonthStart && itemDate <= lastMonthEnd;
        }
        case 'past_3_months': {
          // For past 3 months
          const threeMonthsAgo = new Date(
            now.getFullYear(),
            now.getMonth() - 3,
            now.getDate()
          );
          return itemDate >= threeMonthsAgo;
        }
        case 'past_6_months': {
          // For past 6 months
          const sixMonthsAgo = new Date(
            now.getFullYear(),
            now.getMonth() - 6,
            now.getDate()
          );
          return itemDate >= sixMonthsAgo;
        }
        case 'current': {
          // For active medications/treatments - requires item parameter
          if (!item) return true;
          const startDate = getNestedValue(
            item,
            config.startDateField || 'start_date'
          );
          const endDate = getNestedValue(
            item,
            config.endDateField || 'end_date'
          );
          return (
            (!startDate || new Date(startDate) <= now) &&
            (!endDate || new Date(endDate) >= now)
          );
        }
        case 'past': {
          // For past medications/treatments - requires item parameter
          if (!item) return true;
          const endField = getNestedValue(
            item,
            config.endDateField || 'end_date'
          );
          return endField && new Date(endField) < now;
        }
        case 'future': {
          // For future medications/treatments - requires item parameter
          if (!item) return true;
          const startField = getNestedValue(
            item,
            config.startDateField || 'start_date'
          );
          return startField && new Date(startField) > now;
        }
        default:
          return true;
      }
    },
    [getNestedValue, config.startDateField, config.endDateField]
  );

  // Filter data
  const filteredData = useMemo(() => {
    if (!Array.isArray(data) || data.length === 0) return [];

    return data.filter(item => {
      // Search filter
      if (filters.search && filters.search.trim()) {
        const searchTerm = filters.search.toLowerCase();

        // Check if there's a custom search function
        if (config.customSearchFunction) {
          const matchesCustomSearch = config.customSearchFunction(
            item,
            searchTerm
          );
          if (!matchesCustomSearch) return false;
        } else {
          // Default field-based search
          const matchesSearchFields = searchFields.some(field => {
            const value = getNestedValue(item, field);
            return value?.toString()?.toLowerCase()?.includes(searchTerm);
          });

          // Check tags if the field search doesn't match
          const matchesTags =
            item.tags && Array.isArray(item.tags)
              ? item.tags.some(tag =>
                  tag?.toString()?.toLowerCase()?.includes(searchTerm)
                )
              : false;

          const matchesSearch = matchesSearchFields || matchesTags;
          if (!matchesSearch) return false;
        }
      }

      // Status filter
      if (filters.status !== 'all') {
        const statusField = config.statusField || 'status';
        // Check if there's a custom filter for this status field
        if (config.customFilters && config.customFilters[statusField]) {
          const result = config.customFilters[statusField](
            item,
            filters.status,
            config.additionalData
          );
          if (!result) return false;
        } else {
          // Default status filtering
          if (item[statusField] !== filters.status) return false;
        }
      }

      // Category filter
      if (filters.category !== 'all' && config.categoryField) {
        if (item[config.categoryField] !== filters.category) return false;
      }

      // Result filter (for lab results)
      if (filters.result !== 'all' && config.resultField) {
        if (item[config.resultField] !== filters.result) return false;
      }

      // Type filter (for test types/priorities)
      if (filters.type !== 'all' && config.typeField) {
        const typeValue = item[config.typeField];
        const matchesType = Array.isArray(typeValue)
          ? typeValue.includes(filters.type)
          : typeValue === filters.type;
        if (!matchesType) return false;
      }

      // Medication type filter
      if (filters.medicationType !== 'all' && config.medicationTypeField) {
        if (item[config.medicationTypeField] !== filters.medicationType)
          return false;
      }

      // Practitioner filter
      if (filters.practitioner !== 'all' && config.practitionerField) {
        if (item[config.practitionerField] !== filters.practitioner)
          return false;
      }

      // Pharmacy filter
      if (filters.pharmacy !== 'all' && config.pharmacyField) {
        if (item[config.pharmacyField] !== filters.pharmacy) return false;
      }

      // Date range filter
      if (filters.dateRange !== 'all' && config.dateField) {
        if (!matchesDateRange(item[config.dateField], filters.dateRange, item))
          return false;
      }

      // Ordered date filter
      if (filters.orderedDate !== 'all' && config.orderedDateField) {
        if (
          !matchesDateRange(
            item[config.orderedDateField],
            filters.orderedDate,
            item
          )
        )
          return false;
      }

      // Completed date filter
      if (filters.completedDate !== 'all' && config.completedDateField) {
        if (
          !matchesDateRange(
            item[config.completedDateField],
            filters.completedDate,
            item
          )
        )
          return false;
      }

      // Custom filters
      if (config.customFilters) {
        for (const [key, filterFn] of Object.entries(config.customFilters)) {
          if (filters[key] !== undefined && filters[key] !== 'all') {
            const result = filterFn(item, filters[key], config.additionalData);
            if (!result) {
              return false;
            }
          }
        }
      }

      return true;
    });
  }, [data, filters, searchFields, config, getNestedValue, matchesDateRange]);

  // Update specific filter
  const updateFilter = useCallback((key, value) => {
    setFilters(prev => ({ ...prev, [key]: value }));
  }, []);

  // Clear all filters
  const clearFilters = useCallback(() => {
    setFilters({
      search: '',
      status: 'all',
      category: 'all',
      dateRange: 'all',
      orderedDate: 'all',
      completedDate: 'all',
      result: 'all',
      type: 'all',
      files: 'all',
      medicationType: 'all',
      practitioner: 'all',
      pharmacy: 'all',
      ...config.initialFilters,
    });
  }, [config.initialFilters]);

  // Check if any filters are active
  const hasActiveFilters = useMemo(() => {
    return Object.entries(filters).some(([key, value]) => {
      if (key === 'search') return value && value.trim() !== '';
      return (
        value !== 'all' && value !== '' && value !== null && value !== undefined
      );
    });
  }, [filters]);

  return {
    filteredData,
    filters,
    updateFilter,
    clearFilters,
    hasActiveFilters,
    statusOptions,
    categoryOptions,
    dateRangeOptions,
    orderedDateOptions,
    completedDateOptions,
    resultOptions,
    typeOptions,
    filesOptions,
    medicationTypeOptions,
    practitionerOptions,
    pharmacyOptions,
    totalCount: Array.isArray(data) ? data.length : 0,
    filteredCount: filteredData.length,
  };
};

export default useFiltering;
