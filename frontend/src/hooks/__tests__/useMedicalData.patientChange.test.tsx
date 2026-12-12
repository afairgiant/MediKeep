import { renderHook, act, waitFor } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';

import { useMedicalData } from '../useMedicalData';

const { patientRef } = vi.hoisted(() => ({
  patientRef: { current: { id: 1 } },
}));

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('../useGlobalData', () => ({
  useCurrentPatient: () => ({ patient: patientRef.current, loading: false }),
}));

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: true, isLoading: false }),
}));

vi.mock('../../services/logger', () => ({
  default: { info: vi.fn(), debug: vi.fn(), warn: vi.fn(), error: vi.fn() },
}));

describe('useMedicalData patient change', () => {
  it("drops the previous patient's records while the new patient's load", async () => {
    patientRef.current = { id: 1 };
    const getByPatient = vi
      .fn()
      .mockResolvedValueOnce([{ id: 10 }])
      .mockReturnValueOnce(new Promise(() => {}));
    const { result, rerender } = renderHook(() =>
      useMedicalData({
        entityName: 'injury',
        requiresPatient: true,
        apiMethodsConfig: { getByPatient },
      })
    );
    await act(async () => {
      await result.current.refreshData();
    });
    expect(result.current.items).toEqual([{ id: 10 }]);

    patientRef.current = { id: 2 };
    rerender();

    await waitFor(() =>
      expect(getByPatient).toHaveBeenLastCalledWith(2, expect.anything())
    );
    expect(result.current.items).toEqual([]);
  });

  it("does not show the previous patient's records when the new load fails", async () => {
    patientRef.current = { id: 1 };
    const getByPatient = vi
      .fn()
      .mockResolvedValueOnce([{ id: 10 }])
      .mockRejectedValueOnce(new Error('down'));
    const { result, rerender } = renderHook(() =>
      useMedicalData({
        entityName: 'injury',
        requiresPatient: true,
        apiMethodsConfig: { getByPatient },
      })
    );
    await act(async () => {
      await result.current.refreshData();
    });

    patientRef.current = { id: 2 };
    await act(async () => {
      rerender();
    });

    await waitFor(() => expect(result.current.listLoading).toBe(false));
    expect(result.current.items).toEqual([]);
  });

  it('keeps the records on screen while the same patient reloads', async () => {
    patientRef.current = { id: 1 };
    const getByPatient = vi
      .fn()
      .mockResolvedValueOnce([{ id: 10 }])
      .mockReturnValueOnce(new Promise(() => {}));
    const { result } = renderHook(() =>
      useMedicalData({
        entityName: 'injury',
        requiresPatient: true,
        apiMethodsConfig: { getByPatient },
      })
    );
    await act(async () => {
      await result.current.refreshData();
    });

    act(() => {
      result.current.refreshData();
    });

    expect(result.current.items).toEqual([{ id: 10 }]);
  });

  it("ignores the previous patient's reload when it answers after the switch", async () => {
    patientRef.current = { id: 1 };
    let answerFirst: (_rows: unknown[]) => void = () => {};
    const getByPatient = vi
      .fn()
      .mockReturnValueOnce(
        new Promise(resolve => {
          answerFirst = resolve;
        })
      )
      .mockResolvedValue([{ id: 20 }]);
    const { result, rerender } = renderHook(() =>
      useMedicalData({
        entityName: 'injury',
        requiresPatient: true,
        apiMethodsConfig: { getByPatient },
      })
    );
    act(() => {
      result.current.refreshData();
    });

    patientRef.current = { id: 2 };
    await act(async () => {
      rerender();
    });
    await waitFor(() => expect(result.current.items).toEqual([{ id: 20 }]));

    await act(async () => {
      answerFirst([{ id: 10 }]);
    });

    expect(result.current.items).toEqual([{ id: 20 }]);
  });
});
