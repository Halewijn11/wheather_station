"""
Yearly clean-up of the Google Sheet. Run on the PC that holds the archive:

    python tools/archive_old_rows.py              (keeps the last 365 days)
    python tools/archive_old_rows.py --keep-days 400

It copies the sheet into the local backup, checks every old row is there, adds
the old days to data/daily_history.parquet (for the online app) and then tells
which rows you can delete. It never changes the Google Sheet itself.
"""
import argparse
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'streamlit_app'))
import history  # noqa: E402
import utils  # noqa: E402


def missing_from_backup(old, backup):
    """Number of old sheet rows that are not in the backup with the same values."""
    def keyed(df):
        out = df.copy()
        out.index = pd.MultiIndex.from_arrays(
            [history.parse_times(out['received_at']), out['device_id'].astype(str)])
        return out[~out.index.duplicated(keep='last')]

    old, backup = keyed(old), keyed(backup)
    found = old.index.isin(backup.index)
    a, b = old[found], backup.reindex(old.index[found])
    different = pd.Series(False, index=a.index)
    for col in a.columns.intersection(b.columns).drop(['received_at', 'device_id']):
        x, y = pd.to_numeric(a[col], errors='coerce'), pd.to_numeric(b[col], errors='coerce')
        if x.notna().any() or y.notna().any():
            different |= ~(((x - y).abs() < 1e-6) | (x.isna() & y.isna()))
    return int((~found).sum() + different.sum())


def main(keep_days):
    if not history.has_full_history():
        sys.exit(f'Geen archief gevonden ({history.FULL_PATH}). Draai dit op de PC met het archief.')

    print('Google Sheet downloaden...')
    raw = pd.read_csv(utils._DATA_EXPORT_URL)
    added = history.merge_into_backup(raw)
    print(f'Back-up bijgewerkt: {added} nieuwe rijen.')

    times = history.parse_times(raw['received_at'])
    today = pd.Timestamp.now(tz=history.TZ).tz_localize(None).normalize()
    cutoff = (today - pd.Timedelta(days=keep_days)).tz_localize(history.TZ)  # local midnight
    is_old = (times < cutoff).values
    count = int(is_old.sum())
    if count == 0:
        first_possible = times.min().tz_convert(history.TZ) + pd.Timedelta(days=keep_days + 1)
        print(f'Niets op te ruimen: geen rijen ouder dan {keep_days} dagen. '
              f'Eerste opruiming kan vanaf {first_possible:%d-%m-%Y}.')
        return

    if not is_old[:count].all():
        sys.exit('STOP: de oude rijen staan niet samen bovenaan de sheet (is ze niet op datum gesorteerd?). '
                 'Niets gewijzigd; verwijder geen rijen.')
    old = raw.iloc[:count]
    missing = missing_from_backup(old, history.read(history.BACKUP_PATH))
    if missing:
        sys.exit(f'STOP: {missing} oude rijen staan niet (juist) in de back-up. Verwijder geen rijen.')

    removed_csv = os.path.join(history.PRIVATE_DIR, f'removed_{today:%Y%m%d}.csv')
    old.to_csv(removed_csv, index=False)

    curve = pd.read_csv(os.path.join(os.path.dirname(utils.__file__), 'assets', 'LiPo_smooth_discharge_curve.csv'))
    tidy = utils.tidy_google_sheet_df(old, curve)
    tidy['interval_min'] = 5
    history.upsert_daily(history.daily_summary(tidy))

    first, last = times[:count].min().tz_convert(history.TZ), times[:count].max().tz_convert(history.TZ)
    print(f"""
Gecontroleerd: {count} rijen ({first:%d-%m-%Y} t/m {last:%d-%m-%Y}) staan in de back-up.
Extra kopie: {removed_csv}

Nu doen:
 1. Verwijder in de Google Sheet (tabblad 1) de rijen 2 tot en met {count + 1}. Laat rij 1 (titels) staan.
    Controle: de laatste te verwijderen rij heeft received_at {old['received_at'].iloc[-1]}
 2. Commit en push streamlit_app/data/daily_history.parquet, zodat de online app deze dagen behoudt.
 3. Controleer dat {history.PRIVATE_DIR} gesynchroniseerd is: het detail staat nu enkel daar.""")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--keep-days', type=int, default=365)
    main(parser.parse_args().keep_days)
