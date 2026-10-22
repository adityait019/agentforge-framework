# Refund matrix (v1.0.0)

Amounts are in rupees. "Total" is the order total from `get_order_status`.

| Order status | Customer's reason                         | Outcome                         | Refund            | Cap     |
|--------------|-------------------------------------------|---------------------------------|-------------------|---------|
| preparing    | changed mind / ordered by mistake         | cancel the order                | 100% of total     | none    |
| shipped      | any                                       | cannot cancel or refund yet     | none              | none    |
| delivered    | wrong item, or an item is missing         | refund that item only           | item price        | total   |
| delivered    | cold, late (over 45 minutes), or damaged  | partial refund                  | 25% of total      | Rs 400  |
| delivered    | quality complaint with a photo            | partial refund                  | 40% of total      | Rs 600  |
| delivered    | changed mind / did not like the taste     | not eligible                    | none              | none    |
| cancelled    | any                                       | already cancelled               | none              | none    |

## When the answer is no
- **shipped**: the order is on its way. Ask them to contact us again after it arrives if there is a problem.
- **changed mind after delivery**: explain that delivered food cannot be refunded for a change of mind.
- **no matching row**: say you will pass it to a manager; do not promise an outcome.

## Approval thresholds (enforced by the system, listed so you can set expectations)
- Refunds above Rs 500 need a manager's approval.
- Every cancellation needs a manager's approval.
Tell the customer "I have sent that to a manager for approval" while you wait; do not promise it will be approved.
