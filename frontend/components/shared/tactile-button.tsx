"use client";

import { motion, type HTMLMotionProps } from "framer-motion";
import type { VariantProps } from "class-variance-authority";
import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const MotionLink = motion.create(Link);

const tactile = {
  whileHover: { scale: 1.02 },
  whileTap: { scale: 0.96, scaleX: 1.03 },
  transition: { type: "spring", stiffness: 450, damping: 24 },
} as const;

type Variants = VariantProps<typeof buttonVariants>;
type ButtonProps = Omit<HTMLMotionProps<"button">, "href"> & Variants & { href?: undefined };
type LinkProps = Omit<React.ComponentProps<typeof MotionLink>, "href"> & Variants & { href: string };

/** A button, or a link when `href` is set, with spring press feedback. */
export function TactileButton(props: ButtonProps | LinkProps) {
  if (props.href !== undefined) {
    const { variant, size, className, ...rest } = props;
    return (
      <MotionLink {...tactile} {...rest} className={cn(buttonVariants({ variant, size }), className)} />
    );
  }
  const { variant, size, className, ...rest } = props;
  return (
    <motion.button
      type="button"
      {...tactile}
      {...rest}
      className={cn(buttonVariants({ variant, size }), className)}
    />
  );
}
