"""Save daily NSE prices with technical figures: history for the Nifty Total Market, figures for every NSE equity.

Public market data only. Writes:
  data/<SYMBOL>.json  Nifty Total Market stocks, NIFTYBEES, Nifty 50: last 260 trading days and a "tech" block
  tech.json           the "tech" block for every NSE equity, in one file
  universe.txt        the symbols covered
"""
import csv, io, json, math, os, sys, time, datetime as dt
import urllib.request
import pandas as pd
import yfinance as yf

LIST_URL = "https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
ALL_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
EXTRA = {"NIFTYBEES": "NIFTYBEES.NS", "NIFTY50": "^NSEI"}
DAYS = 260
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def universe():
    try:
        req = urllib.request.Request(LIST_URL, headers={"User-Agent": "Mozilla/5.0"})
        text = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        syms = sorted({r["Symbol"].strip() for r in csv.DictReader(io.StringIO(text)) if r.get("Symbol")})
        if len(syms) > 300:
            open("universe.txt", "w").write("\n".join(syms) + "\n")
            return syms
        print("index list looked short, using the saved one", file=sys.stderr)
    except Exception as e:
        print(f"index list download failed ({e}), using the saved one", file=sys.stderr)
    return [s.strip() for s in open("universe.txt") if s.strip()]


def all_equities():
    """Every NSE main-board equity, so tech.json covers stocks outside the index too."""
    try:
        req = urllib.request.Request(ALL_URL, headers={"User-Agent": "Mozilla/5.0"})
        text = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        rows = csv.DictReader(io.StringIO(text))
        syms = sorted({r["SYMBOL"].strip() for r in rows if r.get(" SERIES", r.get("SERIES", "")).strip() == "EQ"})
        if len(syms) > 1000:
            open("all_equities.txt", "w").write("\n".join(syms) + "\n")
            return syms
    except Exception as e:
        print(f"equity list download failed ({e}), using the saved one", file=sys.stderr)
    try:
        return [s.strip() for s in open("all_equities.txt") if s.strip()]
    except FileNotFoundError:
        return []


def last_session():
    """The newest weekday session that has closed: today after 15:40 IST, else the weekday before."""
    now = dt.datetime.now(IST)
    d = now.date()
    if now.time() < dt.time(15, 40) or d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def fill_from_hourly(frames, tickers, target):
    """Yahoo's daily bars for NSE often lag by a day or more. For every symbol whose daily data
    stops before the target session, build the missing days from hourly bars."""
    lagging = [n for n, d in frames.items() if d.index[-1].date() < target]
    print(f"{len(lagging)} of {len(frames)} symbols lack {target} in daily data")
    filled = 0
    for i in range(0, len(lagging), 100):
        chunk = lagging[i:i + 100]
        try:
            h = yf.download([tickers[n] for n in chunk], period="7d", interval="60m",
                            group_by="ticker", auto_adjust=False, progress=False, threads=True)
        except Exception as e:
            print(f"hourly download failed: {e}", file=sys.stderr)
            continue
        for n in chunk:
            try:
                x = (h[tickers[n]] if len(chunk) > 1 else h).dropna(subset=["Close"])
                if not len(x):
                    continue
                x.index = x.index.tz_convert("Asia/Kolkata")
                d = frames[n]
                last = d.index[-1].date()
                rows = []
                for day in sorted({t.date() for t in x.index}):
                    if day <= last or day > target:
                        continue
                    b = x[x.index.date == day]
                    rows.append(pd.DataFrame({"Open": [b["Open"].iloc[0]], "High": [b["High"].max()],
                                              "Low": [b["Low"].min()], "Close": [b["Close"].iloc[-1]],
                                              "Volume": [b["Volume"].sum()]}, index=[pd.Timestamp(day)]))
                if rows:
                    frames[n] = pd.concat([d[["Open", "High", "Low", "Close", "Volume"]]] + rows)
                    filled += 1
            except Exception as e:
                print(f"{n}: hourly fill failed ({e})", file=sys.stderr)
        time.sleep(3)
    still = sum(1 for d in frames.values() if d.index[-1].date() < target)
    print(f"filled {filled} from hourly bars; {still} still lack {target}")
    return still


def complete_days(df):
    """Drop today's row before 15:40 IST, since the day isn't finished."""
    now = dt.datetime.now(IST)
    if len(df) and now.time() < dt.time(15, 40) and df.index[-1].date() == now.date():
        df = df.iloc[:-1]
    return df


def sma(s, n):
    return float(s.iloc[-n:].mean()) if len(s) >= n else None


def rsi(s, n=14):
    if len(s) <= n:
        return None
    d = s.diff().dropna()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up.iloc[-1] / dn.iloc[-1] if dn.iloc[-1] else math.inf
    return round(float(100 - 100 / (1 + rs)), 1)


