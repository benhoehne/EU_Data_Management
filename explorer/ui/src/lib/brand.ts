// Logo assets from explorer/design/brand/ (brief section 10.2). Imported through Vite, so the
// folder stays where it is and the build copies the files (hashed names, never inlined).
import color120x1 from "../../../design/brand/logo-color-120w@1x.png";
import color120x2 from "../../../design/brand/logo-color-120w@2x.png";
import color240x1 from "../../../design/brand/logo-color-240w@1x.png";
import color240x2 from "../../../design/brand/logo-color-240w@2x.png";
import negative120x1 from "../../../design/brand/logo-negative-120w@1x.png";
import negative120x2 from "../../../design/brand/logo-negative-120w@2x.png";
import negative240x1 from "../../../design/brand/logo-negative-240w@1x.png";
import negative240x2 from "../../../design/brand/logo-negative-240w@2x.png";

export interface LogoSet {
  width: number;
  height: number;
  colour: string; // srcset
  negative: string; // srcset, dark mode
  src: string;
}

/** Sidebar header: seal a = 63 px. */
export const logoSmall: LogoSet = {
  width: 120,
  height: 63,
  colour: `${color120x1} 1x, ${color120x2} 2x`,
  negative: `${negative120x1} 1x, ${negative120x2} 2x`,
  src: color120x1,
};

/** About window: seal a = 126 px. */
export const logoLarge: LogoSet = {
  width: 240,
  height: 126,
  colour: `${color240x1} 1x, ${color240x2} 2x`,
  negative: `${negative240x1} 1x, ${negative240x2} 2x`,
  src: color240x1,
};
