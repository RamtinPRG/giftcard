# Ubiquitous Language

This is the proposed domain vocabulary for GiftCard, an educational digital gift card marketplace. All payments, card codes and email deliveries are simulated. The domain covers purchasing and delivering cards, not redemption at a third-party merchant.

| Term | Context | Meaning |
| --- | --- | --- |
| User | Identity | Registered account with credentials and a stable user ID. |
| Customer | Ordering, Loyalty | An authenticated purchaser, represented by user ID rather than Identity's user object. |
| GiftCardProduct | Catalog | An offer with a denomination, selling price, price version and availability. |
| Denomination | Catalog, Cards | Face value of the gift card, distinct from its selling price. |
| Cart | Ordering | A customer's editable selection of products, quantities and recipient addresses. |
| Order | Ordering | A recorded checkout with accepted price snapshots and a fixed payable amount. |
| OrderItem | Ordering | A line with a stable ID, product ID, denomination, unit price, quantity and recipient. |
| PriceQuote | Catalog / Ordering contract | Authoritative price, denomination and version observed at checkout validation. |
| Payment | Payment | An attempt to collect the payable amount for an order. |
| PaymentResult | Payment | Authoritative simulated provider outcome: succeeded or failed. |
| GiftCard | Cards | One issued card for one purchased unit; has its own ID, unique code and expiration. |
| Delivery | Cards | Sending a card to its specified recipient by a simulated email provider. |
| LoyaltyAccount | Loyalty | Customer's balance of earned, unspent points and reservations. |
| PointsReservation | Loyalty | Points earmarked for one checkout until consumed or released. |
| Discount | Ordering | Monetary reduction derived from a confirmed points reservation. |
| Money | Shared primitive | Immutable EUR amount in integer cents. |

Use imperative names for commands (`PlaceOrder`) and past-tense names for events (`OrderPlaced`). A shared ID or immutable contract does not imply a shared mutable entity. In particular, GiftCardProduct is not GiftCard, and a catalog selling price is not the price agreed in an order.