def macd_cross(s):
    if len(s) < 35:
        return None
    m = s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()
    sig = m.ewm(span=9, adjust=False).mean()
    diff = (m - sig).iloc[-4:]
    signs = [x > 0 for x in diff]
    if not signs[0] and signs[-1] and any(not x for x in signs[:-1]):
        return "up"
    if signs[0] and not signs[-1] and any(x for x in signs[:-1]):
        return "down"
    return None


def tech(df):
    c, v = df["Close"], df["Volume"]
    last = float(c.iloc[-1])
    s50, s200 = sma(c, 50), sma(c, 200)
    trend = "sideways"
    if s50 and s200:
        if last > s50 and last > s200 and s50 > s200:
            trend = "up"
        elif last < s50 and last < s200 and s50 < s200:
            trend = "down"
    r = rsi(c)
    mc = macd_cross(c)
    vavg = float(v.iloc[-21:-1].mean()) if len(v) > 21 else None
    vr = round(float(v.iloc[-1]) / vavg, 2) if vavg else None
    chg = round((last / float(c.iloc[-2]) - 1) * 100, 2) if len(c) > 1 else None
    yr = c.iloc[-250:]
    low20 = float(c.iloc[-20:].min())
    stop = round(min(s200, low20), 2) if s200 else round(low20, 2)
    score = (1 if trend == "up" else -1 if trend == "down" else 0)
    score += 1 if mc == "up" else -1 if mc == "down" else 0
    if r is not None:
        score += -1 if r > 70 else (1 if r < 30 and trend == "up" else 0)
    if vr and vr >= 1.5 and chg is not None:
        score += 1 if chg > 0 else -1 if chg < 0 else 0
    read = "Strong" if score >= 2 else "Weak" if score <= -2 else "Neutral"
    hist = len(c)
    return {
        "date": c.index[-1].strftime("%Y-%m-%d"), "close": round(last, 2), "change_pct": chg,
        "sma50": round(s50, 2) if s50 else None, "sma200": round(s200, 2) if s200 else None,
        "trend": trend, "rsi14": r, "macd_cross_3d": mc,
        "high_52w": round(float(yr.max()), 2), "low_52w": round(float(yr.min()), 2),
        "volume_ratio": vr, "stop_line": stop, "score": score, "read": read,
        "days_of_history": hist,
    }


def main():
    index_syms = universe()
    others = [x for x in all_equities() if x not in set(index_syms)]
    tickers = {x: f"{x}.NS" for x in index_syms + others}
    tickers.update(EXTRA)
    keep_history = set(index_syms) | set(EXTRA)   # data/<SYMBOL>.json only for these; tech.json covers all
    os.makedirs("data", exist_ok=True)
    frames, errors = {}, {}
    names = list(tickers)
    for i in range(0, len(names), 100):
        chunk = names[i:i + 100]
        for attempt in range(3):
            try:
                df = yf.download([tickers[n] for n in chunk], period="15mo", interval="1d",
                                 group_by="ticker", auto_adjust=False, progress=False, threads=True)
                break
            except Exception as e:
                print(f"download retry {attempt + 1}: {e}", file=sys.stderr)
                time.sleep(20)
        else:
            for n in chunk:
                errors[n] = "download failed"
            continue
        for n in chunk:
            try:
                d = df[tickers[n]] if len(chunk) > 1 else df
                d = d.dropna(subset=["Close"])
                d.index = pd.to_datetime(d.index)
                d = complete_days(d)
                if len(d) < 2:
                    errors[n] = "no data"
                    continue
                frames[n] = d
            except Exception as e:
                errors[n] = str(e)[:120]
        time.sleep(3)
    target = last_session()
    still = fill_from_hourly(frames, tickers, target)
    last_day = max(d.index[-1].date() for d in frames.values())
    allt = {}
    for n, d in frames.items():
        d = d.iloc[-DAYS:]
        try:
            t = tech(d)
        except Exception as e:
            errors[n] = str(e)[:120]
            continue
        allt[n] = t
        if n in keep_history:
            rows = [[ix.strftime("%Y-%m-%d"), round(float(r.Open), 2), round(float(r.High), 2),
                     round(float(r.Low), 2), round(float(r.Close), 2), int(r.Volume or 0)]
                    for ix, r in d.iterrows()]
            json.dump({"symbol": n, "columns": ["date", "open", "high", "low", "close", "volume"],
                       "rows": rows, "tech": t}, open(f"data/{n}.json", "w"), separators=(",", ":"))
    stamp = dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    json.dump({"updated": stamp, "last_trading_day": last_day.isoformat(),
               "symbols_behind": still, "count": len(allt),
               "errors": errors, "tech": allt}, open("tech.json", "w"), separators=(",", ":"))
    print(f"saved {len(allt)} symbols, {len(errors)} errors, last trading day {last_day}")
    if len(allt) < 100:
        sys.exit("too few symbols saved")


if __name__ == "__main__":
    main()
