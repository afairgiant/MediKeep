/**
 * Comprehensive Lab Test Library
 * Contains standardized test names, units, categories, and metadata
 * Used for autocomplete and auto-fill functionality
 *
 * Single source of truth: shared/data/test_library.json
 */

// Use relative path for CI/CD compatibility (alias may not resolve correctly in Docker builds)
import testLibraryData from '../../../shared/data/test_library.json';
import { TestLibraryItem, TestLibraryData } from './testLibraryTypes';

// Cast the imported JSON data to our typed interface
const typedLibraryData = testLibraryData as TestLibraryData;

// Export the test library array for backward compatibility
export const TEST_LIBRARY: TestLibraryItem[] = typedLibraryData.tests;

// Export library metadata
export const TEST_LIBRARY_VERSION = typedLibraryData.version;
export const TEST_LIBRARY_LAST_UPDATED = typedLibraryData.lastUpdated;

// Re-export types for convenience
export type {
  TestLibraryItem,
  TestCategory,
  ResultType,
  QualitativeValue,
} from './testLibraryTypes';

/**
 * Helper Functions
 */

// Pre-sorted test library for performance (avoid repeated sorting)
const SORTED_TEST_LIBRARY = [...TEST_LIBRARY].sort((a, b) =>
  a.test_name.localeCompare(b.test_name)
);

/**
 * Search tests by name, abbreviation, or common names
 * Supports fuzzy matching for better UX
 */
export function searchTests(
  query: string,
  limit: number = 200
): TestLibraryItem[] {
  if (!query || query.trim().length === 0) {
    // Return pre-sorted tests (performance optimization)
    return SORTED_TEST_LIBRARY.slice(0, limit);
  }

  const searchTerm = query.toLowerCase().trim();

  return TEST_LIBRARY.map(test => {
    let score = 0;

    // Exact match on test name or abbreviation (highest priority)
    if (
      test.test_name.toLowerCase() === searchTerm ||
      test.abbreviation?.toLowerCase() === searchTerm
    ) {
      score = 1000;
    }
    // Starts with query
    else if (
      test.test_name.toLowerCase().startsWith(searchTerm) ||
      test.abbreviation?.toLowerCase().startsWith(searchTerm)
    ) {
      score = 500;
    }
    // Contains query in test name
    else if (test.test_name.toLowerCase().includes(searchTerm)) {
      score = 200;
    }
    // Contains query in abbreviation
    else if (test.abbreviation?.toLowerCase().includes(searchTerm)) {
      score = 150;
    }
    // Match common names
    else if (
      test.common_names?.some(name => name.toLowerCase().includes(searchTerm))
    ) {
      score = 100;
    }

    // Boost score for common tests
    if (test.is_common && score > 0) {
      score += 50;
    }

    return { test, score };
  })
    .filter(result => result.score > 0)
    .sort((a, b) => {
      // First sort by score (descending)
      const scoreDiff = b.score - a.score;
      if (scoreDiff !== 0) return scoreDiff;

      // Then sort alphabetically by test name
      return a.test.test_name.localeCompare(b.test.test_name);
    })
    .slice(0, limit)
    .map(result => result.test);
}

/**
 * Get tests by category
 */
export function getTestsByCategory(
  category: TestLibraryItem['category']
): TestLibraryItem[] {
  return TEST_LIBRARY.filter(test => test.category === category).sort(
    (a, b) => (a.display_order || 999) - (b.display_order || 999)
  );
}

/**
 * Get only common tests (for default suggestions)
 */
export function getCommonTests(): TestLibraryItem[] {
  return TEST_LIBRARY.filter(test => test.is_common).sort(
    (a, b) => (a.display_order || 999) - (b.display_order || 999)
  );
}

/**
 * Get test by exact name match
 */
export function getTestByName(testName: string): TestLibraryItem | undefined {
  return TEST_LIBRARY.find(
    test =>
      test.test_name.toLowerCase() === testName.toLowerCase() ||
      test.abbreviation?.toLowerCase() === testName.toLowerCase()
  );
}

/**
 * Exact library match for automatic result linking.
 * Uses the same priority as backend canonical matching: test name, then
 * abbreviation, then a common-name alias. Prefix and substring hits stay
 * in searchTests so autocomplete can still suggest nearby names.
 */
export function findExactTestMatch(
  query: string
): TestLibraryItem | undefined {
  const normalized = query.trim().toLowerCase().replace(/[,;:]+$/, '');
  if (!normalized) return undefined;

  const byName = TEST_LIBRARY.find(
    test => test.test_name.toLowerCase() === normalized
  );
  if (byName) return byName;

  const byAbbreviation = TEST_LIBRARY.find(
    test => test.abbreviation?.toLowerCase() === normalized
  );
  if (byAbbreviation) return byAbbreviation;

  return TEST_LIBRARY.find(test =>
    test.common_names?.some(name => name.toLowerCase() === normalized)
  );
}

/**
 * Get autocomplete options formatted for Mantine Autocomplete
 */
export function getAutocompleteOptions(
  query: string = '',
  limit: number = 200
): string[] {
  const tests = searchTests(query, limit);
  return tests.map(test => {
    if (test.abbreviation) {
      return `${test.test_name} (${test.abbreviation})`;
    }
    return test.test_name;
  });
}

/**
 * Extract test name from autocomplete selection
 * Handles format: "Test Name (ABBR)" -> "Test Name"
 */
export function extractTestName(selection: string): string {
  const match = selection.match(/^(.+?)\s*(?:\([^)]+\))?$/);
  return match ? match[1].trim() : selection;
}

/**
 * Check if a test is qualitative (positive/negative) based on test library data
 */
export function isQualitativeTest(testName: string): boolean {
  const test = getTestByName(testName);
  return test?.result_type === 'qualitative';
}

/**
 * Maps individual test library categories to the lab result form's
 * top-level test_category values (same target set as
 * PANEL_CATEGORY_TO_FORM_CATEGORY in panelLibrary.ts).
 */
export const TEST_CATEGORY_TO_FORM_CATEGORY: Record<string, string> = {
  cardiology: 'cardiology',
  chemistry: 'chemistry',
  endocrinology: 'blood work',
  genetics: 'genetics',
  hearing: 'hearing',
  hematology: 'blood work',
  hepatology: 'hepatology',
  immunology: 'immunology',
  lipids: 'blood work',
  microbiology: 'microbiology',
  molecular: 'other',
  pathology: 'pathology',
  stomatology: 'stomatology',
  toxicology: 'blood work',
  other: 'other',
};

/**
 * Returns the common_name that matched the query, but only when the match did
 * NOT also come from test_name or abbreviation. Used by autocomplete UIs to
 * show users why an unexpected-looking result appeared (e.g. searching
 * "Thrombocytes" surfacing "Platelet Count").
 */
export function getMatchedCommonName(
  testName: string,
  query: string
): string | undefined {
  if (!query.trim()) return undefined;
  const test = getTestByName(testName);
  if (!test?.common_names?.length) return undefined;
  const q = query.toLowerCase().trim();
  const nameOrAbbrMatches =
    test.test_name.toLowerCase().includes(q) ||
    (test.abbreviation?.toLowerCase().includes(q) ?? false);
  if (nameOrAbbrMatches) return undefined;
  return test.common_names.find(name => name.toLowerCase().includes(q));
}
