import { useCallback, useEffect, useRef, useState } from 'react';
import type { OrderDetailResponse } from '../api/types';

export type ThermalTicketKind = 'kitchen' | 'customer';

export interface ActiveThermalPrintJob {
  kind: ThermalTicketKind;
  order: OrderDetailResponse;
}

export interface UseThermalPrintResult {
  activeJob: ActiveThermalPrintJob | null;
  previewOpen: boolean;
  printKitchen: (order: OrderDetailResponse, options?: { previewOnly?: boolean }) => void;
  printCustomer: (order: OrderDetailResponse, options?: { previewOnly?: boolean }) => void;
  triggerWindowPrint: () => void;
  closePreview: () => void;
}

const DYNAMIC_PRINT_PAGE_STYLE_ID = 'gonrod-dynamic-print-page';
const PRINT_JOB_ATTR = 'data-gonrod-print-job';
const FOCUS_FALLBACK_DELAY_MS = 250;

function applyDynamicPrintPageRule(cssText: string, jobToken: string): void {
  let styleEl = document.getElementById(DYNAMIC_PRINT_PAGE_STYLE_ID);
  if (!styleEl) {
    styleEl = document.createElement('style');
    styleEl.id = DYNAMIC_PRINT_PAGE_STYLE_ID;
    document.head.appendChild(styleEl);
  }
  styleEl.setAttribute(PRINT_JOB_ATTR, jobToken);
  styleEl.textContent = cssText;
}

function clearDynamicPrintPageRule(jobToken?: string): void {
  const styleEl = document.getElementById(DYNAMIC_PRINT_PAGE_STYLE_ID);
  if (!styleEl) {
    return;
  }
  if (jobToken && styleEl.getAttribute(PRINT_JOB_ATTR) !== jobToken) {
    return;
  }
  styleEl.remove();
}

export function useThermalPrint(): UseThermalPrintResult {
  const [activeJob, setActiveJob] = useState<ActiveThermalPrintJob | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [pendingPrintTrigger, setPendingPrintTrigger] = useState(false);

  const rafIdRef = useRef<number | null>(null);
  const fallbackTimerRef = useRef<number | null>(null);
  const activeDetachRef = useRef<(() => void) | null>(null);
  const activeJobTokenRef = useRef<string | null>(null);
  const jobSeqRef = useRef(0);

  const clearFallbackTimer = useCallback(() => {
    if (fallbackTimerRef.current !== null) {
      window.clearTimeout(fallbackTimerRef.current);
      fallbackTimerRef.current = null;
    }
  }, []);

  const runWindowPrint = useCallback(() => {
    // Cancel any leftover listeners/timers from a previous thermal print job
    activeDetachRef.current?.();
    clearFallbackTimer();

    jobSeqRef.current += 1;
    const jobToken = `thermal-${Date.now()}-${jobSeqRef.current}`;
    activeJobTokenRef.current = jobToken;

    document.body.setAttribute(PRINT_JOB_ATTR, jobToken);
    document.body.classList.remove('printing-report-a4');
    document.body.classList.add('printing-thermal-58mm');
    applyDynamicPrintPageRule('@page { size: 58mm auto; margin: 0; }', jobToken);

    let cleanedUp = false;

    const detach = () => {
      clearFallbackTimer();
      window.removeEventListener('afterprint', cleanup);
      window.removeEventListener('focus', handleWindowFocus);
      if (activeDetachRef.current === detach) {
        activeDetachRef.current = null;
      }
    };

    const cleanup = () => {
      if (cleanedUp) {
        return;
      }
      cleanedUp = true;
      detach();
      // Preserve print DOM state if a newer print job already took ownership
      if (document.body.getAttribute(PRINT_JOB_ATTR) !== jobToken) {
        return;
      }
      document.body.classList.remove('printing-thermal-58mm');
      document.body.removeAttribute(PRINT_JOB_ATTR);
      clearDynamicPrintPageRule(jobToken);
      if (activeJobTokenRef.current === jobToken) {
        activeJobTokenRef.current = null;
      }
    };

    // Mobile browsers that omit `afterprint` regain window focus when the dialog closes
    const handleWindowFocus = () => {
      if (cleanedUp) {
        return;
      }
      clearFallbackTimer();
      fallbackTimerRef.current = window.setTimeout(() => {
        fallbackTimerRef.current = null;
        const isPrintMediaActive =
          typeof window.matchMedia === 'function' && window.matchMedia('print').matches;
        if (!isPrintMediaActive) {
          cleanup();
        }
      }, FOCUS_FALLBACK_DELAY_MS);
    };

    activeDetachRef.current = detach;
    window.addEventListener('afterprint', cleanup);
    window.addEventListener('focus', handleWindowFocus);
    try {
      window.print();
    } catch (err) {
      console.error('[useThermalPrint] window.print failed:', err);
      cleanup();
    }
  }, [clearFallbackTimer]);

  useEffect(() => {
    if (!pendingPrintTrigger || !activeJob) {
      return;
    }
    if (rafIdRef.current !== null) {
      window.cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    // Reset pendingPrintTrigger inside rAF so React does not cancel the frame before 60 Hz VSync
    rafIdRef.current = window.requestAnimationFrame(() => {
      rafIdRef.current = null;
      setPendingPrintTrigger(false);
      runWindowPrint();
    });
    return () => {
      if (rafIdRef.current !== null) {
        window.cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = null;
      }
    };
  }, [pendingPrintTrigger, activeJob, runWindowPrint]);

  useEffect(() => {
    return () => {
      if (rafIdRef.current !== null) {
        window.cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = null;
      }
      activeDetachRef.current?.();
      clearFallbackTimer();
      const jobToken = activeJobTokenRef.current;
      if (jobToken && document.body.getAttribute(PRINT_JOB_ATTR) === jobToken) {
        document.body.classList.remove('printing-thermal-58mm');
        document.body.removeAttribute(PRINT_JOB_ATTR);
        clearDynamicPrintPageRule(jobToken);
        activeJobTokenRef.current = null;
      }
    };
  }, [clearFallbackTimer]);

  const printKitchen = useCallback(
    (order: OrderDetailResponse, options?: { previewOnly?: boolean }) => {
      setActiveJob({ kind: 'kitchen', order });
      setPreviewOpen(Boolean(options?.previewOnly));
      if (!options?.previewOnly) {
        setPendingPrintTrigger(true);
      }
    },
    [],
  );

  const printCustomer = useCallback(
    (order: OrderDetailResponse, options?: { previewOnly?: boolean }) => {
      setActiveJob({ kind: 'customer', order });
      setPreviewOpen(Boolean(options?.previewOnly));
      if (!options?.previewOnly) {
        setPendingPrintTrigger(true);
      }
    },
    [],
  );

  const closePreview = useCallback(() => {
    setPreviewOpen(false);
  }, []);

  return {
    activeJob,
    previewOpen,
    printKitchen,
    printCustomer,
    triggerWindowPrint: runWindowPrint,
    closePreview,
  };
}
