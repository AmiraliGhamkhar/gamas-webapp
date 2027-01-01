"use client";

import React from "react";
import { motion, useReducedMotion, type Transition } from "motion/react";

export const LoaderOne = () => {
  const prefersReducedMotion = useReducedMotion();

  const transition = (x: number): Transition => ({
    duration: 1,
    repeat: Infinity,
    repeatType: "loop",
    delay: x * 0.2,
    ease: "easeInOut",
  });

  return (
    <div className="flex items-center gap-2" dir="ltr" aria-hidden="true">
      <motion.div
        initial={{ y: 0 }}
        animate={prefersReducedMotion ? { opacity: [0.45, 1, 0.45] } : { y: [0, 10, 0] }}
        transition={transition(0)}
        className="h-4 w-4 rounded-full border loader-one-dot"
      />
      <motion.div
        initial={{ y: 0 }}
        animate={prefersReducedMotion ? { opacity: [0.45, 1, 0.45] } : { y: [0, 10, 0] }}
        transition={transition(1)}
        className="h-4 w-4 rounded-full border loader-one-dot"
      />
      <motion.div
        initial={{ y: 0 }}
        animate={prefersReducedMotion ? { opacity: [0.45, 1, 0.45] } : { y: [0, 10, 0] }}
        transition={transition(2)}
        className="h-4 w-4 rounded-full border loader-one-dot"
      />
    </div>
  );
};
