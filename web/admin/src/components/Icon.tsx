import SvgIcon, { type SvgIconProps } from "@mui/material/SvgIcon";
import { iconPaths } from "./iconPaths";

const stroked = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round" } as const;

/** Stroked line icon from the mockup's icon set; unknown names fall back to "info". */
export function Icon({ name, sx, ...props }: { name: string } & SvgIconProps) {
  const d = iconPaths[name] ?? iconPaths.info ?? "";
  return (
    <SvgIcon {...props} sx={[stroked, ...(Array.isArray(sx) ? (sx as unknown[]) : [sx])] as SvgIconProps["sx"]}>
      <path d={d} />
    </SvgIcon>
  );
}
