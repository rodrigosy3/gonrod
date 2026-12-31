import { createPortal } from 'react-dom';
import { Printer } from 'lucide-react';
import { Button, Modal } from '../components/ui';
import { CustomerTicket58mm } from './CustomerTicket58mm';
import { KitchenTicket58mm } from './KitchenTicket58mm';
import type { ActiveThermalPrintJob } from './useThermalPrint';

export interface ThermalPrintRendererProps {
  activeJob: ActiveThermalPrintJob | null;
  previewOpen: boolean;
  onPrintNow: () => void;
  onClosePreview: () => void;
  onMarkPrinted?: (orderId: string) => void;
  markingPrinted?: boolean;
}

export function ThermalPrintRenderer({
  activeJob,
  previewOpen,
  onPrintNow,
  onClosePreview,
  onMarkPrinted,
  markingPrinted = false,
}: ThermalPrintRendererProps) {
  if (!activeJob) {
    return null;
  }

  const ticketNode =
    activeJob.kind === 'kitchen' ? (
      <KitchenTicket58mm ticket={activeJob.order.kitchen_ticket} />
    ) : (
      <CustomerTicket58mm ticket={activeJob.order.customer_ticket} />
    );

  const portal =
    typeof document !== 'undefined'
      ? createPortal(
          <div className="thermal-print-portal" aria-hidden="true">
            {ticketNode}
          </div>,
          document.body,
        )
      : null;

  return (
    <>
      {portal}

      <Modal
        open={previewOpen}
        title={
          activeJob.kind === 'kitchen'
            ? `Vista previa 58 mm — Comanda ${activeJob.order.kitchen_ticket.formatted_order_number}`
            : `Vista previa 58 mm — Nota Cliente ${activeJob.order.customer_ticket.formatted_order_number}`
        }
        description="Formato térmico 58 mm por CSS @media print (sin WebUSB ni QR)."
        onClose={onClosePreview}
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={onClosePreview}>
              Cerrar
            </Button>
            {onMarkPrinted && !activeJob.order.is_printed && (
              <Button
                variant="secondary"
                size="sm"
                loading={markingPrinted}
                onClick={() => onMarkPrinted(activeJob.order.id)}
              >
                Marcar impreso
              </Button>
            )}
            <Button variant="primary" size="sm" onClick={onPrintNow}>
              <Printer className="h-4 w-4" aria-hidden="true" />
              Imprimir 58 mm
            </Button>
          </>
        }
      >
        <div className="flex justify-center overflow-x-auto rounded-lg border border-border bg-surface-muted p-4">
          <div className="border border-border-strong bg-white">{ticketNode}</div>
        </div>
      </Modal>
    </>
  );
}
