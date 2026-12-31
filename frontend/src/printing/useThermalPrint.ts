import { useCallback, useEffect, useState } from 'react';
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

export function useThermalPrint(): UseThermalPrintResult {
  const [activeJob, setActiveJob] = useState<ActiveThermalPrintJob | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [pendingPrintTrigger, setPendingPrintTrigger] = useState(false);

  const runWindowPrint = useCallback(() => {
    document.body.classList.add('printing-thermal-58mm');

    const cleanup = () => {
      document.body.classList.remove('printing-thermal-58mm');
      window.removeEventListener('afterprint', cleanup);
    };

    window.addEventListener('afterprint', cleanup);
    try {
      window.print();
    } catch (err) {
      console.error('[useThermalPrint] window.print failed:', err);
      cleanup();
    }
    window.setTimeout(cleanup, 1000);
  }, []);

  useEffect(() => {
    if (!pendingPrintTrigger || !activeJob) {
      return;
    }
    setPendingPrintTrigger(false);
    const rafId = window.requestAnimationFrame(() => {
      runWindowPrint();
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [pendingPrintTrigger, activeJob, runWindowPrint]);

  useEffect(() => {
    return () => {
      document.body.classList.remove('printing-thermal-58mm');
    };
  }, []);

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
