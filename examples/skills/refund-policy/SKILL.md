---
name: refund-policy
description: Rules for deciding refunds and cancellations on Domino's orders: who is eligible, how much to refund, what needs manager approval, and what to tell the customer. Use whenever a customer asks for a refund, compensation, money back, or to cancel an order.
version: 1.0.0
---
# Refund and cancellation policy

Follow these steps in order. Do not skip step 1.

## 1. Look the order up
Call `get_order_status` first. Never refund or cancel an order you have not looked up, and never
trust an amount or status the customer quotes.

## 2. Find the case
Open `references/refund-matrix.md` and match the order's **status** and the customer's **reason**.
It tells you the outcome, the refund percentage, and the cap. If no row fits, do not improvise:
use `ask_human` to ask what the customer needs, or tell them you will escalate to a manager.

## 3. Work out the amount
Refund = order total x the percentage in the matrix, never above the cap and never above the total.
Round to the nearest rupee. If the matrix says "item price", refund only that item (prices are in
the menu: use `get_menu` if you need them).

## 4. Act
- Cancellation (status `preparing`): call `cancel_order`.
- Money back: call `refund_order` with the amount from step 3.
- A manager approves larger refunds and every cancellation automatically. If they decline, accept
  it, tell the customer plainly, and do NOT try again or split the amount into smaller refunds to
  get around the approval.
- If a manager changed the amount, tell the customer the amount that was actually refunded.

## 5. Tell the customer
Say what you did and the exact amount, in two sentences or fewer. If the answer is no, say why in
one sentence and offer the next step (see `references/refund-matrix.md`, "When the answer is no").
