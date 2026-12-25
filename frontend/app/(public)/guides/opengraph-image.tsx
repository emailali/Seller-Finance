import { guideImage, OG_SIZE } from "@/components/public/og-image";

export const alt = "Guides for Amazon.ae and Noon sellers";
export const size = OG_SIZE;
export const contentType = "image/png";

export default function Image() {
  return guideImage(alt);
}
