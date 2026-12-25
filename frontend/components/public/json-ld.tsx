/** Facts for search engines. Say nothing here that the page does not say too. */
export function JsonLd({ graph }: { graph: object[] }) {
  const text = JSON.stringify({ "@context": "https://schema.org", "@graph": graph }).replace(/</g, "\\u003c");
  return <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: text }} />;
}
