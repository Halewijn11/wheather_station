"""
Excel copy of a parquet file, written next to it, for checking by eye.

    python tools/export_excel.py                  history.parquet -> history.xlsx
    python tools/export_excel.py <file.parquet>   any other parquet file

Snapshot. The app on the PC with the archive redoes history.xlsx once a day
(utils._start_daily_excel). Values as stored; only received_at is shown twice
(Belgian time and UTC), Excel has no time zones.
"""
import os
import sys

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'streamlit_app'))
import history  # noqa: E402

MAX_ROWS = 1_048_575  # Excel limit, minus header


def to_table(df):
    """Excel-ready copy: naive times, None for missing."""
    out = df.copy()
    if 'received_at' in out.columns:
        utc = history.parse_times(out['received_at'])
        out['received_at'] = utc.dt.tz_localize(None)
        out = out.rename(columns={'received_at': 'received_at_utc'})
        out.insert(0, 'tijd_lokaal', utc.dt.tz_convert(history.TZ).dt.tz_localize(None))
    return out.astype(object).where(out.notna(), None)


def export(path):
    df = history.read(path)
    if df.empty:
        sys.exit(f'No data in {path}')
    if len(df) > MAX_ROWS:
        sys.exit(f'{len(df)} rows, too many for one Excel sheet')
    table = to_table(df)
    target = os.path.splitext(path)[0] + '.xlsx'

    book = Workbook(write_only=True)
    sheet = book.create_sheet('data')
    sheet.freeze_panes = 'B2'
    for i, name in enumerate(table.columns, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = max(len(name) + 2, 20)
    sheet.auto_filter.ref = f'A1:{get_column_letter(len(table.columns))}{len(table) + 1}'
    sheet.append(list(table.columns))
    for row in table.itertuples(index=False, name=None):
        sheet.append(row)

    tmp = f'{target}.{os.getpid()}.tmp'  # own name: app and hand-run may overlap
    book.save(tmp)
    try:
        os.replace(tmp, target)
    except PermissionError:
        os.remove(tmp)
        sys.exit(f'Cannot overwrite {target}: close it in Excel first')
    return target, table


def check(target, table):
    """Read the file back and compare every cell with what was meant to be written."""
    book = load_workbook(target, read_only=True)
    rows = book['data'].iter_rows(values_only=True)
    if list(next(rows)) != list(table.columns):
        sys.exit('CHECK FAILED: header differs')
    back = pd.DataFrame(list(rows), columns=table.columns)
    book.close()
    if len(back) != len(table):
        sys.exit(f'CHECK FAILED: {len(back)} rows in Excel, {len(table)} expected')
    for col in table.columns:
        a, b = table[col], back[col]
        if col in ('tijd_lokaal', 'received_at_utc'):
            same = (pd.to_datetime(a) - pd.to_datetime(b)).abs() < pd.Timedelta(milliseconds=2)
        elif pd.to_numeric(a.dropna(), errors='coerce').notna().all():
            x, y = pd.to_numeric(a, errors='coerce'), pd.to_numeric(b, errors='coerce')
            same = ((x - y).abs() < 1e-9) | (x.isna() & y.isna())
        else:
            same = (a == b) | (a.isna() & b.isna())
        if not same.all():
            sys.exit(f'CHECK FAILED: {(~same).sum()} cells differ in {col}')


if __name__ == '__main__':
    source = sys.argv[1] if len(sys.argv) > 1 else history.FULL_PATH
    target, table = export(source)
    check(target, table)
    print(f'{target}: {len(table)} rows, {len(table.columns)} columns, checked against parquet')
