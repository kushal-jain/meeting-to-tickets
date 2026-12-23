# Checkout sync

Meeting date: 2027-01-06. Source: notes.txt

## Agreed

### Bug: Accept coupon codes with trailing spaces

Coupon codes fail at checkout for about 8% of orders because a trailing space makes the code invalid.

**Acceptance criteria**

- A code with a trailing space is accepted (line 5)
- Codes in lower case are accepted (line 7)
- An automated test covers the fix (line 6)
- Leading spaces are ignored too (suggested, not from the meeting)

**Details**

- Owner: Arjun (line 6)
- Due: 2027-01-08, from “by Friday” (line 6)
- Priority: High, from “urgent” (line 4)

**From the notes (notes.txt)**

- line 4: “Priya: Coupon codes fail at checkout for about 8% of orders. This is urgent.”
- line 5: “Arjun: I found it. The code is rejected when it has a trailing space.”
- line 6: “Arjun: I'll fix that and add a test by Friday.”

### Story: Show the bank's failure reason in the admin page

Support cannot see why a payment failed.

**Acceptance criteria**

- The admin page shows the bank's reason for a failed payment (line 8)

**Details**

- Owner: Sam (line 9)
- Due: not decided in the meeting

**From the notes (notes.txt)**

- line 8: “Meera: Support still can't see why a payment failed. We need to show the bank's reason in the admin page.”
- line 9: “Sam: I can take that one. No date yet, I have to check what the bank sends us.”

## Proposed, not agreed

### Story: Let customers retry a payment without refilling the form

**Proposed in the meeting, not agreed.**

Raised as an idea. The team chose not to commit to it now.

**Details**

- Owner: not decided in the meeting
- Due: not decided in the meeting

**From the notes (notes.txt)**

- line 10: “Meera: Maybe we could also let customers retry without filling the form again?”
- line 11: “Priya: Nice idea, but let's not commit to it now.”

## Decisions

- Launch on 20 January (line 15)

## Open questions

- Do we keep the old checkout page after the launch? Priya will ask the business team. (line 12, 13)

## Check these

- Line 14 may hold a task that is not covered: “Meera: Please update the help page for the new coupon rules.”
