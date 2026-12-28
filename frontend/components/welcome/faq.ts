/** On the page and, word for word, in what search engines read. */
export const FAQ = [
  {
    q: "What is a seller ledger?",
    a: "A list of everything that moves money on your marketplace accounts, one line for each sale, refund, fee and payout. Its lines add up to what arrived in your bank, or show you what is missing.",
  },
  {
    q: "Do you connect to my Amazon.ae or Noon seller account?",
    a: "No. You download reports from the marketplace and upload them. We never ask for your marketplace password or an API key.",
  },
  {
    q: "Which files can I upload?",
    a: "CSV and Excel files: Amazon.ae settlements and order reports, and Noon statements, payout summaries and order exports. If the columns have other names, you can match them yourself. We are still comparing the formats with live exports, and finish that before the first seller starts.",
  },
  {
    q: "What happens to a row the app does not understand?",
    a: "A charge with a name the app does not know gets a line of its own: it counts in the payout and in no other figure. A row that contradicts itself or has no readable amount is held for review with the reason, and is in no total until you decide. The rest of the file goes ahead.",
  },
  {
    q: "Will it tell me my net profit?",
    a: "It shows what is left after marketplace costs, and after product costs once you enter them. We do not call that net profit, because no marketplace report knows all of your costs.",
  },
  {
    q: "Does it file my VAT return?",
    a: "No. It shows the VAT your reports state, and a range where they say nothing. Your tax adviser decides what goes into the return.",
  },
  {
    q: "What does it cost?",
    a: "We confirm the package and the billing with you on request, before you pay anything.",
  },
] as const;
