import type { EditorTable } from "../../services/api";
import { Button } from "../../ui/primitives";
import { addColumn, addRow, removeColumn, removeRow, TABLE_LIMITS, tableProblem } from "./tableModel";

const CELL = "min-h-[36px] w-full min-w-[6rem] rounded-field border border-line bg-surface2 px-2 text-sm text-text focus:border-brand/50 focus:outline-none";

/** Edit cells, caption, headers, and add/remove rows and columns of one table. */
export function TableEditor({
  table,
  index,
  limits = TABLE_LIMITS,
  onChange,
}: {
  table: EditorTable;
  index: number;
  limits?: typeof TABLE_LIMITS;
  onChange: (next: EditorTable) => void;
}) {
  const label = `جدول ${index + 1}`;
  const setCell = (row: number, column: number, value: string) =>
    onChange({ ...table, rows: table.rows.map((cells, r) => (r === row ? cells.map((cell, c) => (c === column ? value : cell)) : cells)) });
  const setHeader = (column: number, value: string) =>
    onChange({ ...table, headers: table.headers.map((header, c) => (c === column ? value : header)) });
  const problem = tableProblem(table, limits);
  return (
    <figure className="space-y-2" aria-label={label}>
      <input
        aria-label={`عنوان ${label}`}
        dir="auto"
        value={table.caption}
        maxLength={200}
        placeholder="عنوان جدول (اختیاری)"
        onChange={(event) => onChange({ ...table, caption: event.target.value })}
        className={CELL}
      />
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr>
              {table.headers.map((header, column) => (
                <th key={column} className="p-1 align-top">
                  <input
                    aria-label={`${label}، عنوان ستون ${column + 1}`}
                    dir="auto"
                    value={header}
                    maxLength={200}
                    onChange={(event) => setHeader(column, event.target.value)}
                    className={`${CELL} font-medium`}
                  />
                  <Button variant="ghost" disabled={table.headers.length <= 1} onClick={() => onChange(removeColumn(table, column))}>
                    {`حذف ستون ${column + 1}`}
                  </Button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, r) => (
              <tr key={r}>
                {row.map((cell, column) => (
                  <td key={column} className="p-1">
                    <input
                      aria-label={`${label}، ردیف ${r + 1}، ستون ${column + 1}`}
                      dir="auto"
                      value={cell}
                      onChange={(event) => setCell(r, column, event.target.value)}
                      className={CELL}
                    />
                  </td>
                ))}
                <td className="p-1">
                  <Button variant="ghost" disabled={table.rows.length <= 1} onClick={() => onChange(removeRow(table, r))}>
                    {`حذف ردیف ${r + 1}`}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" disabled={table.rows.length >= limits.rows} onClick={() => onChange(addRow(table))}>افزودن ردیف</Button>
        <Button variant="ghost" disabled={table.headers.length >= limits.columns} onClick={() => onChange(addColumn(table))}>افزودن ستون</Button>
      </div>
      {problem && <p className="text-xs text-bad" role="alert">{problem}</p>}
    </figure>
  );
}
