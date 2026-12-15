"""Watch sweep (v2 lane L3b): 15-minute E*TRADE pull of the watchlist, `watch_ticks` store, pace curve,
triggers T1 to T8, the board, the close check and the trigger grades. Design: system-design-v2 sections 2.3, 2.4, 2.7.

A trigger never sends a message and never trades. At most it writes a wake file (`woden_data.wake`).
"""
