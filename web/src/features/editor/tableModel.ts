import type { EditorTable } from "../../services/api";

/** Fallback bounds; the server's `limits` are authoritative and refuse overflow. */
export const TABLE_LIMITS = { columns: 12, rows: 100, cell: 4000 };


export function newColumnName(table: EditorTable): string {
  return `ستون ${table.headers.length + 1}`;
}

export function addRow(table: EditorTable): EditorTable {
  return { ...table, rows: [...table.rows, table.headers.map(() => "")] };
}

export function removeRow(table: EditorTable, index: number): EditorTable {
  return table.rows.length <= 1 ? table : { ...table, rows: table.rows.filter((_, i) => i !== index) };
}

export function addColumn(table: EditorTable): EditorTable {
  return {
    ...table,
    headers: [...table.headers, newColumnName(table)],
    rows: table.rows.map((row) => [...row, ""]),
  };
}

export function removeColumn(table: EditorTable, index: number): EditorTable {
  if (table.headers.length <= 1) return table;
  return {
    ...table,
    headers: table.headers.filter((_, i) => i !== index),
    rows: table.rows.map((row) => row.filter((_, i) => i !== index)),
  };
}

/** Problems the server would refuse (Persian), so the user sees them before saving. */
export function tableProblem(table: EditorTable, limits = TABLE_LIMITS): string | null {
  if (table.headers.length > limits.columns || table.rows.length > limits.rows) return "اندازهٔ جدول از سقف مجاز بیشتر است.";
  if (table.headers.some((header) => !header.trim())) return "عنوان همهٔ ستون‌ها لازم است.";
  if (table.rows.some((row) => row.some((cell) => cell.length > limits.cell))) return "متن یک خانه از سقف مجاز طولانی‌تر است.";
  return null;
}

