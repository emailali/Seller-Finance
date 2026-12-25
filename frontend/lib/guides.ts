/** Every public guide, in the order to read them. The sitemap, the links and the tests all follow this list. */
export const GUIDES = [
  {
    slug: "seller-ledger",
    title: "What is a seller ledger? A guide for UAE sellers",
    heading: "What is a seller ledger, and how do you keep one?",
    description:
      "A seller ledger lists every sale, refund, fee and payout of your marketplace accounts, so the lines add up to your bank. See an example and three ways to keep one.",
    summary: "What goes into one, three ways to keep it, and what to do with a row you cannot explain.",
    updated: "2026-12-25",
  },
  {
    slug: "amazon-ae-settlement-reconciliation",
    title: "Amazon.ae settlement reconciliation, step by step",
    heading: "How to reconcile an Amazon.ae settlement",
    description:
      "Check an Amazon.ae settlement report against your bank in five steps, with a sample file, a worked example and the usual reasons why the total does not match.",
    summary: "Five steps from the settlement file to your bank, worked through on a sample.",
    updated: "2026-12-25",
  },
  {
    slug: "noon-payout-reconciliation",
    title: "Noon payout reconciliation, step by step",
    heading: "How to reconcile a Noon payout",
    description:
      "When Noon pays UAE sellers, why a weekly payout can be missing, and how to get from net proceeds to the amount in your bank, with a worked example in AED.",
    summary: "The weekly calendar, the minimum payout, and the sum from net proceeds to bank.",
    updated: "2026-12-25",
  },
  {
    slug: "uae-vat-marketplace-sellers",
    title: "UAE VAT for Amazon.ae and Noon sellers",
    heading: "UAE VAT in your marketplace reports: what is stated, checked or unknown",
    description:
      "How UAE VAT shows up in Amazon.ae and Noon reports, how to take 5% out of a price, and why an unknown amount should stay a range and not a guess.",
    summary: "Three tiers of certainty, and how to work out a range when a report says nothing.",
    updated: "2026-12-25",
  },
] as const;

export type Guide = (typeof GUIDES)[number];
export type GuideSlug = Guide["slug"];

export const guidePath = (slug: GuideSlug) => `/guides/${slug}`;
export const guide = (slug: GuideSlug): Guide => GUIDES.find((one) => one.slug === slug)!;
