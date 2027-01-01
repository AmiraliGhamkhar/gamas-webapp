import type React from "react";
import { cn } from "../../lib/utils";

/*
 * A placeholder in the shape of what's loading: give it the size (and a
 * `rounded-full` for an avatar). It pulses, CSS only, and holds still under
 * reduced motion; the fill (`bg-surface2`) and corners follow the
 * Gamas obsidian design system. Hidden from assistive technology: announce
 * what's loading on the region around it (`aria-busy` + `role="status"`).
 */
export const Skeleton = (props: React.ComponentProps<"div">) => {
  const { className, ...rest } = props;

  return (
    <div
      aria-hidden="true"
      className={cn(
        "bg-surface2 rounded-md animate-pulse motion-reduce:animate-none",
        className,
      )}
      data-slot="skeleton"
      {...rest}
    />
  );
};
