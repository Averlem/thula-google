"use client";
import { motion } from "motion/react";
import { EASE } from "@/components/motion";

// Re-mounts on every route change, so each view glides into place as you navigate.
export default function Template({ children }: { children: React.ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 18, filter: "blur(4px)" }} animate={{ opacity: 1, y: 0, filter: "blur(0px)" }} transition={{ duration: 0.55, ease: EASE }}>
      {children}
    </motion.div>
  );
}
