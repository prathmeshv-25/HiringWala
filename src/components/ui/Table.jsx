import { cn } from '../../utils/helpers';

export default function Table({
  columns = [],
  data = [],
  keyField = 'id',
  onRowClick,
  emptyMessage = 'No data available',
  className = ''
}) {
  return (
    <div className={cn("w-full overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-xs", className)}>
      <table className="w-full text-left border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50/80">
            {columns.map((col, idx) => (
              <th
                key={col.key || idx}
                className={cn(
                  "px-4 py-3.5 font-semibold text-xs text-slate-500 uppercase tracking-wider",
                  col.align === 'right' && "text-right",
                  col.align === 'center' && "text-center",
                  col.headerClassName
                )}
              >
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {data.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="px-4 py-8 text-center text-slate-400 text-sm">
                {emptyMessage}
              </td>
            </tr>
          ) : (
            data.map((row, rowIdx) => (
              <tr
                key={row[keyField] || rowIdx}
                onClick={() => onRowClick && onRowClick(row)}
                className={cn(
                  "transition-colors hover:bg-slate-50/80",
                  onRowClick && "cursor-pointer"
                )}
              >
                {columns.map((col, colIdx) => (
                  <td
                    key={col.key || colIdx}
                    className={cn(
                      "px-4 py-3.5 text-slate-700 font-medium align-middle",
                      col.align === 'right' && "text-right",
                      col.align === 'center' && "text-center",
                      col.cellClassName
                    )}
                  >
                    {col.render ? col.render(row[col.key], row, rowIdx) : row[col.key]}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
