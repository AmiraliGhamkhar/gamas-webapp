import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { CommandPalette } from "./CommandPalette";

interface CommandPaletteContextValue {
  openCommandPalette: () => void;
}

const CommandPaletteContext = createContext<CommandPaletteContextValue | null>(null);

export function useCommandPalette() {
  const context = useContext(CommandPaletteContext);
  if (!context) {
    throw new Error("useCommandPalette must be used within CommandPaletteProvider");
  }
  return context;
}

/** Makes Ctrl/⌘K available throughout the routed product, not only one page. */
export function CommandPaletteProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const openCommandPalette = useCallback(() => setOpen(true), []);
  const closeCommandPalette = useCallback(() => setOpen(false), []);
  const toggleCommandPalette = useCallback(() => setOpen((value) => !value), []);

  return (
    <CommandPaletteContext.Provider value={{ openCommandPalette }}>
      {children}
      <CommandPalette
        open={open}
        onClose={closeCommandPalette}
        onToggle={toggleCommandPalette}
      />
    </CommandPaletteContext.Provider>
  );
}
