# nse-prices

Daily prices from Yahoo Finance's free data. Market data only: technical figures for every NSE equity, and 260 days of history for the Nifty Total Market stocks, NIFTYBEES and the Nifty 50.

- `tech.json`: for every NSE equity, the last close and technical figures (50- and 200-day averages, trend, RSI 14, MACD cross in the last 3 days, 52-week high and low, volume against its 20-day average, a stop line and a Strong/Neutral/Weak read).
- `data/<SYMBOL>.json`: for Nifty Total Market stocks, NIFTYBEES and the Nifty 50, the last 260 trading days (date, open, high, low, close, volume) and the same technical block.

Updated each weekday evening. Yahoo's data is unofficial and can lag or break at times; check `tech.json`'s `updated` and each symbol's `date`.
