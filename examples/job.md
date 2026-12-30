folder: /home/you/projects/shop-fix-1
check: python3 -m pytest -q tests/test_prices.py tests/test_cart.py
prove: python3 -m pytest -q tests/test_prices.py
may-change: shop/prices.py tests/test_prices.py
kind: bug fix
---
# A discount must never make a price negative

`shop/prices.py`, function `with_discount` (line 40): a discount larger than the price gives a negative price. The result must be 0 in that case.

What must stay: `None` as a discount means "no discount" and gives the price back unchanged. `shop/cart.py` calls the function with `None` for guests.
