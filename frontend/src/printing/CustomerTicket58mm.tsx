import type { CustomerTicketDTO } from '../api/types';

export interface CustomerTicket58mmProps {
  ticket: CustomerTicketDTO;
}

function formatTime(isoDate: string): string {
  const parsed = new Date(isoDate);
  if (Number.isNaN(parsed.getTime())) {
    return isoDate;
  }
  return parsed.toLocaleTimeString('es-PE', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

/**
 * 58 mm Customer Note — global discount, totals and high-contrast payment stamp (no QR).
 */
export function CustomerTicket58mm({ ticket }: CustomerTicket58mmProps) {
  const hasDiscount = Number(ticket.discount_amount) > 0;
  const showBalanceBreakdown = ticket.payment_status !== 'PAID';

  return (
    <article
      className="thermal-58mm-ticket"
      data-testid="customer-ticket-58mm"
      aria-label={`Nota de cliente ${ticket.formatted_order_number}`}
    >
      <div className="text-center text-[12px] font-extrabold uppercase tracking-wide">
        PIZZERÍA GONROD
      </div>
      <div className="mt-0.5 text-center text-[9px] font-bold uppercase">
        {ticket.header_legend}
      </div>

      <hr className="thermal-58mm-divider" />

      <div className="flex items-baseline justify-between">
        <span className="text-[16px] font-extrabold">{ticket.formatted_order_number}</span>
        <span className="text-[11px] font-bold uppercase">{ticket.order_type_label}</span>
      </div>

      <div className="mt-0.5 flex items-center justify-between text-[10px]">
        <span>{ticket.business_date}</span>
        <span>{formatTime(ticket.created_at)}</span>
      </div>

      {ticket.customer_name && (
        <div className="mt-1 text-[10px]">
          <span className="font-bold">Cliente: </span>
          <span>{ticket.customer_name}</span>
        </div>
      )}
      {ticket.customer_dni && (
        <div className="text-[10px]">
          <span className="font-bold">Doc.: </span>
          <span>{ticket.customer_dni}</span>
        </div>
      )}

      <hr className="thermal-58mm-divider-solid" />

      <ul className="space-y-1.5">
        {ticket.lines.map((line, index) => (
          <li key={`${line.description}-${index}`} className="text-[10.5px]">
            <div className="flex items-start justify-between gap-1">
              <span className="font-bold">
                {line.quantity}x {line.description}
              </span>
              <span className="shrink-0 font-bold">S/ {line.line_total}</span>
            </div>
            {line.modifiers.length > 0 && (
              <ul className="pl-2 text-[9.5px]">
                {line.modifiers.map((mod, modIdx) => (
                  <li key={`${mod}-${modIdx}`}>- {mod}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>

      {ticket.includes_garlic_bread && (
        <div className="mt-1 text-[10px] font-bold">* Incluye pan al ajo de cortesía</div>
      )}

      {ticket.customer_note && (
        <div className="mt-1 text-[10px]">
          <span className="font-bold">Obs.: </span>
          <span>{ticket.customer_note}</span>
        </div>
      )}

      <hr className="thermal-58mm-divider" />

      <div className="space-y-0.5 text-[11px]">
        <div className="flex justify-between">
          <span>Subtotal</span>
          <span>S/ {ticket.subtotal_amount}</span>
        </div>

        {hasDiscount && (
          <div>
            <div className="flex justify-between font-bold">
              <span>{ticket.discount_line ?? `Descuento global: -S/ ${ticket.discount_amount}`}</span>
            </div>
            {ticket.discount_reason && (
              <div className="text-[9.5px]">Motivo: {ticket.discount_reason}</div>
            )}
          </div>
        )}

        <hr className="thermal-58mm-divider-solid" />

        <div className="flex justify-between text-[13px] font-extrabold">
          <span>TOTAL</span>
          <span>S/ {ticket.total_amount}</span>
        </div>

        {showBalanceBreakdown && (
          <div className="mt-1 space-y-0.5 text-[10.5px]">
            <div className="flex justify-between">
              <span>Abonado</span>
              <span>S/ {ticket.amount_paid}</span>
            </div>
            <div className="flex justify-between font-bold">
              <span>Saldo por pagar</span>
              <span>S/ {ticket.balance_due}</span>
            </div>
          </div>
        )}
      </div>

      <div className="thermal-58mm-stamp">{ticket.payment_stamp}</div>

      <div className="mt-2 text-center text-[9.5px]">¡Gracias por su preferencia!</div>
    </article>
  );
}
