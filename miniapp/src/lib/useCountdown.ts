import { useCallback, useEffect, useRef, useState } from "react";

/**
 * A one-shot countdown for resend cooldowns.
 *
 * `restart()` starts the full interval; `remaining` ticks down to zero and
 * stops. The backend enforces its own resend cooldown regardless — this hook
 * only keeps the UI honest about when asking again is meaningful.
 */
export function useCountdown(seconds: number): {
  remaining: number;
  restart: () => void;
} {
  const [remaining, setRemaining] = useState(0);
  const timer = useRef<number | null>(null);

  const clear = useCallback(() => {
    if (timer.current !== null) {
      window.clearInterval(timer.current);
      timer.current = null;
    }
  }, []);

  useEffect(() => clear, [clear]);

  const restart = useCallback(() => {
    clear();
    setRemaining(seconds);
    timer.current = window.setInterval(() => {
      setRemaining((value) => {
        if (value <= 1) {
          clear();
          return 0;
        }
        return value - 1;
      });
    }, 1000);
  }, [clear, seconds]);

  return { remaining, restart };
}
