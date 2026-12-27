import { useEffect, useRef } from "react";
import { createScene } from "./booklet.js";

export default function BookletCanvas() {
  const ref = useRef(null);

  useEffect(() => {
    const instance = createScene(ref.current);
    return () => instance.dispose();
  }, []);

  return <div ref={ref} style={{ position: "absolute", inset: 0 }} aria-label="صحنهٔ سه‌بعدی جزوهٔ کاغذی" role="img" />;
}
