import { guideImage, OG_SIZE } from "@/components/public/og-image";
import { guide } from "@/lib/guides";

export const alt = guide("uae-vat-marketplace-sellers").heading;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function Image() {
  return guideImage(alt);
}
