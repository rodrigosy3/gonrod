import type { KitchenTicketDTO } from '../api/types';

export interface KitchenTicket58mmProps {
  ticket: KitchenTicketDTO;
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
 * 58 mm Kitchen Comanda — strictly ZERO monetary values or prices.
 */
export function KitchenTicket58mm({ ticket }: KitchenTicket58mmProps) {
  return (
    <article
      className="thermal-58mm-ticket"
      data-testid="kitchen-ticket-58mm"
      aria-label={`Comanda de cocina ${ticket.formatted_order_number}`}
    >
      <div className="text-center text-[10px] font-bold uppercase tracking-wider">
        COMANDA DE COCINA
      </div>

      <div className="thermal-58mm-order-number mt-1">{ticket.formatted_order_number}</div>

      <div className="thermal-58mm-modality">{ticket.order_type_label}</div>

      <div className="flex items-center justify-between text-[10px]">
        <span>Fecha: {ticket.business_date}</span>
        <span>Hora: {formatTime(ticket.created_at)}</span>
      </div>

      {ticket.customer_name && (
        <div className="mt-1 text-[11px] font-bold">Cliente: {ticket.customer_name}</div>
      )}

      <hr className="thermal-58mm-divider-solid" />

      <ul className="space-y-2">
        {ticket.lines.map((line, index) => (
          <li key={`${line.title}-${index}`} className="text-[11px]">
            <div className="font-bold">
              {line.quantity}x {line.title}
            </div>
            {line.is_half_and_half && (
              <div className="pl-2 text-[10px] font-semibold uppercase">[MITAD Y MITAD]</div>
            )}
            {line.is_resold_pool_item && (
              <div className="pl-2 text-[10px] font-semibold uppercase">
                [POOL REVENDIBLE{line.prep_state === 'BAKED' ? ' - HORNEADA' : ' - SIN HORNEAR'}]
              </div>
            )}
            {line.modifiers.length > 0 && (
              <ul className="mt-0.5 space-y-0.5 pl-2 text-[10px]">
                {line.modifiers.map((mod, modIdx) => (
                  <li key={`${mod}-${modIdx}`}>- {mod}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>

      {ticket.includes_garlic_bread && (
        <div className="thermal-58mm-garlic-box">
          {ticket.garlic_bread_notice ?? 'INCLUYE PAN AL AJO'}
        </div>
      )}

      {ticket.customer_note && (
        <>
          <hr className="thermal-58mm-divider" />
          <div className="text-[11px]">
            <span className="font-bold uppercase">Nota: </span>
            <span>{ticket.customer_note}</span>
          </div>
        </>
      )}

      <hr className="thermal-58mm-divider" />
      <div className="text-center text-[10px] uppercase">--- FIN COMANDA ---</div>
    </article>
  );
}
