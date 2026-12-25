import type { VariantProps } from "class-variance-authority";
import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Plain CSS, because the public pages use it too and should not load an animation library for it. */
const TACTILE =
  "transition-[scale,background-color,box-shadow] duration-200 ease-[cubic-bezier(0.3,1.6,0.6,1)] hover:scale-[1.02] active:scale-[0.96] active:duration-75 motion-reduce:hover:scale-100 motion-reduce:active:scale-100";

type Variants = VariantProps<typeof buttonVariants>;
type ButtonProps = React.ComponentProps<"button"> & Variants & { href?: undefined };
type LinkProps = Omit<React.ComponentProps<typeof Link>, "href"> & Variants & { href: string };

/** A button, or a link when `href` is set, with springy press feedback. */
export function TactileButton(props: ButtonProps | LinkProps) {
  if (props.href !== undefined) {
    const { variant, size, className, ...rest } = props;
    return <Link {...rest} className={cn(buttonVariants({ variant, size }), TACTILE, className)} />;
  }
  const { variant, size, className, ...rest } = props;
  return <button type="button" {...rest} className={cn(buttonVariants({ variant, size }), TACTILE, className)} />;
}
