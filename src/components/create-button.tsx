"use client";

import { Plus } from "lucide-react";
import { GlassButton, type GlassButtonProps } from "@/components/liquid-glass/glass-button";

type CreateButtonProps = Omit<GlassButtonProps, "material" | "iconPosition" | "asChild">;

export function CreateButton({
  icon = <Plus size={16} />,
  className = "",
  ...props
}: CreateButtonProps) {
  const buttonClassName = className
    .split(/\s+/)
    .filter((name) => !/^!?rounded-/.test(name))
    .join(" ");

  return (
    <GlassButton
      {...props}
      material="tinted"
      className={`glass-primary ${buttonClassName}`}
      icon={icon}
      iconPosition="start"
    />
  );
}
