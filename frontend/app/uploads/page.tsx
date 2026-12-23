import { UploadCloud } from "lucide-react";
import type { Metadata } from "next";
import { ComingNext } from "@/components/shared/coming-next";

export const metadata: Metadata = { title: "Uploads & Rebuild" };

export default function Page() {
  return (
    <ComingNext
      icon={UploadCloud}
      heading="File uploads need the backend"
      summary="Nothing can be uploaded in this build. The upload screen comes with the FastAPI service."
      items={[
        "Amazon.ae and Noon statement uploads",
        "The parse result for each file, with quarantined lines",
        "A rebuild button that recalculates every report",
      ]}
    />
  );
}
