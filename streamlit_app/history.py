"""
Old data next to the live Google Sheet. Pure pandas (no streamlit) so the
scripts in tools/ can use it too.

history.parquet              full detail, all years   private
                             (sheet rows copied in at each full sheet download)
sheet_backup.parquet         raw sheet rows           private
data/recent_history.parquet  detail, last 365 days    on GitHub
data/daily_history.parquet   one row per day          on GitHub

The private files live in data/ too, unless data/local_dir.txt (gitignored)
holds the path of another folder, e.g. one on OneDrive.
"""
import os
from datetime import timezone

import numpy as np
import pandas as pd

TZ = 'Europe/Brussels'
# WEATHER_DATA_DIR: test override.
DATA_DIR = os.environ.get('WEATHER_DATA_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')


def _private_dir():
    pointer = os.path.join(DATA_DIR, 'local_dir.txt')
    if not os.path.exists(pointer):
        return DATA_DIR
    with open(pointer, encoding='utf-8-sig') as f:
        folder = f.read().strip()
    if not os.path.isdir(folder):
        print(f'WARNING: folder in {pointer} not found: {folder}')
    return folder


PRIVATE_DIR = _private_dir()
FULL_PATH = os.path.join(PRIVATE_DIR, 'history.parquet')
BACKUP_PATH = os.path.join(PRIVATE_DIR, 'sheet_backup.parquet')
RECENT_PATH = os.path.join(DATA_DIR, 'recent_history.parquet')
DAILY_PATH = os.path.join(DATA_DIR, 'daily_history.parquet')

MEASUREMENT_COLUMNS = [
    'sht_temperature_avg', 'sht_temperature_max', 'sht_temperature_min', 'sht_humidity_avg',
    'bmp_pressure_avg', 'wind_speed_kmh_avg', 'wind_speed_kmh_max', 'wind_direction',
    'rain_mm', 'light_intensity_avg', 'light_intensity_max',
]


def has_full_history():
    return os.path.exists(FULL_PATH)


def read(path):
    if not os.path.exists(path):
        return pd.DataFrame()
    df = pd.read_parquet(path)
    # Same UTC object as pd.to_datetime(utc=True) gives for the live data;
    # otherwise concat silently turns the column into plain objects.
    if isinstance(df.dtypes.get('received_at'), pd.DatetimeTZDtype):
        df['received_at'] = df['received_at'].dt.tz_convert(timezone.utc)
    return df


def write(df, path):
    """Write via a temp file, so a crash never leaves a half-written file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    df.to_parquet(tmp, index=False, compression='zstd')
    os.replace(tmp, path)


def parse_times(series):
    return pd.to_datetime(series, utc=True, format='mixed')


def local_dates(received_at):
    return received_at.dt.tz_convert(TZ).dt.date


def _text_to_string(df):
    # Parquet rejects mixed-type object columns.
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].astype('string')
    return df


def merge_into_backup(raw_sheet_df, path=BACKUP_PATH):
    """
    Add the sheet's rows to the local backup. Rows are never removed from the
    backup; for a row present in both, the sheet version wins. Returns the
    number of rows that were new.
    """
    new = _text_to_string(raw_sheet_df.copy())
    old = read(path)
    both = _text_to_string(pd.concat([old, new], ignore_index=True)) if not old.empty else new
    key = pd.DataFrame({'t': parse_times(both['received_at']), 'd': both['device_id'].astype('string')})
    both = both[~key.duplicated(keep='last')]
    both = both.iloc[np.argsort(parse_times(both['received_at']).values, kind='stable')]
    write(both.reset_index(drop=True), path)
    return len(both) - len(old)


def sync_full_history(live, path=FULL_PATH):
    """
    Keep the full archive complete: everything from the first row of `live`
    (tidied sheet backup, so calibrated) on is replaced by `live`. Older rows
    stay. Returns the number of rows added.
    """
    old = read(path)
    if old.empty or live.empty:  # no archive on this machine: nothing to complete
        return 0
    new = live.reindex(columns=old.columns)
    new = new[new['received_at'].notna()].copy()
    new['received_at'] = new['received_at'].dt.tz_convert(timezone.utc).astype(old['received_at'].dtype)
    for col in old.columns.drop('received_at'):
        new[col] = pd.to_numeric(new[col], errors='coerce').astype(old[col].dtype)
    new = new.sort_values('received_at', kind='stable')
    both = pd.concat([old[old['received_at'] < new['received_at'].iloc[0]], new], ignore_index=True)
    if not both.equals(old):
        write(both, path)
    return len(both) - len(old)


def daily_summary(detail):
    """One row per local day, in the same column names as the detail data."""
    from utils import compute_dew_point_series  # late import: utils imports this module

    d = detail.copy()
    for col in MEASUREMENT_COLUMNS:
        d[col] = pd.to_numeric(d[col], errors='coerce') if col in d.columns else np.nan
    d['day'] = local_dates(d['received_at'])
    d['dew'] = compute_dew_point_series(d['sht_temperature_avg'], d['sht_humidity_avg'].where(d['sht_humidity_avg'] > 0))
    minutes = d['interval_min'].fillna(5) if 'interval_min' in d.columns else pd.Series(5, index=d.index)
    d['light_minutes'] = minutes.where(d['light_intensity_avg'].notna(), 0)
    d['light_lit'] = d['light_intensity_avg'].where(d['light_intensity_avg'] > 1)
    weight = d['wind_speed_kmh_avg'].where(d['wind_direction'].notna(), 0).fillna(0)
    rad = np.deg2rad(d['wind_direction'])
    d['sin_w'], d['cos_w'], d['w'] = weight * np.sin(rad), weight * np.cos(rad), weight

    g = d.groupby('day')
    out = pd.DataFrame(index=g.size().index)
    for col in ('sht_temperature_avg', 'sht_humidity_avg', 'bmp_pressure_avg', 'wind_speed_kmh_avg',
                'light_intensity_avg'):
        out[col] = g[col].mean()
        out[f'{col}_daymax'] = g[col].max()
        out[f'{col}_daymin'] = g[col].min()
    out['dew_point_avg_daymax'] = g['dew'].max()
    out['dew_point_avg_daymin'] = g['dew'].min()
    out['light_intensity_avg_daylight'] = g['light_lit'].mean()
    for col in ('sht_temperature_max', 'wind_speed_kmh_max', 'light_intensity_max'):
        out[col] = g[col].max()
    out['sht_temperature_min'] = g['sht_temperature_min'].min()
    out['rain_mm'] = g['rain_mm'].sum(min_count=1)
    sums = g[['sin_w', 'cos_w', 'w']].sum()
    out['wind_direction'] = (np.degrees(np.arctan2(sums['sin_w'], sums['cos_w'])) % 360).where(sums['w'] > 0)
    out['interval_min'] = g['light_minutes'].sum()
    out['is_daily'] = True
    noon = pd.to_datetime(out.index.astype(str)) + pd.Timedelta(hours=12)
    out.insert(0, 'received_at', noon.tz_localize(TZ).tz_convert(timezone.utc))
    return out.reset_index(drop=True)


def upsert_daily(new_days, path=DAILY_PATH):
    """Replace the days present in new_days, keep all others."""
    old = read(path)
    if not old.empty:
        old = old[~local_dates(old['received_at']).isin(set(local_dates(new_days['received_at'])))]
        new_days = pd.concat([old, new_days], ignore_index=True)
    write(new_days.sort_values('received_at').reset_index(drop=True), path)
