import pandas as pd


def candles_to_dataframe(candles):
    columns = ["start", "open", "high", "low", "close", "volume", "turnover"]
    df = pd.DataFrame(candles, columns=columns)

    df["start"] = pd.to_numeric(df["start"])
    for col in ["open", "high", "low", "close", "volume", "turnover"]:
        df[col] = pd.to_numeric(df[col])

    df = df.iloc[::-1].reset_index(drop=True)
    df["datetime"] = pd.to_datetime(df["start"], unit="ms")

    return df
